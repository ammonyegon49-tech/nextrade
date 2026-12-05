"""End-to-end tests for temporary emergency maintenance containment."""

import asyncio
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import emergency_entry as main


@pytest.fixture()
def isolated_service(tmp_path, monkeypatch):
    # Database and static sentinels are deliberately local test fixtures only.
    monkeypatch.chdir(tmp_path)
    db_file = tmp_path / "nextrade.db"
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE sentinel (secret TEXT NOT NULL)")
    conn.execute("INSERT INTO sentinel VALUES ('do-not-change')")
    conn.commit()
    conn.close()
    private_dir = tmp_path / "static" / "kyc_uploads"
    private_dir.mkdir(parents=True)
    private_doc = private_dir / "customer-id.jpg"
    private_doc.write_bytes(b"test-only-identity-document")
    public_file = tmp_path / "static" / "index.html"
    public_file.write_text("test-only frontend sentinel", encoding="utf-8")
    before_db = db_file.read_bytes()
    before_doc = private_doc.read_bytes()
    before_public = public_file.read_bytes()

    opened = []
    actual_connect = sqlite3.connect

    def track_connect(*args, **kwargs):
        opened.append(args[0] if args else "unknown")
        return actual_connect(*args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", track_connect)
    with TestClient(main.app) as client:
        yield client, opened, db_file, private_doc, public_file, before_db, before_doc, before_public


def assert_locked(response, body=True):
    assert response.status_code == 503
    if body:
        assert "NexTrade is in maintenance mode" in response.text
    assert response.headers["cache-control"] == "no-store, max-age=0"


def test_only_exact_get_health_passes_and_root_is_truthful_maintenance(isolated_service):
    client, opened, *_ = isolated_service

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.json()["service"] == "nextrade"

    root = client.get("/")
    assert_locked(root)
    assert "temporary containment measure" in root.text
    assert "test-only frontend sentinel" not in root.text

    for method, path in [
        ("HEAD", "/health"),
        ("OPTIONS", "/health"),
        ("POST", "/health"),
        ("GET", "/health/"),
        ("GET", "/health//"),
        ("GET", "/health?probe=1"),
        ("GET", "/%68ealth"),
        ("GET", "/health%2f"),
        ("GET", "/health%2F"),
    ]:
        assert_locked(client.request(method, path), body=(method != "HEAD"))

    assert opened == []


def test_api_access_is_default_deny_including_legacy_money_kyc_otp_admin_and_callbacks(isolated_service):
    client, opened, *_ = isolated_service
    headers = {"Authorization": "Bearer fabricated-token", "X-Admin-Key": "Admin@2026"}
    json_headers = {**headers, "Content-Type": "application/json"}
    routes = [
        ("POST", "/api/register", {"full_name": "Fake", "email": "fake@example.test", "phone": "+10000000000", "password": "password"}, json_headers),
        ("POST", "/api/login", {"identifier": "admin@nextrade.com", "password": "Admin@2026"}, json_headers),
        ("POST", "/api/kyc", {"user_id": "1", "doc_type": "Passport", "doc_number": "X", "full_legal_name": "Fake"}, headers),
        ("POST", "/api/kyc/submit", {"user_id": 1, "full_name": "Fake", "id_number": "X", "key": "Admin@2026"}, json_headers),
        ("GET", "/api/portfolio/1", None, headers),
        ("POST", "/api/trade", {"user_id": 1, "symbol": "BTC", "side": "BUY", "usd_amount": 10}, json_headers),
        ("POST", "/api/wallet/tx", {"user_id": 1, "tx_type": "DEPOSIT", "method": "fake", "account_details": "fake", "amount": 500}, json_headers),
        ("GET", "/api/wallet/history/1", None, headers),
        ("POST", "/api/auth/send-otp", {"user_id": 1, "phone": "+10000000000"}, json_headers),
        ("POST", "/api/auth/verify-otp", {"user_id": 1, "phone": "+10000000000", "code": "123456"}, json_headers),
        ("GET", "/api/admin/users?key=Admin%402026", None, headers),
        ("GET", "/api/admin/kyc?key=Admin%402026", None, headers),
        ("POST", "/api/admin/kyc/decision", {"key": "Admin@2026", "submission_id": 1, "decision": "verified"}, json_headers),
        ("POST", "/api/security/2fa/setup", {"user_id": 1}, json_headers),
        ("POST", "/api/security/pin/set", {"user_id": 1, "pin": "1234"}, json_headers),
        ("POST", "/api/payments/mpesa/stkpush", {"user_id": 1, "amount": 1}, json_headers),
        ("POST", "/api/payments/mpesa/callback", {"Body": {"stkCallback": {}}}, json_headers),
        ("POST", "/api/payments/withdraw", {"user_id": 1, "amount": 1}, json_headers),
        ("POST", "/api/trade/execute", {"user_id": 1, "amount": 1}, json_headers),
        ("GET", "/api/transparency/reserves?user_id=1", None, headers),
        ("GET", "/api/ledger/1", None, headers),
        ("GET", "/api/referrals/1", None, headers),
        ("POST", "/api/referrals/claim", {"user_id": 1}, json_headers),
        ("GET", "/api/deposit", None, headers),
        ("POST", "/api/demo/deposit", {"user_id": 1, "amount": 100}, json_headers),
        ("GET", "/api/prices", None, headers),
    ]
    for method, path, payload, request_headers in routes:
        response = client.request(method, path, json=payload, headers=request_headers)
        assert_locked(response)

    # Multipart identity uploads are blocked before parsing or writing the file.
    upload = client.post(
        "/api/kyc",
        data={"user_id": "1", "doc_type": "Passport", "doc_number": "TEST", "full_legal_name": "Fake"},
        files={"document_file": ("test-id.jpg", b"test-only-upload", "image/jpeg")},
        headers=headers,
    )
    assert_locked(upload)

    assert opened == []


def test_static_files_docs_and_all_methods_are_inaccessible(isolated_service):
    client, opened, *_ = isolated_service
    paths = [
        "/static/index.html",
        "/static/logo.svg",
        "/static/kyc_uploads/customer-id.jpg",
        "/static/kyc_uploads/../index.html",
        "/openapi.json",
        "/docs",
        "/redoc",
        "/docs/oauth2-redirect",
        "/robots.txt",
        "/",
    ]
    for path in paths:
        for method in ("GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE"):
            response = client.request(method, path)
            assert_locked(response, body=(method != "HEAD"))
            assert b"test-only-identity-document" not in response.content
            assert b"test-only frontend sentinel" not in response.content

    # Encoded separators, dot segments, case variations, and slash suffixes do
    # not receive the health exception, regardless of what the router decodes.
    for path in (
        "/static%2findex.html",
        "/static%2Fkyc_uploads%2Fcustomer-id.jpg",
        "/%2e%2e/health",
        "/health%2fanything",
        "/health;anything",
        "/Health",
        "/api%2fregister",
    ):
        assert_locked(client.get(path))
    assert opened == []


def test_requests_cannot_open_or_change_temporary_database_or_test_files(isolated_service):
    client, opened, db_file, private_doc, public_file, before_db, before_doc, before_public = isolated_service
    client.get("/health")
    client.get("/static/kyc_uploads/customer-id.jpg")
    client.post("/api/wallet/tx", json={"user_id": 1, "tx_type": "DEPOSIT", "amount": 999})
    client.post("/api/register", json={"full_name": "Fake", "email": "x@y.test", "phone": "123", "password": "pass"})

    assert opened == []
    assert db_file.read_bytes() == before_db
    assert private_doc.read_bytes() == before_doc
    assert public_file.read_bytes() == before_public


def test_import_does_not_create_or_initialize_a_database(tmp_path):
    # Import in a fresh temporary working directory to catch import-time SQLite
    # writes. StaticFiles requires a directory, so this is an empty test fixture.
    (tmp_path / "static").mkdir()
    repo = Path(main.__file__).resolve().parent
    env = dict(os.environ)
    env["PYTHONPATH"] = str(repo)
    result = subprocess.run(
        [sys.executable, "-c", "import emergency_entry; import sys; assert 'main' not in sys.modules"],
        cwd=tmp_path,
        env=env,
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "nextrade.db").exists()
    assert not (tmp_path / "static" / "kyc_uploads").exists()


def test_wrapper_requires_exact_raw_path_even_if_decoded_path_looks_like_health():
    async def invoke():
        sent = []

        async def downstream(scope, receive, send):
            raise AssertionError("encoded path reached FastAPI")

        async def send(message):
            sent.append(message)

        scope = {
            "type": "http",
            "method": "GET",
            "path": "/health",
            "raw_path": b"/%68ealth",
            "query_string": b"",
        }
        await main.app(scope, lambda: None, send)
        return sent

    sent = asyncio.run(invoke())
    assert sent[0]["status"] == 503
    assert b"NexTrade is in maintenance mode" in sent[1]["body"]
