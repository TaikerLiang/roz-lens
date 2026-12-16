"""Spike T0.8: localhost request protection. Not production code."""
import hmac, secrets
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse

CSP = "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; connect-src 'self'; worker-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"


def make_app(port):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    host, origin = f"127.0.0.1:{port}", f"http://127.0.0.1:{port}"
    app.state.code = secrets.token_urlsafe(16)      # printed to the terminal, typed by the user, single use
    sessions = {}                                    # sid -> csrf

    def denied(h, cookies, mutation, ws=False):
        if h.get("host") != host: return "host"
        o = h.get("origin")
        if o is not None and o != origin or (o is None and (mutation or ws)): return "origin"
        if h.get("sec-fetch-site") not in (None, "same-origin", "none"): return "fetch-site"
        return None

    @app.middleware("http")
    async def guard(req: Request, nxt):
        mut = req.method not in ("GET", "HEAD")
        why = denied(req.headers, req.cookies, mut)
        if not why and req.url.path.startswith("/api/"):
            csrf = sessions.get(req.cookies.get("rw_session", ""))
            if csrf is None: why = "session"
            elif mut and not hmac.compare_digest(csrf, req.headers.get("x-csrf-token", "")): why = "csrf"
        r = JSONResponse({"error": why}, 403) if why else await nxt(req)
        r.headers.update({"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})
        return r

    @app.get("/")
    async def index(): return HTMLResponse("<!doctype html><title>spike</title>")

    @app.post("/bootstrap")
    async def bootstrap(req: Request):
        code, given = app.state.code, (await req.json()).get("code", "")
        if not code or not hmac.compare_digest(code, given): return JSONResponse({"error": "code"}, 403)
        app.state.code = None
        sid, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32); sessions[sid] = csrf
        r = JSONResponse({"csrf": csrf}); r.set_cookie("rw_session", sid, httponly=True, samesite="strict", path="/"); return r

    @app.get("/api/ping")
    async def ping(): return {"ok": True}

    @app.post("/api/drafts")
    async def drafts(): return {"ok": True}

    @app.get("/api/events")
    async def events():
        async def g():
            for i in range(3): yield f"id: {i}\ndata: {i}\n\n"
        return StreamingResponse(g(), media_type="text/event-stream")

    @app.websocket("/api/lsp")
    async def lsp(ws: WebSocket):
        if denied(ws.headers, ws.cookies, False, ws=True) or ws.cookies.get("rw_session", "") not in sessions:
            await ws.close(1008); return
        await ws.accept(); await ws.send_text("ok"); await ws.close()
    return app
