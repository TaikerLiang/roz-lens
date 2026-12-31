"""HTTP layer: local request protection, typed routes and static files. The routes that write to GitLab are the comment and discussion actions marked below."""
import hmac
import secrets
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Body, FastAPI, Query, Request
from fastapi import Path as FastPath
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import chat
from .ai import AIError
from .git import GitError
from .gitlab import GitLabError
from .service import AppError, Service

CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; connect-src 'self'; "
       "worker-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
HEADERS = {"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cross-Origin-Opener-Policy": "same-origin", "Cache-Control": "no-store"}
Path1 = Annotated[str, Query(min_length=1, max_length=4096)]
ModelName = Annotated[str, FastPath(pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._\-]{0,39}$")]
Text = Annotated[str, Field(min_length=1, max_length=100_000, pattern=r"\S")]
Commit = Annotated[str | None, Query(pattern=r"^(since:)?[0-9a-f]{40}$")]  # one commit, or everything since an earlier version
Discussion = Annotated[str, FastPath(pattern=r"^[0-9a-f]{40}$")]


class Line(BaseModel):
    side: Literal["old", "new"]
    line: int = Field(ge=1)


class NewDraft(BaseModel):
    body: Text
    path: str | None = Field(None, max_length=4096)
    start: Line | None = None
    end: Line | None = None


class Tab(BaseModel):
    kind: Literal["overview", "diff", "file"]
    path: str = Field("", max_length=4096)
    commit: str | None = Field(None, pattern=r"^(since:)?[0-9a-f]{40}$")
    top: int = Field(1, ge=1)


class Tabs(BaseModel):
    tabs: list[Tab] = Field(max_length=100)
    active: int = Field(ge=0)


class Template(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    body: str = Field(min_length=1, max_length=5000)


class ChatAttachment(BaseModel):
    """Something attached to a question: selected lines (with their text), a whole file, the changes of a file or of the version, a finding or a discussion."""
    kind: Literal["selection", "file", "diff", "finding", "discussion"]
    path: str | None = Field(None, min_length=1, max_length=4096)
    side: Literal["old", "new"] | None = None
    start: int | None = Field(None, ge=1, le=10_000_000)
    end: int | None = Field(None, ge=1, le=10_000_000)
    commit: str | None = Field(None, pattern=r"^(since:)?[0-9a-f]{40}$")
    text: str | None = Field(None, max_length=chat.ATTACHMENT_CHARS)
    sha: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")  # what it held when attached; a question needs it
    finding: int | None = Field(None, ge=1)
    discussion: str | None = Field(None, pattern=r"^[0-9a-f]{40}$")


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=chat.QUESTION_CHARS, pattern=r"\S")
    attachments: list[ChatAttachment] = Field(default_factory=list, max_length=chat.MAX_ATTACHMENTS)
    name: str | None = Field(None, pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._\-]{0,39}$")  # the model; the default one if not given


class Preferences(BaseModel):
    theme: Literal["system", "light", "dark"] = "system"
    layout: Literal["split", "unified", "file"] = "split"
    font_size: int = Field(13, ge=10, le=22)
    left: int = Field(300, ge=180, le=700)
    right: int = Field(360, ge=240, le=800)
    split: float = Field(50, ge=20, le=80)  # percent of the side-by-side diff given to the old side, so neither side disappears
    left_open: bool = True
    right_open: bool = True
    templates: list[Template] = Field(default_factory=list, max_length=30)  # reusable comment texts


class Access:
    """Keeps other websites out: only a page served from this address gets a session. It does not keep out other people or programs on this
    computer, who can open the page as well (AD-23)."""

    def __init__(self, port):
        self.host, self.origin, self.cookie = f"127.0.0.1:{port}", f"http://127.0.0.1:{port}", f"rw_session_{port}"
        self.renew()

    def renew(self):
        """New for every start, so a page left open from before notices the restart."""
        self.sid, self.csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)

    def session(self, req: Request):
        """The CSRF token for a request that carries the session cookie, otherwise None."""
        return self.csrf if hmac.compare_digest(self.sid.encode(), req.cookies.get(self.cookie, "").encode()) else None

    def problem(self, req: Request):
        h, mutation = req.headers, req.method not in ("GET", "HEAD")
        if h.get("host") != self.host:
            return "host"
        if h.get("origin", None if mutation else self.origin) != self.origin:
            return "origin"
        if h.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
            return "fetch_site"
        if req.url.path.startswith("/api/") and req.url.path != "/api/session":
            csrf = self.session(req)
            if csrf is None:
                return "session"
            if mutation and not hmac.compare_digest(csrf.encode(), h.get("x-csrf-token", "").encode()):
                return "csrf"
        return None


def create_app(service: Service, port: int, static: Path | None = None) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    access, s = Access(port), service
    app.state.access = access

    def error(status, code, message):
        return JSONResponse({"error": code, "message": message}, status)

    @app.middleware("http")
    async def guard(req: Request, call_next):
        why = access.problem(req)
        size = req.headers.get("content-length", "0")
        if why:
            r = error(401 if why == "session" else 403, why, "Roz Lens was restarted. Try again." if why == "session" else "Request refused.")
        elif not size.isdigit() or int(size) > 1 << 20 or "transfer-encoding" in req.headers:
            r = error(413, "too_large", "That request is too large.")
        else:
            r = await call_next(req)
        r.headers.update(HEADERS)
        return r

    @app.exception_handler(AppError)
    async def app_error(_, e):
        return error(e.status, e.code, e.message)

    @app.exception_handler(GitLabError)
    async def gitlab_error(_, e):
        return error({"token_cannot_write": 403, "rejected": 409}.get(e.code, 502), "gitlab_" + e.code, e.message)

    @app.exception_handler(AIError)
    async def ai_error(_, e):
        return error({"bad_address": 400, "no_key": 409}.get(e.code, 502), "ai_" + e.code, e.message)

    @app.exception_handler(GitError)
    async def git_error(_, e):
        return error({"not_found": 404, "bad_pattern": 400}.get(e.code, 502), e.code, e.message)

    @app.exception_handler(RequestValidationError)
    async def invalid(_, e):
        return error(422, "invalid", "That request is not valid.")

    @app.exception_handler(Exception)
    async def unexpected(_, e):
        return error(500, "internal", "Something went wrong in Roz Lens.")

    # --- session ---
    @app.get("/api/session")
    def session(req: Request):
        return {"csrf": access.session(req)}

    @app.post("/api/session")
    def start_session():
        """The guard has already checked that the request comes from this app's own page."""
        r = JSONResponse({"csrf": access.csrf})
        r.set_cookie(access.cookie, access.sid, httponly=True, samesite="strict", path="/")
        return r

    # --- setup ---
    @app.get("/api/status")
    def status():
        return s.status()

    @app.put("/api/gitlab")
    def configure(url: Annotated[str, Body(max_length=500)], ssh_host: Annotated[str, Body(max_length=253)] = ""):
        s.configure(url, ssh_host)
        return s.status()

    @app.put("/api/token")
    def token(token: Annotated[str, Body(max_length=255)], remember: Annotated[bool, Body()] = False):
        return s.set_token(token, remember)

    @app.delete("/api/token", status_code=204)
    def forget():
        s.forget_token()

    # Models. The only route that reaches a model is the test, which sends one fixed sentence.
    @app.get("/api/ai/models")
    def ai_models():
        return s.ai_models()

    @app.put("/api/ai/models/{name}", status_code=204)
    def save_ai_model(name: ModelName, address: Annotated[str, Body(min_length=1, max_length=500)], model: Annotated[str, Body(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/@\-]{0,199}$")],
                      key: Annotated[str, Body(pattern=r"^[\x21-\x7e]{0,500}$")] = "", remember: Annotated[bool, Body()] = False,
                      time_limit: Annotated[int, Body(ge=1, le=60)] = 10, thinking_off: Annotated[bool, Body()] = False,
                      reviews_at_once: Annotated[int, Body(ge=1, le=8)] = 2):
        s.save_ai_model(name, address, model, key, remember, time_limit, thinking_off, reviews_at_once)

    @app.delete("/api/ai/models/{name}", status_code=204)
    def delete_ai_model(name: ModelName):
        s.delete_ai_model(name)

    @app.post("/api/ai/models/{name}/test")
    def test_ai_model(name: ModelName):
        return s.test_ai_model(name)

    @app.put("/api/ai/default", status_code=204)
    def ai_default(name: Annotated[str, Body(embed=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._\-]{0,39}$")]):
        s.set_ai_default(name)

    # Reviews by a model: each is a run that is kept. Starting one sends this version's changed lines, and only when the user asks.
    @app.get("/api/revisions/{rev}/ai/runs")
    def ai_runs(rev: int):
        return s.ai_runs(rev)

    @app.post("/api/revisions/{rev}/ai/runs", status_code=202)
    def start_ai_run(rev: int, name: Annotated[str, Body(pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._\-]{0,39}$")], profile: Annotated[Literal["quick"], Body()] = "quick"):
        return s.start_ai_run(rev, name, profile)

    @app.get("/api/ai/runs/{run}")
    def ai_run(run: int):
        return s.ai_run(run)

    @app.get("/api/ai/queue")
    def ai_queue():
        """The reviews running and waiting, over all merge requests (issue #38). It reads this app's own records only."""
        return s.ai_queue()

    @app.post("/api/ai/runs/{run}/cancel", status_code=204)
    def cancel_ai_run(run: int):
        s.cancel_ai_run(run)

    @app.post("/api/ai/findings/{finding}/draft", status_code=201)
    def draft_ai_finding(finding: int):
        return {"id": s.draft_ai_finding(finding)}

    @app.post("/api/ai/findings/{finding}/dismiss", status_code=204)
    def dismiss_ai_finding(finding: int):
        s.dismiss_ai_finding(finding)

    # The chat (issue #32, AD-28): asking sends the question, what is attached to it and the conversation so far, and only when the user sends it.
    @app.post("/api/revisions/{rev}/chat-attachment")
    def chat_attachment(rev: int, a: ChatAttachment):
        return s.chat_attachment(rev, a.model_dump())

    @app.get("/api/revisions/{rev}/chats")
    def chats(rev: int):
        return s.chats(rev)

    @app.post("/api/revisions/{rev}/chats", status_code=202)
    def new_chat(rev: int, q: Question):
        return s.ask_chat(rev, q.question, [a.model_dump() for a in q.attachments], q.name)

    @app.post("/api/revisions/{rev}/chats/{chat_id}/messages", status_code=202)
    def ask_chat(rev: int, chat_id: int, q: Question):
        return s.ask_chat(rev, q.question, [a.model_dump() for a in q.attachments], q.name, chat_id)

    @app.get("/api/chats/{chat_id}")
    def chat_(chat_id: int):
        return s.chat(chat_id)

    @app.post("/api/chats/{chat_id}/stop", status_code=204)
    def stop_chat(chat_id: int):
        s.stop_chat(chat_id)

    @app.delete("/api/chats/{chat_id}", status_code=204)
    def delete_chat(chat_id: int):
        s.delete_chat(chat_id)

    @app.post("/api/chat/answers/{message}/draft", status_code=201)
    def draft_chat_answer(message: int, inline: Annotated[bool, Body(embed=True)] = False):
        return {"id": s.draft_chat_answer(message, inline)}

    @app.get("/api/preferences")
    def preferences():
        return Preferences(**(s.setting("preferences") or {}))

    @app.put("/api/preferences", status_code=204)
    def save_preferences(p: Preferences):
        s.put_setting("preferences", p.model_dump())

    # --- finding merge requests ---
    @app.get("/api/repositories")
    def repositories():
        return s.repositories()

    @app.post("/api/repositories")
    def add_repository(project: Annotated[str, Body(embed=True, max_length=500)]):
        return s.add_repository(project)

    @app.delete("/api/repositories/{repo_id}", status_code=204)
    def remove_repository(repo_id: int):
        s.remove_repository(repo_id)

    @app.get("/api/repositories/{repo_id}/merge-requests")
    def merge_requests(repo_id: int, state: Literal["opened", "merged", "closed", "all"] = "opened", page: Annotated[int, Query(ge=1, le=100000)] = 1):
        return s.merge_requests(repo_id, state, page)

    @app.get("/api/recent")
    def recent():
        return s.recent()

    @app.post("/api/open")
    def open_mr(url: Annotated[str | None, Body(max_length=2000)] = None, project: Annotated[str | None, Body(max_length=500)] = None, iid: Annotated[int | None, Body(ge=1)] = None):
        if url:
            project, iid = s.parse_mr_url(url)
        if not project or not iid:
            raise AppError(422, "invalid", "Give a merge request link, or a project and number.")
        return s.open_mr(project, iid)

    # --- one revision ---
    @app.get("/api/revisions/{rev}")
    def revision(rev: int):
        return s.revision(rev)

    @app.get("/api/revisions/{rev}/remote")
    def remote(rev: int):
        return s.remote(rev)

    @app.put("/api/revisions/{rev}/current", status_code=204)
    def use_revision(rev: int):
        s.use_revision(rev)

    @app.get("/api/revisions/{rev}/commit-files")
    def commit_files(rev: int, commit: Annotated[str, Query(pattern=r"^(since:)?[0-9a-f]{40}$")]):
        return s.commit_files(rev, commit)

    @app.get("/api/revisions/{rev}/diff")
    def diff(rev: int, path: Path1, commit: Commit = None, ignore_whitespace: bool = False):
        return s.diff(rev, path, commit, ignore_whitespace)

    @app.get("/api/revisions/{rev}/tree")
    def tree(rev: int):
        return s.tree(rev)

    @app.get("/api/revisions/{rev}/file")
    def file(rev: int, path: Path1):
        return s.file(rev, path)

    @app.get("/api/revisions/{rev}/history")
    def history(rev: int, path: Path1):
        return s.history(rev, path)

    @app.get("/api/revisions/{rev}/blame")
    def blame(rev: int, path: Path1):
        return s.blame(rev, path)

    @app.get("/api/navigation")
    def navigation():
        return s.navigation()

    @app.get("/api/revisions/{rev}/navigate/{op}")
    def navigate(rev: int, op: Literal["definition", "references", "hover", "callers"], path: Path1, line: Annotated[int, Query(ge=1, le=10_000_000)], column: Annotated[int, Query(ge=1, le=100_000)]):
        return s.navigate(rev, op, path, line, column)

    @app.get("/api/revisions/{rev}/outline")
    def outline(rev: int, path: Path1):
        return s.navigate(rev, "outline", path)

    @app.get("/api/revisions/{rev}/symbols")
    def symbols(rev: int, q: Annotated[str, Query(min_length=1, max_length=200, pattern=r"^[^\n\x00]+$")], language: Literal["python", "java"]):
        return s.navigate(rev, "symbols", query=q, language=language)

    @app.get("/api/revisions/{rev}/search")
    def search(rev: int, q: Annotated[str, Query(min_length=1, max_length=1000, pattern=r"^[^\n\x00]+$")], regex: bool = False, case: bool = False, glob: Annotated[str, Query(max_length=500, pattern=r"^[^\n\x00]*$")] = ""):
        return s.search(rev, q, regex, case, glob.strip())

    @app.get("/api/revisions/{rev}/pipelines")
    def pipelines(rev: int):
        return s.pipelines(rev)

    @app.get("/api/revisions/{rev}/discussions")
    def discussions(rev: int):
        return s.discussions(rev)

    @app.post("/api/revisions/{rev}/discussions/{discussion}/reply", status_code=201)
    def reply(rev: int, discussion: Discussion, body: Annotated[Text, Body(embed=True)]):
        return s.reply(rev, discussion, body)

    @app.put("/api/revisions/{rev}/discussions/{discussion}/resolved", status_code=204)
    def resolve(rev: int, discussion: Discussion, resolved: Annotated[bool, Body(embed=True)]):
        s.resolve(rev, discussion, resolved)

    @app.patch("/api/revisions/{rev}/discussions/{discussion}/notes/{note}", status_code=204)
    def edit_note(rev: int, discussion: Discussion, note: Annotated[int, FastPath(ge=1)], body: Annotated[Text, Body(embed=True)]):
        s.edit_note(rev, discussion, note, body)

    @app.delete("/api/revisions/{rev}/discussions/{discussion}/notes/{note}", status_code=204)
    def delete_note(rev: int, discussion: Discussion, note: Annotated[int, FastPath(ge=1)]):
        s.delete_note(rev, discussion, note)

    @app.post("/api/drafts/{draft_id}/send")
    def send_draft(draft_id: int):
        return s.send_draft(draft_id)

    @app.put("/api/revisions/{rev}/viewed", status_code=204)
    def viewed(rev: int, path: Annotated[str, Body(max_length=4096)], viewed: Annotated[bool, Body()]):
        s.set_viewed(rev, path, viewed)

    @app.put("/api/revisions/{rev}/tabs", status_code=204)
    def tabs(rev: int, t: Tabs):
        s._revision(rev)
        s.put_setting(f"tabs:{rev}", t.model_dump())

    # --- drafts: stored on this computer only ---
    @app.get("/api/revisions/{rev}/drafts")
    def drafts(rev: int):
        return s.drafts(rev)

    @app.post("/api/revisions/{rev}/drafts", status_code=201)
    def add_draft(rev: int, d: NewDraft):
        if d.path is None:
            return {"id": s.add_draft(rev, d.body)}
        if not d.start or not d.end:
            raise AppError(422, "invalid", "An inline draft needs a line.")
        return {"id": s.add_draft(rev, d.body, d.path, (d.start.side, d.start.line), (d.end.side, d.end.line))}

    @app.patch("/api/drafts/{draft_id}", status_code=204)
    def edit_draft(draft_id: int, body: Annotated[Text, Body(embed=True)]):
        s.edit_draft(draft_id, body)

    @app.delete("/api/drafts/{draft_id}", status_code=204)
    def delete_draft(draft_id: int):
        s.delete_draft(draft_id)

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def unknown(rest: str) -> Response:
        return error(404, "not_found", "There is no such request.")

    if static:
        app.mount("/", StaticFiles(directory=static, html=True))
    return app
