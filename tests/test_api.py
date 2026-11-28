import pytest
from fastapi.testclient import TestClient

import api
from agents.graph import ChatResult

KEY_N8N = "test-key-n8n-0123456789"
KEY_WEB = "test-key-web-0123456789"


class FakeAgent:
    """แทน Agent จริง เพื่อทดสอบ API โดยไม่เรียก LLM"""
    def __init__(self):
        self.calls, self.resets, self.closed = [], [], False

    def chat(self, message, session_id="default"):
        self.calls.append((message, session_id))
        if message == "boom":
            raise RuntimeError("รายละเอียดภายในที่ห้ามหลุดออกไป")
        return ChatResult(answer=f"echo:{message}", agent="general", tools_used=[])

    def reset(self, session_id):
        self.resets.append(session_id)

    def purge_expired(self, days):
        return 0

    def close(self):
        self.closed = True

@pytest.fixture
def client(monkeypatch, tmp_path):
    fake = FakeAgent()
    monkeypatch.setattr(api, "build_agent", lambda *a, **k: fake)
    monkeypatch.setenv("APP_DB", str(tmp_path / "app.sqlite"))
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.setenv("API_KEYS", f"n8n:{KEY_N8N},web:{KEY_WEB}")
    monkeypatch.setenv("RATE_LIMIT_PER_MIN", "3")
    monkeypatch.setenv("KNOWLEDGE_FILE", str(tmp_path / "none.txt"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("KB_CHROMA_DIR", str(tmp_path / "chroma_kb"))
    monkeypatch.setenv("TABLES_DB", str(tmp_path / "tables.sqlite"))


    with TestClient(api.app) as c:
        c.fake = fake
        yield c

def post(client, key, session="u1", message="hi"):
    headers = {"X-API-Key": key} if key else {}
    return client.post("/chat", headers=headers, json={"session_id": session, "message": message})


def test_health_needs_no_key(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_chat_requires_valid_key(client):
    assert post(client, None).status_code == 401
    assert post(client, "wrong-key-0123456789").status_code == 401


def test_chat_ok_and_session_is_namespaced(client):
    r = post(client, KEY_N8N, session="u1")
    assert r.status_code == 200
    assert r.json()["answer"] == "echo:hi"
    assert r.json()["session_id"] == "u1"
    assert client.fake.calls[-1][1] == "n8n:u1"


def test_clients_do_not_share_sessions(client):
    post(client, KEY_N8N, session="u1")
    post(client, KEY_WEB, session="u1")
    assert [c[1] for c in client.fake.calls] == ["n8n:u1", "web:u1"]


def test_validation(client):
    assert post(client, KEY_N8N, session="มี ช่องว่าง").status_code == 422
    assert post(client, KEY_N8N, message="").status_code == 422


def test_delete_session_is_namespaced(client):
    r = client.delete("/sessions/u1", headers={"X-API-Key": KEY_WEB})
    assert r.status_code == 200
    assert client.fake.resets == ["web:u1"]


def test_rate_limit_per_client(client):
    assert [post(client, KEY_N8N).status_code for _ in range(3)] == [200, 200, 200]
    r = post(client, KEY_N8N)
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) >= 1
    assert post(client, KEY_WEB).status_code == 200  # client อื่นไม่โดนลิมิตของ n8n


def test_agent_error_does_not_leak_details(client):
    r = post(client, KEY_N8N, message="boom")
    assert r.status_code == 502
    assert "รายละเอียดภายใน" not in r.text

def test_starts_with_ephemeral_key_when_env_missing(monkeypatch, tmp_path):
    """กรณีรัน Docker แบบไม่ได้ตั้ง API_KEYS: ระบบต้องสุ่มคีย์ชั่วคราวให้เปิดเว็บได้ แต่บล็อก /chat ที่ไม่ส่งคีย์ (401)"""
    fake = FakeAgent()
    monkeypatch.setattr(api, "build_agent", lambda *a, **k: fake)
    monkeypatch.setenv("APP_DB", str(tmp_path / "app.sqlite"))
    monkeypatch.setenv("KNOWLEDGE_FILE", str(tmp_path / "none.txt"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("KB_CHROMA_DIR", str(tmp_path / "chroma_kb"))
    monkeypatch.setenv("TABLES_DB", str(tmp_path / "tables.sqlite"))
    monkeypatch.delenv("API_KEYS", raising=False)
    monkeypatch.delenv("API_KEY", raising=False)

    with TestClient(api.app) as c:
        assert c.get("/health").status_code == 200
        # ต้องยังคงไม่อนุญาตให้ยิง /chat แบบไม่มีคีย์หรือคีย์มั่ว
        assert c.post("/chat", json={"session_id": "u1", "message": "hi"}).status_code == 401
        assert c.post(
            "/chat",
            headers={"X-API-Key": "guessed-wrong-key"},
            json={"session_id": "u1", "message": "hi"},
        ).status_code == 401
