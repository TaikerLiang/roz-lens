"""Minimal LSP stdio client for the spike."""
import json, threading, queue, time


class Client:
    def __init__(self, proc):
        self.p, self.id, self.q, self.notes, self.wait = proc, 0, {}, [], threading.Condition()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        f = self.p.stdout
        while True:
            n = 0
            while (h := f.readline()) not in (b"\r\n", b""):
                if h.lower().startswith(b"content-length:"): n = int(h.split(b":")[1])
            if not n: return
            m = json.loads(f.read(n))
            if "method" in m and "id" in m:      # server->client request: answer minimally, never execute anything
                r = [None] * len(m["params"]["items"]) if m["method"] == "workspace/configuration" else None
                self._send({"jsonrpc": "2.0", "id": m["id"], "result": r})
            with self.wait:
                if "method" in m: self.notes.append(m)
                else: self.q[m["id"]] = m
                self.wait.notify_all()

    def _send(self, m):
        b = json.dumps(m).encode(); self.p.stdin.write(b"Content-Length: %d\r\n\r\n" % len(b) + b); self.p.stdin.flush()

    def notify(self, method, params): self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def req(self, method, params, timeout=60):
        self.id += 1; i = self.id; self._send({"jsonrpc": "2.0", "id": i, "method": method, "params": params})
        with self.wait:
            if not self.wait.wait_for(lambda: i in self.q, timeout): raise TimeoutError(method)
        m = self.q.pop(i)
        if "error" in m: raise RuntimeError(f"{method}: {m['error']}")
        return m["result"]

    def until(self, pred, timeout):
        with self.wait: return self.wait.wait_for(lambda: any(map(pred, self.notes)), timeout)
