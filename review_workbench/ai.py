"""Language models, reached through the OpenAI-compatible chat completions API (FR-11). This is the only module that talks to a model.
Whatever is in the messages leaves this computer, so callers decide what to send; nothing here reads code or GitLab by itself.
The API key goes only to the configured address: redirects are refused. No content is ever logged."""
import errno
import http.client
import json
import os
import re
import select
import socket
import ssl
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

MAX_INPUT, MAX_OUTPUT = 2_000_000, 4 << 20  # characters sent; bytes received in one answer, thinking included, so a model that never stops thinking is stopped too
LIMIT, TEST_LIMIT = 600, 120  # seconds one request may take, from sending it until its answer ends: by default (each model has its own), and at most for a connection test
MESSAGES = {
    "bad_address": "Enter the full address, such as https://host/v1 (http works too), without a user name or query.",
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
    "thinking_refused": "The model service does not accept the option that turns off thinking. Untick “Turn off thinking” for this model in Settings.",
    "cut_short": "The answer stopped before it was complete.",
    "not_a_review": "The answer could not be read as a review. Try again, or try another model.",
}


class AIError(Exception):
    def __init__(self, code, status=None, detail=None, note=None):
        super().__init__(code)
        self.code, self.status, self.detail = code, status, detail
        self.message = MESSAGES[code] + (f" {note}" if note else "") + (f" It said: {detail}" if detail else "")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # following one could send the key to another server


def _shut(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


class _Call:
    """The connection of one request, which another thread can end at any moment: at the time limit, or to cancel, also while the request is still
    waiting for the model to start answering. Ending it shuts the socket down, so a read that is waiting returns at once."""

    def __init__(self, seconds):
        self._lock, self._sock, self.ended = threading.Lock(), None, None  # ended: "late" or "closed"
        self._timer = threading.Timer(seconds, self.end, ("late",))
        self._timer.daemon = True
        self._timer.start()

    def _wait(self, done):
        while not done():
            if self.ended:
                raise OSError("ended")

    def connect(self, address, timeout, source_address=None, *rest):
        """Like socket.create_connection, except that ending the call also stops a name still being looked up or a connection still being made."""
        found = []

        def look_up():
            try:
                found.append(socket.getaddrinfo(*address, 0, socket.SOCK_STREAM))
            except OSError as e:
                found.append(e)
        lookup = threading.Thread(target=look_up, daemon=True)  # left to finish by itself if the call ends first
        lookup.start()
        self._wait(lambda: lookup.join(0.1) or not lookup.is_alive())
        if isinstance(found[0], OSError):
            raise found[0]
        error = OSError("no address")
        for family, kind, proto, _, addr in found[0]:
            sock = None
            try:
                sock = socket.socket(family, kind, proto)  # inside: a family this computer does not support moves on to the next address
                if source_address:
                    sock.bind(source_address)
                sock.setblocking(False)
                if sock.connect_ex(addr) not in (0, errno.EINPROGRESS, errno.EWOULDBLOCK):
                    raise OSError("not connected")
                self._wait(lambda: select.select([], [sock], [], 0.1)[1])
                if code := sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR):
                    raise OSError(code, os.strerror(code))
                sock.settimeout(timeout)
                return self.attach(sock)
            except OSError as e:
                if sock:
                    sock.close()
                error = e
                if self.ended:
                    break
        raise error

    def attach(self, sock):
        """Called with each connection once it is made. A copy of the socket is kept: it stays valid when TLS takes the socket over."""
        with self._lock:
            if self._sock:
                self._sock.close()
            self._sock = sock.dup()
            if self.ended:
                _shut(self._sock)
        return sock

    def end(self, why="closed"):
        with self._lock:
            self.ended = self.ended or why
            if self._sock:
                _shut(self._sock)
        self._timer.cancel()

    def finish(self):
        self._timer.cancel()
        with self._lock:
            if self._sock:
                self._sock.close()
                self._sock = None


class _Tracked:
    """Hands each new connection of a request to the request's _Call."""

    def do_open(self, http_class, req, **kwargs):
        def connection(*a, **k):
            h = http_class(*a, **k)
            h._create_connection = req.call.connect
            return h
        return super().do_open(connection, req, **kwargs)


class _HTTP(_Tracked, urllib.request.HTTPHandler):
    pass


class _HTTPS(_Tracked, urllib.request.HTTPSHandler):
    pass


def check_address(url):
    """The base address of an OpenAI-compatible API, such as https://host/v1, over https or plain http (AD-24). Refuses only what could not work."""
    u = urllib.parse.urlsplit(url.strip())
    path = re.sub(r"/chat/completions/?$", "", u.path).rstrip("/")
    if u.scheme not in ("https", "http") or not u.hostname or u.username or u.password or u.query or u.fragment or not re.fullmatch(r"[!-~]*", path):
        raise AIError("bad_address")
    return f"{u.scheme}://{u.netloc}{path}"


@dataclass
class Reply:
    text: str = ""
    model: str | None = None  # the model the service says it used
    finish: str | None = None  # "stop", or "length" when the answer was cut at the limit
    usage: dict = field(default_factory=dict)  # input and output tokens, when the service reports them
    tool_calls: list = field(default_factory=list)  # the functions the model asks for: [{id, type: function, function: {name, arguments}}], arguments as JSON text


def size(messages):
    """Characters a request sends: each message's text and the functions an answer asked for."""
    return sum(len(m["content"]) + (len(json.dumps(m["tool_calls"])) if "tool_calls" in m else 0) for m in messages)


def _calls(raw):
    """Function calls as one whole answer names them, in the shape a later request sends them back; anything else is left out."""
    return [{"id": c.get("id") if isinstance(c.get("id"), str) else "", "type": "function", "function": {k: f.get(k) if isinstance(f.get(k), str) else "" for k in ("name", "arguments")}}
            for c in raw if isinstance(c, dict) and isinstance(f := c.get("function"), dict)] if isinstance(raw, list) else []


class Stream:
    """Pieces of one answer as they arrive. The request is sent when iteration starts; iterate to the end, or call close() to stop it at any moment.
    The whole answer is in reply. What a thinking model reasons before answering is not part of the answer and is not kept: it is counted in
    `thinking`, and each piece of it yields an empty piece, so that the reader can show that the model is working."""

    def __init__(self, gateway, body):
        self._g, self._body, self._call, self._r, self.reply, self.thinking = gateway, body, _Call(gateway.limit), None, Reply(), 0

    def close(self):
        """Safe to call from another thread: it also ends a request that is waiting for the model."""
        self._call.end()

    def __iter__(self):
        done, size, call, calls = False, 0, self._call, {}
        try:
            if call.ended:  # closed before it was sent
                raise AIError("cut_short")
            self._r = self._g._ask(self._body, call)
            if "json" in (self._r.headers.get("Content-Type") or ""):  # a service that ignores the request to stream
                raw = self._r.read(MAX_OUTPUT + 1)
                if call.ended:  # ending the call can end the data normally
                    raise self._g._stopped(call)
                self.reply = _whole(raw)
                yield self.reply.text
                return
            for raw in self._r:
                if not raw.startswith(b"data:") or (data := raw[5:].strip()) == b"":
                    continue
                if data == b"[DONE]":
                    done = True
                    break
                chunk = json.loads(data)
                if chunk.get("error"):
                    raise AIError("http_error", detail=self._g._clean(chunk["error"]))
                _usage(self.reply, chunk)
                for choice in chunk.get("choices") or []:
                    delta = choice.get("delta") or {}
                    piece = delta.get("content") or ""
                    thoughts = [v for k, v in delta.items() if k not in ("role", "content") and isinstance(v, str)]  # reasoning_content, reasoning, or however a service names it
                    asked = delta.get("tool_calls") or []  # a function call arrives in pieces: its id and name first, then its arguments a few characters at a time
                    self.reply.finish = choice.get("finish_reason") or self.reply.finish
                    size += len(piece.encode()) + sum(len(t.encode()) for t in thoughts) + (len(json.dumps(asked)) if asked else 0)
                    if size > MAX_OUTPUT:
                        raise AIError("too_large")
                    for c in asked:
                        one = calls.setdefault(c.get("index", len(calls)), {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                        f = c.get("function") or {}
                        one["id"], one["function"]["name"] = c.get("id") or one["id"], f.get("name") or one["function"]["name"]
                        one["function"]["arguments"] += f.get("arguments") or ""
                    self.thinking += sum(map(len, thoughts))
                    self.reply.text += piece
                    if piece or any(thoughts) or asked:
                        yield piece
            self.reply.tool_calls = _calls([calls[k] for k in sorted(calls)])
            if call.ended:
                raise self._g._stopped(call)
            if not (done or self.reply.finish):
                raise AIError("cut_short")
        except (AIError, OSError, http.client.HTTPException, ValueError, AttributeError, TypeError) as e:  # timeouts are OSErrors too
            if call.ended == "late":
                raise self._g._late() from None
            if isinstance(e, AIError):
                raise
            raise (self._g._late() if isinstance(e, TimeoutError) else AIError("cut_short") if isinstance(e, (OSError, http.client.HTTPException)) else AIError("not_understood")) from None
        finally:
            call.finish()
            if self._r:
                self._r.close()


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
        reply = Reply(text=choice["message"].get("content") or "", finish=choice.get("finish_reason"), tool_calls=_calls(choice["message"].get("tool_calls")))
        if not isinstance(reply.text, str):
            raise TypeError
        _usage(reply, data)
        return reply
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise AIError("not_understood") from None


class Gateway:
    def __init__(self, address, key, model, ca_file=None, limit=LIMIT, thinking_off=False):
        """limit: seconds one request may take, from sending it until its answer ends. thinking_off: ask the model to answer without thinking first."""
        self._url, self._key, self.model, self.limit, self._thinking_off = check_address(address) + "/chat/completions", key, model, limit, thinking_off
        if not key:
            raise AIError("no_key")
        https = _HTTPS(context=ssl.create_default_context(cafile=ca_file))
        local = [urllib.request.ProxyHandler({})] if self._url.startswith("http://") else []  # this computer and internal http services are reached directly, not through a proxy
        self._open = urllib.request.build_opener(_NoRedirect, _HTTP, https, *local).open

    def __repr__(self):
        return "Gateway(<redacted>)"

    def _clean(self, error):
        """What the service said went wrong, short, on one line, and without anything that looks like a key."""
        text = error.get("message") if isinstance(error, dict) else error
        text = re.sub(r"[\x00-\x1f\x7f]+", " ", text if isinstance(text, str) else "").replace(self._key, "…")
        return re.sub(r"\b(sk|pk|key|gsk|xai)-[A-Za-z0-9_\-*.]{6,}|[A-Za-z0-9_\-*.]{40,}", "…", text).strip()[:300] or None

    def _late(self):
        minutes = self.limit / 60
        return AIError("timeout", note=f"It did not finish within {minutes:g} minute{'' if minutes == 1 else 's'}.")

    def _stopped(self, call):
        return self._late() if call.ended == "late" else AIError("cut_short")

    def _post(self, body, call):
        request = urllib.request.Request(self._url, method="POST", data=json.dumps(body).encode(),
                                         headers={"Authorization": "Bearer " + self._key, "Content-Type": "application/json", "Accept": "application/json, text/event-stream", "User-Agent": "review-workbench"})
        request.call = call
        try:
            return self._open(request, timeout=self.limit)
        except urllib.error.HTTPError as e:
            raw = b""
            try:
                raw = e.read(65536)
                said = json.loads(raw)
                error = said.get("error") or said.get("message")
            except (ValueError, AttributeError, OSError, http.client.HTTPException):
                error = None
            if call.ended:  # the limit, or a cancel, came while its text was arriving
                raise self._stopped(call) from None
            kind = json.dumps(error) if isinstance(error, dict) else ""
            if e.code in (401, 403):
                raise AIError("key_rejected", e.code) from None  # its text may quote part of the key
            if e.code == 429:
                raise AIError("rate_limited", e.code) from None
            if "context_length" in kind or "maximum context" in kind or e.code == 413:
                raise AIError("too_long", e.code) from None
            if 300 <= e.code < 400:
                raise AIError("redirect_refused", e.code) from None
            said = kind + str(error)
            if e.code == 400 and "chat_template_kwargs" in body and "chat_template_kwargs" in said:  # not sent again without it: turning thinking off was the user's choice
                raise AIError("thinking_refused", e.code, self._clean(error)) from None
            failure = AIError("not_found" if e.code == 404 else "rejected" if e.code < 500 else "http_error", e.code, self._clean(error))
            failure.refused = "max_tokens" if e.code == 400 and "max_completion_tokens" in said else "stream_options" if e.code == 400 and "stream_options" in said else \
                "tools" if e.code in (400, 422) and "tools" in body and "tool" in (said + raw.decode("utf-8", "replace")).lower() else None  # the caller asks again without them
            raise failure from None
        except (OSError, http.client.HTTPException) as e:  # URLError, certificate errors and timeouts are OSErrors too
            if call.ended:
                raise self._stopped(call) from None
            reason = e.reason if isinstance(e, urllib.error.URLError) else e
            raise (AIError("tls_error") if isinstance(reason, ssl.SSLError) else self._late() if isinstance(reason, TimeoutError) else AIError("unreachable")) from None

    def _body(self, messages, max_tokens, json_output, stream, tools=None):
        """tools: functions the model may ask for (the chat's, AD-29); then an answer may hold function calls, and later messages their results."""
        shapes = {("system", "content"), ("user", "content"), ("assistant", "content"), ("assistant", "content", "tool_calls"), ("tool", "content", "tool_call_id")}
        ok = isinstance(messages, list) and messages and all(isinstance(m, dict) and (m.get("role"), *sorted(set(m) - {"role"})) in shapes and isinstance(m["content"], str) for m in messages)
        if not ok or type(max_tokens) is not int or not 1 <= max_tokens <= 100_000 or not (tools is None or isinstance(tools, list) and tools):
            raise ValueError("invalid request to a model")
        if size(messages) > MAX_INPUT:
            raise AIError("too_long")
        body = {"model": self.model, "messages": messages, "stream": stream, "max_tokens": max_tokens, **({"response_format": {"type": "json_object"}} if json_output else {}), **({"tools": tools} if tools else {})}
        if stream:
            body["stream_options"] = {"include_usage": True}  # otherwise a stream does not say how many tokens it used
        if self._thinking_off:
            body["chat_template_kwargs"] = {"enable_thinking": False}  # understood by Qwen3 and similar models served through vLLM or SGLang
        return body

    def _ask(self, body, call):
        for _ in range(3):
            try:
                return self._post(body, call)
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
        body, call = self._body(messages, max_tokens, json_output, False), _Call(self.limit)
        try:
            with self._ask(body, call) as r:
                raw = r.read(MAX_OUTPUT + 1)
            if call.ended:
                raise self._stopped(call)
            return _whole(raw)
        except (OSError, http.client.HTTPException) as e:
            raise self._late() if call.ended == "late" or isinstance(e, TimeoutError) else AIError("cut_short") from None
        finally:
            call.finish()

    def stream(self, messages, max_tokens=4096, json_output=False, tools=None):
        """The answer piece by piece: see Stream."""
        return Stream(self, self._body(messages, max_tokens, json_output, True, tools))
