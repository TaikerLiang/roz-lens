"""Read-only GitLab client. Callers name an operation; there is no method, path or URL parameter, so it cannot act as a proxy."""
import json, re, ssl, urllib.error, urllib.parse, urllib.request
from types import MappingProxyType as Frozen

P = "/projects/{project}"; MR = P + "/merge_requests/{iid}"
READ_OPS = Frozen({
    "version": "/version", "metadata": "/metadata", "token_self": "/personal_access_tokens/self",
    "project": P, "mr_list": P + "/merge_requests", "mr": MR, "mr_versions": MR + "/versions", "mr_diffs": MR + "/diffs", "mr_changes": MR + "/changes",
    "mr_commits": MR + "/commits", "mr_discussions": MR + "/discussions", "mr_draft_notes": MR + "/draft_notes", "mr_approvals": MR + "/approvals",
    "mr_pipelines": MR + "/pipelines", "pipeline_jobs": P + "/pipelines/{pipeline}/jobs",
})
QUERY = Frozen({"page": r"\d{1,6}", "per_page": r"\d{1,3}", "state": r"opened|merged|closed|all"})
PROJECT = re.compile(r"[A-Za-z0-9_][\w.\-]*(/[A-Za-z0-9_][\w.\-]*)+")
MAX_BODY = 32 << 20


class GitLabError(Exception):
    def __init__(self, kind, status=None): super().__init__(kind); self.kind, self.status = kind, status


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None      # a redirect could carry the token elsewhere


def check_origin(url):
    u = urllib.parse.urlsplit(url.rstrip("/"))
    loop = u.hostname in ("127.0.0.1", "::1")
    if not u.hostname or u.username or u.password or u.query or u.fragment or not (u.scheme == "https" or u.scheme == "http" and loop): raise ValueError("GitLab URL must be https://host[:port][/path] with no credentials")
    return u


class ReadClient:
    def __init__(self, url, token, ca_file=None, timeout=30):
        self._base = check_origin(url).geturl() + "/api/v4"; self._token, self._timeout = token, timeout
        ctx = ssl.create_default_context(cafile=ca_file)
        self._open = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=ctx)).open

    def __repr__(self): return "ReadClient(<redacted>)"

    def get(self, op, project=None, iid=None, pipeline=None, **query):
        path = READ_OPS[op]
        if project is not None and not (isinstance(project, str) and PROJECT.fullmatch(project) and ".." not in project): raise ValueError("invalid project path")
        for n in (iid, pipeline):
            if n is not None and (type(n) is not int or n < 1): raise ValueError("ids must be positive integers")
        for k, v in query.items():
            if k not in QUERY or not re.fullmatch(QUERY[k], str(v)): raise ValueError("query not allowed")
        url = self._base + path.format(project=urllib.parse.quote(project or "", safe=""), iid=iid, pipeline=pipeline) + ("?" + urllib.parse.urlencode(query) if query else "")
        req = urllib.request.Request(url, method="GET", headers={"PRIVATE-TOKEN": self._token, "Accept": "application/json", "User-Agent": "gitlab-read-probe"})
        try:
            with self._open(req, timeout=self._timeout) as r: body, headers = r.read(MAX_BODY + 1), r.headers
        except urllib.error.HTTPError as e:
            kind = {401: "unauthorized", 403: "forbidden", 404: "not_found", 429: "rate_limited"}.get(e.code, "redirect_refused" if 300 <= e.code < 400 else "http_error"); raise GitLabError(kind, e.code) from None
        except ssl.SSLError: raise GitLabError("tls_error") from None
        except urllib.error.URLError as e: raise GitLabError("tls_error" if isinstance(e.reason, ssl.SSLError) else "unreachable") from None
        except (TimeoutError, OSError): raise GitLabError("unreachable") from None
        if len(body) > MAX_BODY: raise GitLabError("response_too_large")
        try: return json.loads(body), headers
        except ValueError: raise GitLabError("not_json") from None

    def pages(self, op, per_page=20, max_pages=200, **k):
        """Returns (items, pages_read, complete)."""
        out, page = [], 1
        while True:
            data, h = self.get(op, page=page, per_page=per_page, **k); out += data
            nxt = h.get("X-Next-Page")
            more = nxt.strip() if nxt is not None else ('rel="next"' in (h.get("Link") or "") and str(page + 1))
            if not more: return out, page, True
            if page >= max_pages: return out, page, False
            page = int(more)
