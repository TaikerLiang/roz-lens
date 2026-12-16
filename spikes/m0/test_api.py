import asyncio, socket, threading, time
import httpx, pytest, uvicorn, websockets
from api import make_app


@pytest.fixture(scope="module")
def srv():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    app = make_app(port); code = app.state.code
    u = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False, timeout_graceful_shutdown=1))
    t = threading.Thread(target=lambda: asyncio.run(u.serve(sockets=[s])), daemon=True); t.start()
    while not u.started: time.sleep(0.02)
    base = f"http://127.0.0.1:{port}"; O = {"Origin": base}
    c = httpx.Client(base_url=base)
    assert c.post("/bootstrap", json={"code": "wrong"}, headers=O).status_code == 403
    csrf = c.post("/bootstrap", json={"code": code}, headers=O).json()["csrf"]
    yield dict(port=port, base=base, c=c, csrf=csrf, O=O, code=code)
    u.should_exit = True; t.join(5)


def test_happy(srv):
    assert srv["c"].get("/api/ping").status_code == 200
    assert srv["c"].post("/api/drafts", headers={**srv["O"], "X-CSRF-Token": srv["csrf"]}).status_code == 200
    assert "data: 2" in srv["c"].get("/api/events").text


@pytest.mark.parametrize("h,why", [
    ({"Host": "evil.example"}, "host"), ({"Host": "localhost:1"}, "host"),
    ({"Origin": "http://evil.example"}, "origin"), ({"Origin": "http://127.0.0.1:3000"}, "origin"), ({"Origin": "null"}, "origin"),
    ({"Sec-Fetch-Site": "cross-site"}, "fetch-site"), ({"Sec-Fetch-Site": "same-site"}, "fetch-site")])
def test_rejected_even_with_valid_cookie(srv, h, why):
    for path in ("/api/ping", "/api/events"):
        r = srv["c"].get(path, headers=h); assert (r.status_code, r.json()["error"]) == (403, why)
        assert "access-control-allow-origin" not in r.headers


def test_mutation_needs_origin_and_csrf(srv):
    p = lambda **h: srv["c"].post("/api/drafts", headers=h).json()["error"]
    assert p() == "origin" and p(Origin=srv["base"]) == "csrf" and p(Origin=srv["base"], **{"X-CSRF-Token": "x"}) == "csrf"


def test_no_session_and_single_use_code(srv):
    assert httpx.get(srv["base"] + "/api/ping").json()["error"] == "session"
    assert httpx.post(srv["base"] + "/bootstrap", json={"code": srv["code"]}, headers=srv["O"]).status_code == 403


def test_cookie_and_csp(srv):
    r = srv["c"].get("/"); assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    ck = next(iter(srv["c"].cookies.jar)); assert ck.has_nonstandard_attr("HttpOnly") and ck.get_nonstandard_attr("SameSite").lower() == "strict"


def test_websocket(srv):
    ck = "rw_session=" + srv["c"].cookies["rw_session"]; url = f"ws://127.0.0.1:{srv['port']}/api/lsp"
    async def go(origin, cookie):
        try:
            async with websockets.connect(url, origin=origin, additional_headers={"Cookie": cookie} if cookie else {}) as w: return await w.recv()
        except Exception as e: return type(e).__name__
    assert asyncio.run(go(srv["base"], ck)) == "ok"
    for o, c in (("http://evil.example", ck), (None, ck), (srv["base"], None), (srv["base"], "rw_session=x")):
        assert asyncio.run(go(o, c)) != "ok"


def test_not_reachable_off_loopback(srv):
    ips = {i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)} - {"127.0.0.1"}
    u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try: u.connect(("192.0.2.1", 9)); ips.add(u.getsockname()[0])   # UDP connect sends no packet
    except OSError: pass
    if not ips: pytest.skip("no non-loopback interface")
    for ip in ips:
        with socket.socket() as s: s.settimeout(1); assert s.connect_ex((ip, srv["port"])) != 0
