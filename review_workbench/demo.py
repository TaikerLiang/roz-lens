"""Synthetic GitLab and repository for --demo and the tests. Everything here is invented; nothing is copied from a real project.
The app talks to it over HTTP and Git exactly as it would to a real server, but it proves nothing about real GitLab."""
import hashlib
import http.server
import json
import os
import random
import re
import struct
import subprocess
import threading
import zlib
from pathlib import Path

from .diffmap import parse
from urllib.parse import parse_qs, unquote, urlsplit

PROJECT = "acme/payments/checkout-service"
TOKEN = "demo-token-not-a-secret"
MINA, JONAS, PRIYA = ({"id": i, "name": n, "username": u} for i, (n, u) in enumerate( (("Mina Okafor", "mokafor"), ("Jonas Weber", "jweber"), ("Priya Raman", "praman")), 1))
YOU = {"id": 99, "name": "You", "username": "you"}

SERVICE = '''package com.acme.checkout.payment;

import com.acme.checkout.ledger.LedgerClient;
import java.time.Clock;
import java.util.Optional;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

/**
 * Charges a customer's card and records the result in the ledger.
 */
@Service
public class PaymentService {

    private final CardGateway gateway;
    private final LedgerClient ledger;
    private final Clock clock;

    public PaymentService(CardGateway gateway, LedgerClient ledger, Clock clock) {
        this.gateway = gateway;
        this.ledger = ledger;
        this.clock = clock;
    }

    @Transactional
    public PaymentResult charge(PaymentRequest request) {
        validate(request);
        GatewayResponse response = gateway.charge(request.cardToken(), request.amount());
        if (response.isDeclined()) {
            return PaymentResult.declined(response.reason());
        }
        ledger.record(request.orderId(), request.amount(), clock.instant());
        return PaymentResult.accepted(response.transactionId());
    }

    @Transactional
    public PaymentResult refund(RefundRequest request) {
        Optional<LedgerEntry> entry = ledger.find(request.transactionId());
        if (entry.isEmpty()) {
            return PaymentResult.rejected("unknown transaction");
        }
        GatewayResponse response = gateway.refund(request.transactionId(), request.amount());
        if (response.isDeclined()) {
            return PaymentResult.declined(response.reason());
        }
        ledger.reverse(entry.get(), clock.instant());
        return PaymentResult.accepted(response.transactionId());
    }

    private void validate(PaymentRequest request) {
        if (request.amount().signum() <= 0) {
            throw new IllegalArgumentException("amount must be positive");
        }
        if (request.cardToken() == null) {
            throw new IllegalArgumentException("card token is required");
        }
    }
}
'''
SERVICE_1 = SERVICE.replace('''        GatewayResponse response = gateway.charge(request.cardToken(), request.amount());
        if (response.isDeclined()) {
''', '''        GatewayResponse response = chargeWithRetry(request);
        if (response.isDeclined()) {
''').replace('''    private void validate(''', '''    private GatewayResponse chargeWithRetry(PaymentRequest request) {
        GatewayResponse response = gateway.charge(request.cardToken(), request.amount());
        int attempt = 1;
        while (response.isTemporary() && attempt < retry.maxAttempts()) {
            sleeper.sleep(retry.delayBefore(attempt));
            response = gateway.charge(request.cardToken(), request.amount());
            attempt++;
        }
        return response;
    }

    private void validate(''').replace('''    private final Clock clock;

    public PaymentService(CardGateway gateway, LedgerClient ledger, Clock clock) {
''', '''    private final Clock clock;
    private final RetryPolicy retry;
    private final Sleeper sleeper;

    public PaymentService(CardGateway gateway, LedgerClient ledger, Clock clock, RetryPolicy retry, Sleeper sleeper) {
''').replace('''        this.clock = clock;
''', '''        this.clock = clock;
        this.retry = retry;
        this.sleeper = sleeper;
''')
SERVICE_2 = SERVICE_1.replace("gateway.charge(request.cardToken(), request.amount());\n            attempt++", "gateway.charge(request.cardToken(), request.amount(), request.idempotencyKey());\n            attempt++")
POLICY = '''package com.acme.checkout.payment;

import java.time.Duration;

/** Waits longer after each temporary failure: base, 2x base, 4x base. */
public record RetryPolicy(int maxAttempts, Duration base) {

    public RetryPolicy {
        if (maxAttempts < 1) {
            throw new IllegalArgumentException("maxAttempts must be at least 1");
        }
    }

    public Duration delayBefore(int attempt) {
        return base.multipliedBy(1L << (attempt - 1));
    }
}
'''
RECONCILE = '''"""Nightly comparison of gateway settlements with the ledger."""
from collections import defaultdict
from decimal import Decimal


def load_settlements(rows):
    totals = defaultdict(Decimal)
    for row in rows:
        totals[row["order_id"]] += Decimal(row["amount"])
    return totals


def differences(settled, recorded):
    result = []
    for order_id in sorted(set(settled) | set(recorded)):
        left, right = settled.get(order_id, Decimal(0)), recorded.get(order_id, Decimal(0))
        if left != right:
            result.append((order_id, left, right))
    return result


def report(result):
    for order_id, left, right in result:
        print(f"{order_id}: settled {left}, recorded {right}")
'''
RECONCILE_1 = RECONCILE.replace('''    for row in rows:
        totals[row["order_id"]] += Decimal(row["amount"])
    return totals
''', '''    for row in rows:
        if row["status"] != "settled":
            continue
        sign = -1 if row["kind"] == "refund" else 1
        totals[row["order_id"]] += sign * Decimal(row["amount"])
    return totals
''').replace('''def report(result):
    for order_id, left, right in result:
        print(f"{order_id}: settled {left}, recorded {right}")
''', '''def report(result, out=print):
    if not result:
        out("No differences found.")
    for order_id, left, right in result:
        out(f"{order_id}: settled {left}, recorded {right}")
''')
CONFIG = "server:\n  port: 8080\npayment:\n  gateway:\n    timeout: 3s\n  currency: EUR\nlogging:\n  level: info\n"
HOSTILE = '''Can you check this? <img src="http://tracker.example/p.png" onerror="window.PWNED=1"><script>window.PWNED=1</script>

![chart](https://tracker.example/chart.png) and [a link](javascript:window.PWNED=1) and <a href="data:text/html,x" onclick="window.PWNED=1">another</a>.
<form action="https://tracker.example"><input name="q"><button>Send</button></form><style>body{display:none}</style><iframe src="https://tracker.example"></iframe>'''


def repetitive(seed, n=160):
    r = random.Random(seed)
    pool = ["    }", "", "    {", "    return value;", "    @Override", "    reset();"]
    old = [r.choice(pool) if r.random() < .7 else f"    step{i}();" for i in range(n)]
    new = []
    for line in old:
        k = r.random()
        if k < .08:
            continue
        new.append(line)
        if k > .92:
            new += [r.choice(pool), r.choice(pool)]
    return "\n".join(old) + "\n", "\n".join(new) + "\n"


def png(shade):
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))  # noqa: E731
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 16, 16, 8, 0, 0, 0, 0)) + chunk(b"IDAT", zlib.compress((b"\0" + bytes([shade]) * 16) * 16)) + chunk(b"IEND", b"")


BIG = [f"{i:05d},EUR,{(i * 7919) % 10007 / 100:.2f}\n" for i in range(6000)]
STEPS, STEPS_1 = repetitive(3)
NOTES = "# Payments runbook\n\n" + "".join(f"Step {i}: check dashboard panel {i}.\n" for i in range(1, 25))
J, T, R = "src/main/java/com/acme/checkout/payment/", "src/test/java/com/acme/checkout/payment/", "src/main/resources/"
BASE = {
    "README.md": "# Checkout service\n\nCharges cards and keeps the ledger in step.\n", ".gitattributes": "*.png binary\n",
    J + "PaymentService.java": SERVICE, J + "CardGateway.java": "package com.acme.checkout.payment;\n\npublic interface CardGateway {\n\n    GatewayResponse charge(String cardToken, Money amount);\n\n    GatewayResponse refund(String transactionId, Money amount);\n}\n",
    J + "LegacyRetry.java": "package com.acme.checkout.payment;\n\n@Deprecated\nfinal class LegacyRetry {\n    static final int TIMES = 3;\n}\n", J + "SettlementSteps.java": STEPS,
    T + "PaymentServiceTest.java": "package com.acme.checkout.payment;\n\nclass PaymentServiceTest {\n\n    @Test\n    void recordsAcceptedPayment() {\n        assertThat(service.charge(request)).isAccepted();\n    }\n}\n",
    "tools/reconcile.py": RECONCILE, "tools/__init__.py": "", R + "application.yml": CONFIG, R + "rates.csv": "".join(BIG), R + "logo.png": png(40),
    "docs/runbook.md": NOTES, "docs/退款說明.md": "# 退款\n\n退款會在三個工作天內完成。\n如有問題請聯絡客服。\n", "scripts/windows/start.cmd": "@echo off\r\nset PORT=8080\r\njava -jar checkout.jar\r\n", "docs/contacts.md": "Payments team: #payments\n",
}
MR42 = [
    (JONAS, "Add a retry policy for temporary gateway failures", "Doubles the wait after each attempt.", {J + "RetryPolicy.java": POLICY, J + "LegacyRetry.java": None, J + "SettlementSteps.java": STEPS_1}),
    (JONAS, "Retry temporary card failures when charging", "", {J + "PaymentService.java": SERVICE_1, R + "application.yml": CONFIG.replace("    timeout: 3s\n", "    timeout: 3s\n    retry:\n      max-attempts: 3\n      base-delay: 200ms\n").replace("  currency: EUR\n", "    currency:   EUR\n"),
        T + "PaymentServiceTest.java": BASE[T + "PaymentServiceTest.java"].replace("    }\n}\n", "    }\n\n    @Test\n    void retriesTemporaryFailure() {\n        gateway.failTemporarily(2);\n        assertThat(service.charge(request)).isAccepted();\n        assertThat(gateway.attempts()).isEqualTo(3);\n    }\n}\n")}),
    (PRIYA, "Ignore unsettled rows and subtract refunds in reconciliation", "", {"tools/reconcile.py": RECONCILE_1, R + "rates.csv": "".join(l.replace("EUR", "USD") if i % 3 == 0 else l for i, l in enumerate(BIG))}),
    (JONAS, "Move the runbook and update docs", "", {"docs/runbook.md": None, "docs/operations/payments-runbook.md": NOTES.replace("Step 7: check dashboard panel 7.", "Step 7: check the retry panel first.").replace("Step 18: check dashboard panel 18.\n", ""),
        "docs/contacts.md": None, "docs/operations/contacts.md": BASE["docs/contacts.md"], "docs/退款說明.md": BASE["docs/退款說明.md"].replace("三個", "五個"), R + "logo.png": png(90), "scripts/windows/start.cmd": BASE["scripts/windows/start.cmd"].replace("8080", "8081")}),
]
MR42_V2 = [(JONAS, "Send an idempotency key when retrying", "Addresses review feedback about double charging.", {J + "PaymentService.java": SERVICE_2, J + "CardGateway.java": BASE[J + "CardGateway.java"].replace("Money amount);\n\n    GatewayResponse refund", "Money amount);\n\n    GatewayResponse charge(String cardToken, Money amount, String idempotencyKey);\n\n    GatewayResponse refund")})]
MR43 = [(PRIYA, "Document the ledger client", "", {"docs/ledger.md": "# Ledger client\n\nRecords accepted payments.\n", "README.md": BASE["README.md"] + "\nSee `docs/ledger.md`.\n"})]


class Demo:
    """Builds the repository and serves the API from a background thread."""
    public_url = "https://gitlab.demo.example"

    def __init__(self, root: Path, new_revision=False):
        self.repo, self.requests, self.overrides = root / "demo-upstream", [], {}
        self.replies, self.made, self.resolved, self.edits, self.deleted = {}, [], {}, {}, set()  # what was written through the API
        self.remote = f"file://{self.repo}"
        self.v2 = new_revision
        if not (self.repo / "ready").exists():
            self._build()
        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self._server.server_port}"

    def close(self):
        self._server.shutdown()
        self._server.server_close()

    # --- repository ---
    def git(self, *args, who=MINA, when=0, data=None):
        env = {"PATH": "/usr/bin:/bin", "HOME": str(self.repo), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
        for role in ("AUTHOR", "COMMITTER"):
            env |= {f"GIT_{role}_NAME": who["name"], f"GIT_{role}_EMAIL": who["username"] + "@acme.example", f"GIT_{role}_DATE": f"{1764576000 + when * 5400} +0000"}
        return subprocess.run(["git", "-c", "core.quotepath=false", "-C", str(self.repo), *args], env=env, input=data, capture_output=True, check=True).stdout.decode().rstrip("\n")

    def commit(self, files, who, title, body, when):
        for name, content in files.items():
            p = self.repo / name
            if content is None:
                p.unlink()
            else:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(content if isinstance(content, bytes) else content.encode())
        self.git("add", "-A", ".")
        self.git("commit", "-q", "-m", title, *(["-m", body] if body else []), who=who, when=when)

    def _build(self):
        self.repo.mkdir(parents=True, exist_ok=True)
        self.git("init", "-q", "-b", "main")
        (self.repo / ".git/info/exclude").write_text("ready\n")
        self.commit(BASE, MINA, "Checkout service", "", 0)
        for branch, changes, start in (("feature/card-retry", MR42, 10), ("docs/ledger", MR43, 30)):
            self.git("checkout", "-q", "-b", branch, "main")
            for i, (who, title, body, files) in enumerate(changes):
                self.commit(files, who, title, body, start + i)
        self.git("update-ref", "refs/demo/42v1", "feature/card-retry")
        self.git("checkout", "-q", "feature/card-retry")
        for i, (who, title, body, files) in enumerate(MR42_V2):
            self.commit(files, who, title, body, 20 + i)
        self.git("update-ref", "refs/demo/42v2", "feature/card-retry")
        self.git("update-ref", "refs/demo/43v1", "docs/ledger")
        (self.repo / "ready").touch()

    # --- API data ---
    def refs(self, iid, version=None):
        version = version or (2 if iid == 42 and self.v2 else 1)
        head = self.git("rev-parse", f"refs/demo/{iid}v{version}")
        self.git("update-ref", f"refs/merge-requests/{iid}/head", self.git("rev-parse", f"refs/demo/{iid}v{2 if iid == 42 and self.v2 else 1}"))
        base = self.git("rev-parse", "main")
        return {"base_sha": base, "start_sha": base, "head_sha": head}

    def mr(self, iid):
        both = dict(iid=iid, target_branch="main", state="opened", web_url=f"{self.public_url}/{PROJECT}/-/merge_requests/{iid}", target_project_id=7, diff_refs=self.refs(iid), created_at="2025-12-02T08:10:00Z", labels=[])
        if iid == 42:
            return both | dict(title="Retry temporary card failures", draft=False, source_branch="feature/card-retry", source_project_id=7, author=JONAS, updated_at="2025-12-03T09:40:00Z", labels=["payments", "reliability"], changes_count=str(len(self.diffs(42))),
                description="Card charges sometimes fail for a moment and succeed seconds later. This retries them up to **three times**, waiting longer each time.\n\n- Only *temporary* failures are retried; declines are not\n- Reconciliation now ignores unsettled rows\n\n```yaml\nretry:\n  max-attempts: 3\n```\n\n| Attempt | Wait |\n|---|---|\n| 2 | 200 ms |\n| 3 | 400 ms |\n")
        return both | dict(title="Document the ledger client", draft=True, source_branch="docs/ledger", source_project_id=12, author=PRIYA, updated_at="2025-12-02T15:00:00Z", changes_count="2", description="From a fork.")

    def diffs(self, iid):
        r, out = self.refs(iid), []
        names = self.git("diff", "--name-status", "-z", "-M", r["base_sha"], r["head_sha"]).split("\0")
        i = 0
        while i < len(names) and names[i]:
            renamed = names[i][0] == "R"
            old, new = names[i + 1], names[i + 2 if renamed else i + 1]
            raw = self.git("diff", "-M", r["base_sha"], r["head_sha"], "--", old, new)
            at = raw.find("\n@@ ")
            large = new.endswith(".csv")
            out.append(dict(old_path=old, new_path=new, new_file=names[i] == "A", deleted_file=names[i] == "D", renamed_file=renamed, collapsed=False, too_large=large, diff="" if large or at < 0 else raw[at + 1:] + "\n"))
            i += 3 if renamed else 2
        return out

    def discussions(self, iid):
        if iid != 42:
            return []
        refs, ids = self.refs(42, 1), iter(range(501, 600))
        service, reconcile = J + "PaymentService.java", "tools/reconcile.py"
        at = lambda src, s: src[:src.index(s)].count("\n") + 1  # noqa: E731
        pos = lambda path, old=None, new=None, **k: dict(position_type="text", old_path=path, new_path=path, old_line=old, new_line=new, **refs, **k)  # noqa: E731
        note = lambda who, body, when, p=None, done=None, system=False: dict(id=next(ids), author=who, body=body, created_at=f"2025-12-03T{when}:00Z", updated_at=f"2025-12-03T{when}:00Z", system=system, resolvable=done is not None, resolved=bool(done), position=p)  # noqa: E731
        loop, end = at(SERVICE_1, "while (response.isTemporary()"), at(SERVICE_1, "            attempt++;")
        code = hashlib.sha1(service.encode()).hexdigest()
        span = dict(line_range=dict(start=dict(line_code=f"{code}_0_{loop}", type="new", new_line=loop), end=dict(line_code=f"{code}_0_{end}", type="new", new_line=end)))
        threads = [
            [note(JONAS, "added 4 commits", "08:20", system=True)],
            [note(MINA, "Overall this looks good. Two questions below about what happens when the gateway *did* charge the card but we never saw the reply.", "09:02")],
            [note(MINA, "If the first call times out after the card was charged, this charges it **again**. Can we send an idempotency key?", "09:05", pos(service, new=end, **span), False),
             note(JONAS, "Good catch. I'll add `request.idempotencyKey()` to the retry call.", "09:21", pos(service, new=end, **span), False)],
            [note(PRIYA, "Skipping everything that isn't `settled` also skips `pending_refund`. Is that intended?\n\n```suggestion:-0+0\n        if row[\"status\"] not in (\"settled\", \"pending_refund\"):\n```", "09:30", pos(reconcile, new=at(RECONCILE_1, 'if row["status"]')), False)],
            [note(MINA, "Was anything still using this constant?", "09:12", pos(J + "LegacyRetry.java", old=5), True), note(JONAS, "No, I searched every module.", "09:18", pos(J + "LegacyRetry.java", old=5), True)],
            [note(MINA, "This comment was made on an earlier version of the branch.", "08:40", pos(service, new=12) | {"head_sha": "1" * 40}, False)],
            [note(PRIYA, HOSTILE, "09:45")],
        ]
        out = [dict(id=hashlib.sha1(f"t{i}".encode()).hexdigest(), individual_note=len(t) == 1, notes=t) for i, t in enumerate(threads)] + [dict(t) for t in self.made]
        for t in out:
            first = t["notes"][0]
            notes = t["notes"] + [n | {"position": first["position"], "resolvable": first["resolvable"]} for n in self.replies.get(t["id"], [])]
            t["notes"] = [n | {"body": self.edits.get(n["id"], n["body"]), "resolved": self.resolved.get(t["id"], n["resolved"]) if n["resolvable"] else False} for n in notes if n["id"] not in self.deleted]
        return [t for t in out if t["notes"]]

    def write(self, method, path, data):
        """The writes the fake server accepts, all on !42: comment, reply, resolve, edit and delete."""
        m = re.fullmatch(rf"/projects/{re.escape(PROJECT)}/merge_requests/42/discussions(?:/([0-9a-f]{{40}}))?(/notes)?(?:/(\d+))?", path)
        if path in self.overrides:
            return self.overrides[path]
        thread = m and m[1] and next((t for t in self.discussions(42) if t["id"] == m[1]), None)
        if not m or (m[1] and not thread):
            return 404
        count = len(self.made) + sum(map(len, self.replies.values()))
        note = dict(id=700 + count, author=YOU, body=data.get("body"), created_at="2025-12-04T10:00:00Z", updated_at="2025-12-04T10:00:00Z", system=False, resolved=False, resolvable=True, position=None)
        shape = (method, bool(m[1]), bool(m[2]), bool(m[3]))
        if shape in (("POST", False, False, False), ("POST", True, True, False), ("PUT", True, True, True)) and not str(data.get("body") or "").strip():
            return 400
        if shape == ("POST", False, False, False):
            p = data.get("position")
            if p and not self.valid(p):
                return 400
            self.made.append(dict(id=hashlib.sha1(f"made{count}".encode()).hexdigest(), individual_note=False, notes=[note | {"position": p}]))
            return self.discussions(42)[-1]
        if shape == ("POST", True, True, False):
            self.replies.setdefault(m[1], []).append(note)
            return note
        if shape == ("PUT", True, False, False) and isinstance(data.get("resolved"), bool):
            if not thread["notes"][0]["resolvable"]:
                return 400
            self.resolved[m[1]] = data["resolved"]
            return next(t for t in self.discussions(42) if t["id"] == m[1])
        mine = m[3] and next((n for n in thread["notes"] if n["id"] == int(m[3])), None)
        if shape[0] in ("PUT", "DELETE") and shape[1:] == (True, True, True):
            if not mine:
                return 404
            if mine["author"]["id"] != 99:
                return 403
            if method == "DELETE":
                self.deleted.add(mine["id"])
                return 204
            self.edits[mine["id"]] = data["body"]
            return mine | {"body": data["body"]}
        return 405

    def valid(self, p):
        """Checks a position the way GitLab is understood to: current SHAs, a line inside the diff, matching line codes."""
        refs = self.refs(42)
        entry = next((e for e in self.diffs(42) if (e["old_path"], e["new_path"]) == (p.get("old_path"), p.get("new_path"))), None)
        rows = {(r.old, r.new): r for r in parse(entry["diff"])} if entry else {}
        code = lambda r: f"{hashlib.sha1(p['new_path'].encode()).hexdigest()}_{r.old_pos}_{r.new_pos}"  # noqa: E731
        ends = [(x.get("old_line"), x.get("new_line"), x.get("line_code")) for x in (p.get("line_range") or {}).values()]
        return (p.get("position_type") == "text" and all(p.get(k) == v for k, v in refs.items()) and (p.get("old_line"), p.get("new_line")) in rows
                and all((o, n) in rows and code(rows[o, n]) == c for o, n, c in ends))

    def answer(self, path):
        if path in self.overrides:
            return self.overrides[path]
        root = f"/projects/{PROJECT}"
        fixed = {"/personal_access_tokens/self": lambda: dict(scopes=["api"], user_id=99, expires_at="2027-01-01"), root: lambda: dict(id=7, path_with_namespace=PROJECT, ssh_url_to_repo=f"git@gitlab.demo.example:{PROJECT}.git"),
                 root + "/merge_requests": lambda: [self.mr(42), self.mr(43)]}
        for iid in (42, 43):
            mr, head = f"{root}/merge_requests/{iid}", lambda iid=iid: self.refs(iid)["head_sha"]
            versions = [2, 1] if iid == 42 and self.v2 else [1]
            fixed |= {mr: lambda iid=iid: self.mr(iid), mr + "/diffs": lambda iid=iid: self.diffs(iid), mr + "/discussions": lambda iid=iid: self.discussions(iid),
                      mr + "/versions": lambda iid=iid, versions=versions: [dict(id=100 + v, **{k.replace("_sha", "_commit_sha"): x for k, x in self.refs(iid, v).items()}) for v in versions],
                      mr + "/pipelines": lambda iid=iid, head=head: [dict(id=900 + iid, project_id=12 if iid == 43 else 7, ref=f"refs/merge-requests/{iid}/head", sha=head(), status="failed" if iid == 43 else "success", web_url=f"{self.public_url}/{PROJECT}/-/pipelines/{900 + iid}")]}
        jobs = lambda bad: lambda: [dict(id=i, name=n, stage=s, status="failed" if bad and n == "unit-tests" else "success", allow_failure=False, web_url=f"{self.public_url}/{PROJECT}/-/jobs/{i}") for i, (n, s) in enumerate((("compile", "build"), ("unit-tests", "test"), ("integration-tests", "test"), ("dependency-scan", "security")), 1)]  # noqa: E731
        fixed |= {"/projects/7/pipelines/942/jobs": jobs(False), "/projects/12/pipelines/943/jobs": jobs(True)}
        return fixed.get(path, lambda: 404)()

    def _handler(self):
        demo = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def any(self):
                u = urlsplit(self.path)
                path, q = unquote(u.path).removeprefix("/api/v4"), parse_qs(u.query)
                demo.requests.append((self.command, path))
                if self.headers.get("PRIVATE-TOKEN") != TOKEN:
                    data = 401
                elif self.command == "GET":
                    data = demo.answer(path)
                else:
                    data = demo.write(self.command, path, json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}"))
                following = ""
                if isinstance(data, list) and "page" in q:
                    n, p = int(q["per_page"][0]), int(q["page"][0])
                    following, data = str(p + 1) if len(data) > n * p else "", data[n * (p - 1):n * p]
                body = b"" if data == 204 else b"{}" if isinstance(data, int) else json.dumps(data).encode()
                self.send_response(data if isinstance(data, int) else 200)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("X-Next-Page", following)
                self.end_headers()
                self.wfile.write(body)
            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = any

            def log_message(self, *args):
                pass
        return Handler
