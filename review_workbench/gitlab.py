"""Read-only GitLab client (AD-4). Callers name an operation; there is no method, path or URL parameter,
so it cannot act as a proxy. M1a contains no GitLab write code at all."""
import json
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
from types import MappingProxyType

_PROJECT = "/projects/{project}"
_MR = _PROJECT + "/merge_requests/{iid}"
READ_OPS = MappingProxyType({
    "token_self": "/personal_access_tokens/self",
    "project": _PROJECT,
    "mr_list": _PROJECT + "/merge_requests",
    "mr": _MR,
    "mr_versions": _MR + "/versions",
    "mr_diffs": _MR + "/diffs",
    "mr_changes": _MR + "/changes",  # replaces mr_diffs on older GitLab versions
    "mr_discussions": _MR + "/discussions",
    "mr_pipelines": _MR + "/pipelines",
    "pipeline_jobs": _PROJECT + "/pipelines/{pipeline}/jobs",
})
QUERY = MappingProxyType({"page": r"\d{1,6}", "per_page": r"\d{1,3}", "state": r"opened|merged|closed|all"})
PROJECT = re.compile(r"[A-Za-z0-9_][\w.\-]*(/[A-Za-z0-9_][\w.\-]*)+")
MAX_BODY = 32 << 20
MESSAGES = {
    "unauthorized": "GitLab rejected the token. It may have expired or been revoked.",
    "forbidden": "Your GitLab account is not allowed to see this.",
    "not_found": "GitLab could not find this. It may not exist, or your account may not have access.",
    "rate_limited": "GitLab is limiting requests. Wait a moment and try again.",
    "redirect_refused": "GitLab answered with a redirect, which is refused for safety. Check the GitLab address.",
    "http_error": "GitLab reported a server error.",
    "tls_error": "The secure connection to GitLab could not be verified. A company CA file may be needed (--ca-file).",
    "unreachable": "GitLab could not be reached. Check your network connection.",
    "response_too_large": "GitLab's response was too large to handle safely.",
    "not_json": "The server's answer was not GitLab API data. Check the GitLab address.",
    "token_not_read_only": "This token can write to GitLab. Create one with only the read_api scope.",
    "token_missing_scope": "This token does not have the read_api scope.",
    "token_unverifiable": "This GitLab cannot confirm what the token is allowed to do, so it was refused.",
}


class GitLabError(Exception):
    def __init__(self, code, status=None):
        super().__init__(code)
        self.code, self.status, self.message = code, status, MESSAGES[code]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # following one could send the token to another server


def check_origin(url):
    u = urllib.parse.urlsplit(url.strip().rstrip("/"))
    loopback = u.hostname in ("127.0.0.1", "::1")
    if not u.hostname or u.username or u.password or u.query or u.fragment or not (u.scheme == "https" or (u.scheme == "http" and loopback)):
        raise ValueError("Enter the GitLab address as https://host, without a user name or query.")
    return u


class ReadClient:
    def __init__(self, url, token, ca_file=None, timeout=30):
        self._base, self._token, self._timeout = check_origin(url).geturl() + "/api/v4", token, timeout
        https = urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=ca_file))
        local = [urllib.request.ProxyHandler({})] if check_origin(url).scheme == "http" else []  # loopback never goes through a proxy
        self._open = urllib.request.build_opener(_NoRedirect, https, *local).open

    def __repr__(self):
        return "ReadClient(<redacted>)"

    def get(self, op, project=None, iid=None, pipeline=None, **query):
        path = READ_OPS[op]
        if type(project) is int and project > 0:
            project = str(project)
        elif project is not None and not (type(project) is str and PROJECT.fullmatch(project) and ".." not in project):
            raise ValueError("invalid project path")
        if any(n is not None and (type(n) is not int or n < 1) for n in (iid, pipeline)):
            raise ValueError("ids must be positive integers")
        if any(k not in QUERY or not re.fullmatch(QUERY[k], str(v)) for k, v in query.items()):
            raise ValueError("query not allowed")
        url = self._base + path.format(project=urllib.parse.quote(project or "", safe=""), iid=iid, pipeline=pipeline)
        if query:
            url += "?" + urllib.parse.urlencode(query)
        headers = {"PRIVATE-TOKEN": self._token, "Accept": "application/json", "User-Agent": "review-workbench"}
        try:
            with self._open(urllib.request.Request(url, method="GET", headers=headers), timeout=self._timeout) as r:
                body, reply = r.read(MAX_BODY + 1), r.headers
        except urllib.error.HTTPError as e:
            known = {401: "unauthorized", 403: "forbidden", 404: "not_found", 429: "rate_limited"}
            raise GitLabError(known.get(e.code, "redirect_refused" if 300 <= e.code < 400 else "http_error"), e.code) from None
        except urllib.error.URLError as e:
            raise GitLabError("tls_error" if isinstance(e.reason, ssl.SSLError) else "unreachable") from None
        except ssl.SSLError:
            raise GitLabError("tls_error") from None
        except OSError:
            raise GitLabError("unreachable") from None
        if len(body) > MAX_BODY:
            raise GitLabError("response_too_large")
        try:
            return json.loads(body), reply
        except ValueError:
            raise GitLabError("not_json") from None

    def page(self, op, page=1, per_page=20, **k):
        """Returns (items, next page or None)."""
        data, reply = self.get(op, page=page, per_page=per_page, **k)
        following = reply.get("X-Next-Page")
        if following is None:  # some proxies and versions send only Link
            following = str(page + 1) if 'rel="next"' in (reply.get("Link") or "") else ""
        return data, int(following) if following.strip() else None

    def pages(self, op, per_page=50, limit=200, **k):
        """Returns (items, complete)."""
        out, page = [], 1
        for _ in range(limit):
            data, page = self.page(op, page=page, per_page=per_page, **k)
            out += data
            if page is None:
                return out, True
        return out, False

    def verify_read_only(self):
        """Fails closed (AD-12): a token is refused unless GitLab confirms that it can only read."""
        try:
            data, _ = self.get("token_self")
        except GitLabError as e:
            if e.code in ("not_found", "forbidden", "http_error", "not_json"):
                raise GitLabError("token_unverifiable", e.status) from None
            raise
        scopes = data.get("scopes") if isinstance(data, dict) else None
        if not isinstance(scopes, list) or not scopes or not all(isinstance(s, str) for s in scopes):
            raise GitLabError("token_unverifiable")
        if not all(s.startswith("read_") for s in scopes):
            raise GitLabError("token_not_read_only")
        if "read_api" not in scopes:
            raise GitLabError("token_missing_scope")


def check_ssh_url(url, host):
    """The address comes from GitLab's reply, so it must match the host the user configured."""
    m = re.fullmatch(r"(?:ssh://)?([A-Za-z0-9_][\w.\-]*)@([A-Za-z0-9][A-Za-z0-9.\-]*)(?::\d+/|[:/])([\w.\-/]+)", url or "")
    if not m or m[2].lower() != host.lower() or ".." in m[3]:
        raise ValueError("ssh host mismatch")
    return url
