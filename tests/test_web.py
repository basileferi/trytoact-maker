import time

from conftest import ORIGIN, PASSWORDS, login
from trytoact_maker.web.auth import UserStore

H = {"Origin": ORIGIN}


def wait_done(client, job_id):
    for _ in range(100):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("done", "error"):
            return job
        time.sleep(0.05)
    raise AssertionError("travail jamais terminé")


def test_security_headers(client):
    r = client.get("/login")
    h = r.headers
    assert "default-src 'none'" in h["content-security-policy"]
    assert "frame-ancestors 'none'" in h["content-security-policy"]
    assert h["x-content-type-options"] == "nosniff"
    assert h["x-frame-options"] == "DENY"
    assert h["referrer-policy"] == "no-referrer"
    assert "max-age" in h["strict-transport-security"]
    assert "server" not in h


def test_no_api_documentation(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


def test_unknown_host_rejected(client):
    assert client.get("/healthz", headers={"Host": "evil.example"}).status_code == 400


def test_pages_require_login(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert client.get("/api/me").status_code == 401
    assert (
        client.post("/api/jobs", data={"url": "https://youtu.be/jNQXAC9IVRw"}, headers=H).status_code == 401
    )


def test_login_cookie_flags(client):
    r = client.post("/api/login", json={"username": "alice", "password": PASSWORDS["alice"]}, headers=H)
    cookie = r.headers["set-cookie"]
    assert cookie.startswith("__Host-ttm_session=")
    for flag in ("HttpOnly", "Secure", "SameSite=strict", "Path=/"):
        assert flag.lower() in cookie.lower()
    assert "domain" not in cookie.lower()


def test_login_requires_same_origin(client):
    body = {"username": "alice", "password": PASSWORDS["alice"]}
    assert client.post("/api/login", json=body).status_code == 403
    assert client.post("/api/login", json=body, headers={"Origin": "https://evil.example"}).status_code == 403


def test_wrong_credentials_are_generic(client):
    a = client.post("/api/login", json={"username": "alice", "password": "wrong-password-1"}, headers=H)
    b = client.post("/api/login", json={"username": "nobody", "password": "wrong-password-1"}, headers=H)
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


def test_bruteforce_lockout(client):
    for _ in range(5):
        client.post("/api/login", json={"username": "alice", "password": "wrong-password-1"}, headers=H)
    r = client.post("/api/login", json={"username": "alice", "password": PASSWORDS["alice"]}, headers=H)
    assert r.status_code == 429


def test_malformed_login_body(client):
    assert client.post("/api/login", content=b"{nope", headers=H).status_code == 400
    assert client.post("/api/login", json=["alice"], headers=H).status_code == 400
    assert client.post("/api/login", content=b"x" * 20000, headers=H).status_code == 413


def test_logout_invalidates_session(client):
    login(client)
    assert client.get("/api/me").status_code == 200
    assert client.post("/api/logout", headers=H).status_code == 204
    assert client.get("/api/me").status_code == 401


def test_removed_user_loses_access(client, settings):
    login(client)
    UserStore(settings.users_file).remove("alice")
    assert client.get("/api/me").status_code == 401


def test_password_change_revokes_sessions(client, settings):
    login(client)
    time.sleep(0.01)
    UserStore(settings.users_file).set_password("alice", "a-brand-new-password", create=False)
    assert client.get("/api/me").status_code == 401


def test_upload_flow_and_isolation(client):
    login(client)
    r = client.post("/api/jobs", files={"file": ("ma vidéo.mp4", b"\x00" * 1000, "video/mp4")}, headers=H)
    assert r.status_code == 202, r.text
    job_id = r.json()["id"]
    assert wait_done(client, job_id)["status"] == "done"
    d = client.get(f"/api/jobs/{job_id}/download")
    assert d.status_code == 200
    assert d.headers["content-type"] == "application/vnd.trytoact+zip"
    assert d.headers["content-disposition"].startswith("attachment;")

    client.post("/api/logout", headers=H)
    login(client, "bob")
    assert client.get(f"/api/jobs/{job_id}").status_code == 404
    assert client.get(f"/api/jobs/{job_id}/download").status_code == 404


def test_upload_requires_same_origin(client):
    login(client)
    r = client.post("/api/jobs", files={"file": ("a.mp4", b"x", "video/mp4")})
    assert r.status_code == 403


def test_upload_too_large(client):
    login(client)
    big = b"\x00" * (3 * 1024 * 1024)
    r = client.post("/api/jobs", files={"file": ("a.mp4", big, "video/mp4")}, headers=H)
    assert r.status_code == 413


def test_invalid_job_inputs(client):
    login(client)
    cases = [
        {"url": "https://evil.example/video"},
        {"url": "file:///etc/passwd"},
        {"url": "https://youtu.be/jNQXAC9IVRw", "characters": "9"},
        {"url": "https://youtu.be/jNQXAC9IVRw", "language": "--help"},
        {},
    ]
    for data in cases:
        assert client.post("/api/jobs", data=data, headers=H).status_code == 400, data


def test_one_job_per_user(client):
    login(client)
    client.app.state.jobs._execute = lambda job: time.sleep(0.5) or setattr(job, "status", "error")
    first = client.post("/api/jobs", data={"url": "https://youtu.be/jNQXAC9IVRw"}, headers=H)
    second = client.post("/api/jobs", data={"url": "https://youtu.be/jNQXAC9IVRw"}, headers=H)
    assert first.status_code == 202
    assert second.status_code == 409


def test_job_ids_are_validated(client):
    login(client)
    for bad in ("../../etc/passwd", "1", "Z" * 32):
        assert client.get(f"/api/jobs/{bad}").status_code == 404


def test_cli_arguments_cannot_be_injected(client):
    login(client)
    jobs = client.app.state.jobs
    seen = {}

    def capture(job):
        seen["args"] = job.args
        job.status = "error"

    jobs._execute = capture
    r = client.post(
        "/api/jobs",
        files={"file": ("--sortie=-etc.mp4", b"\x00" * 10, "video/mp4")},
        data={"characters": "2"},
        headers=H,
    )
    assert r.status_code == 202
    wait_done(client, r.json()["id"])
    args = seen["args"]
    sep = args.index("--")
    assert args[sep + 1].endswith("/input")
    assert all(a.startswith("--") for a in args[:sep])
    assert sum(a.startswith("--sortie=") for a in args) == 1
