"""Language models, reached through the OpenAI-compatible chat completions API (FR-11). This is the only module that talks to a model.
Whatever is in the messages leaves this computer, so callers decide what to send; nothing here reads code or GitLab by itself.
The API key goes only to the configured address: redirects are refused. No content is ever logged."""
import http.client
import json
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

MAX_INPUT, MAX_OUTPUT, DEADLINE = 2_000_000, 4 << 20, 600  # characters sent, bytes received, seconds for one answer
MESSAGES = {
    "bad_address": "Enter the address as https://host/path, without a user name or query.",
    "plain_http": "This address uses plain http: the API key and your code would cross the network unencrypted. Use the service's https address, or, if it has none, allow plain http for this model in Settings.",
    "no_key": "Enter the API key for this model in Settings.",
    "unreachable": "The model service could not be reached.",
    "tls_error": "The model service's certificate is not trusted on this computer.",
    "redirect_refused": "This address sent the request somewhere else, and the key is not sent on. It is probably a website and not the API: an API address usually ends in /v1.",
    "key_rejected": "The model service did not accept the API key.",
    "not_found": "The model service has no such address or model. Check the address and the model name.",
    "rate_limited": "The model service is busy, or the quota for this key is used up. Try again later.",
    "rejected": "The model service did not accept the request.",
    "too_long": "This is more text than the model can read at once.",
    "http_error": "The model service failed.",
    "not_understood": "The answer was not in the expected format. Is this an OpenAI-compatible address?",
    "too_large": "The answer was too large and was stopped.",
    "timeout": "The model took too long to answer.",
    "cut_short": "The answer stopped before it was complete.",
    "not_a_review": "The answer could not be read as a review. Try again, or try another model.",
}


class AIError(Exception):
    def __init__(self, code, status=None, detail=None):
        super().__init__(code)
        self.code, self.status, self.detail = code, status, detail
        self.message = MESSAGES[code] + (f" It said: {detail}" if detail else "")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # following one could send the key to another server


def check_address(url, allow_http=False):
    """The base address of an OpenAI-compatible API, such as https://host/v1. Plain http is accepted for this computer, and elsewhere only when
    the user allowed it for this model (AD-22)."""
    u = urllib.parse.urlsplit(url.strip())
    path = re.sub(r"/chat/completions/?$", "", u.path).rstrip("/")
    if u.scheme == "http" and u.hostname and u.hostname not in ("127.0.0.1", "::1") and not allow_http:
        raise AIError("plain_http")
    if not u.hostname or u.username or u.password or u.query or u.fragment or u.scheme not in ("https", "http") \
            or not re.fullmatch(r"[A-Za-z0-9._~/\-]*", path) or ".." in path:
        raise AIError("bad_address")
    return f"{u.scheme}://{u.netloc}{path}"


@dataclass
class Reply:
    text: str = ""
    model: str | None = None  # the model the service says it used
    finish: str | None = None  # "stop", or "length" when the answer was cut at the limit
    usage: dict = field(default_factory=dict)  # input and output tokens, when the service reports them


class Stream:
    """Pieces of one answer as they arrive. Iterate to the end, or call close() to stop the model early. The whole answer is in reply."""

    def __init__(self, response, clean):
        self._r, self._clean, self.reply, self._until = response, clean, Reply(), time.monotonic() + DEADLINE

    def close(self):
        """Safe to call from another thread: it also ends a read that is waiting for the model."""
        try:
            self._r.fp.raw._sock.shutdown(socket.SHUT_RDWR)
        except (AttributeError, OSError):
            pass
        self._r.close()

    def __iter__(self):
        done, size = False, 0
        try:
            if "json" in (self._r.headers.get("Content-Type") or ""):  # a service that ignores the request to stream
                self.reply = _whole(self._r.read(MAX_OUTPUT + 1))
                yield self.reply.text
                return
            for raw in self._r:
                if time.monotonic() > self._until:
                    raise AIError("timeout")
                if not raw.startswith(b"data:") or (data := raw[5:].strip()) == b"":
                    continue
                if data == b"[DONE]":
                    done = True
                    break
                chunk = json.loads(data)
                if chunk.get("error"):
                    raise AIError("http_error", detail=self._clean(chunk["error"]))
                _usage(self.reply, chunk)
                for choice in chunk.get("choices") or []:
                    piece = (choice.get("delta") or {}).get("content") or ""
                    self.reply.finish = choice.get("finish_reason") or self.reply.finish
                    size += len(piece.encode())
                    if size > MAX_OUTPUT:
                        raise AIError("too_large")
                    if piece:
                        self.reply.text += piece
                        yield piece
            if not (done or self.reply.finish):
                raise AIError("cut_short")
        except TimeoutError:
            raise AIError("timeout") from None
        except (OSError, http.client.HTTPException):
            raise AIError("cut_short") from None
        except (ValueError, AttributeError, TypeError):
            raise AIError("not_understood") from None
        finally:
            self.close()


def _usage(reply, data):
    u = data.get("usage")
    if isinstance(u, dict):
        reply.usage = {k: u[name] for k, name in (("input", "prompt_tokens"), ("output", "completion_tokens")) if type(u.get(name)) is int}
    if isinstance(data.get("model"), str):
        reply.model = data["model"][:100]


def _whole(raw):
    if len(raw) > MAX_OUTPUT:
        raise AIError("too_large")
    try:
        data = json.loads(raw)
        choice = data["choices"][0]
        reply = Reply(text=choice["message"].get("content") or "", finish=choice.get("finish_reason"))
        if not isinstance(reply.text, str):
            raise TypeError
        _usage(reply, data)
        return reply
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise AIError("not_understood") from None


class Gateway:
    def __init__(self, address, key, model, ca_file=None, timeout=120, allow_http=False):
        self._url, self._key, self.model, self._timeout = check_address(address, allow_http) + "/chat/completions", key, model, timeout
        if not key:
            raise AIError("no_key")
        https = urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=ca_file))
        local = [urllib.request.ProxyHandler({})] if self._url.startswith("http://") else []  # neither this computer nor an unencrypted service is reached through a proxy
        self._open = urllib.request.build_opener(_NoRedirect, https, *local).open

    def __repr__(self):
        return "Gateway(<redacted>)"

    def _clean(self, error):
        """What the service said went wrong, short, on one line, and without anything that looks like a key."""
        text = error.get("message") if isinstance(error, dict) else error
        text = re.sub(r"[\x00-\x1f\x7f]+", " ", text if isinstance(text, str) else "").replace(self._key, "…")
        return re.sub(r"\b(sk|pk|key|gsk|xai)-[A-Za-z0-9_\-*.]{6,}|[A-Za-z0-9_\-*.]{40,}", "…", text).strip()[:300] or None

    def _post(self, body):
        request = urllib.request.Request(self._url, method="POST", data=json.dumps(body).encode(),
                                         headers={"Authorization": "Bearer " + self._key, "Content-Type": "application/json", "Accept": "application/json, text/event-stream", "User-Agent": "review-workbench"})
        try:
            return self._open(request, timeout=self._timeout)
        except urllib.error.HTTPError as e:
            try:
                said = json.loads(e.read(65536))
                error = said.get("error") or said.get("message")
            except (ValueError, AttributeError, OSError, http.client.HTTPException):
                error = None
            kind = json.dumps(error) if isinstance(error, dict) else ""
            if e.code in (401, 403):
                raise AIError("key_rejected", e.code) from None  # its text may quote part of the key
            if e.code == 429:
                raise AIError("rate_limited", e.code) from None
            if "context_length" in kind or "maximum context" in kind or e.code == 413:
                raise AIError("too_long", e.code) from None
            if 300 <= e.code < 400:
                raise AIError("redirect_refused", e.code) from None
            failure = AIError("not_found" if e.code == 404 else "rejected" if e.code < 500 else "http_error", e.code, self._clean(error))
            said = kind + str(error)
            failure.refused = "max_tokens" if e.code == 400 and "max_completion_tokens" in said else "stream_options" if e.code == 400 and "stream_options" in said else None
            raise failure from None
        except urllib.error.URLError as e:
            raise AIError("tls_error" if isinstance(e.reason, ssl.SSLError) else "timeout" if isinstance(e.reason, TimeoutError) else "unreachable") from None
        except ssl.SSLError:
            raise AIError("tls_error") from None
        except TimeoutError:
            raise AIError("timeout") from None
        except (OSError, http.client.HTTPException):
            raise AIError("unreachable") from None

    def _ask(self, messages, max_tokens, json_output, stream):
        ok = isinstance(messages, list) and messages and all(isinstance(m, dict) and m.get("role") in ("system", "user", "assistant") and isinstance(m.get("content"), str) and set(m) == {"role", "content"} for m in messages)
        if not ok or type(max_tokens) is not int or not 1 <= max_tokens <= 100_000:
            raise ValueError("invalid request to a model")
        if sum(len(m["content"]) for m in messages) > MAX_INPUT:
            raise AIError("too_long")
        body = {"model": self.model, "messages": messages, "stream": stream, "max_tokens": max_tokens, **({"response_format": {"type": "json_object"}} if json_output else {})}
        if stream:
            body["stream_options"] = {"include_usage": True}  # otherwise a stream does not say how many tokens it used
        for _ in range(3):
            try:
                return self._post(body)
            except AIError as e:  # a refused request produced nothing, so asking again without the refused option costs nothing
                if getattr(e, "refused", None) == "max_tokens" and "max_tokens" in body:  # newer models name the limit differently
                    body["max_completion_tokens"] = body.pop("max_tokens")
                elif getattr(e, "refused", None) == "stream_options" and "stream_options" in body:
                    del body["stream_options"]
                else:
                    raise
        raise AIError("rejected")

    def complete(self, messages, max_tokens=4096, json_output=False):
        """One whole answer."""
        try:
            with self._ask(messages, max_tokens, json_output, False) as r:
                return _whole(r.read(MAX_OUTPUT + 1))
        except TimeoutError:
            raise AIError("timeout") from None
        except (OSError, http.client.HTTPException):
            raise AIError("cut_short") from None

    def stream(self, messages, max_tokens=4096, json_output=False):
        """The answer piece by piece: see Stream."""
        return Stream(self._ask(messages, max_tokens, json_output, True), self._clean)
