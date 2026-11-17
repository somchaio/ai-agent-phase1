import pytest
from fastapi.testclient import TestClient
import knowledge
import api
from agents.graph import ChatResult


class FakeAgent:
    def __init__(self):
        self.calls, self.resets = [], []

    def chat(self, message, session_id="default"):
        self.calls.append((message, session_id))
        if message == "boom":
            raise RuntimeError("รายละเอียดภายใน")
        return ChatResult(answer=f"echo:{message}", agent="general", tools_used=["calculate"])

    def reset(self, session_id):
        self.resets.append(session_id)

    def purge_expired(self, days):
        return 0

    def close(self):
        pass

class FakeEmb:
    """เวกเตอร์ปลอมจากการนับตัวอักษร ไม่ต้องโหลดโมเดลจริง แต่ข้อความคล้ายกันได้ใกล้กัน"""
    def _vec(self, text):
        v = [0.0] * 64
        for ch in text:
            v[ord(ch) % 64] += 1.0
        n = sum(x * x for x in v) ** 0.5 or 1.0
        return [x / n for x in v]

    def embed_documents(self, texts):
        return [self._vec(t) for t in texts]

    def embed_query(self, text):
        return self._vec(text)
    
@pytest.fixture
def client(monkeypatch, tmp_path):
    fake = FakeAgent()
    monkeypatch.setattr(api, "build_agent", lambda *a, **k: fake)
    monkeypatch.setattr(knowledge, "get_embeddings", lambda *a, **k: FakeEmb())
    monkeypatch.setattr(knowledge, "embedding_id", lambda *a, **k: "fake:1")
    monkeypatch.setenv("APP_DB", str(tmp_path / "app.sqlite"))
    monkeypatch.setenv("KNOWLEDGE_FILE", str(tmp_path / "none.txt"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("KB_CHROMA_DIR", str(tmp_path / "chroma_kb"))
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.setenv("API_KEYS", "n8n:test-key-n8n-0123456789")
    monkeypatch.setenv("RATE_LIMIT_PER_MIN", "100")
    monkeypatch.setenv("TABLES_DB", str(tmp_path / "tables.sqlite"))
    monkeypatch.setenv("KB_MAX_DISTANCE", "2")
    monkeypatch.setenv("REQUIRE_ADMIN_APPROVAL", "false")


    with TestClient(api.app) as c:
        c.fake = fake
        yield c

@pytest.fixture
def other(client):
    """ผู้ใช้อีกคน (cookie แยก) ใช้แอปเดียวกัน"""
    return TestClient(api.app)

def register(c, name="alice", pw="password123"):
    return c.post("/web/register", json={"username": name, "password": pw})

def send(c, message="hi", chat_id=None):
    return c.post("/web/chat", json={"chat_id": chat_id, "message": message})

def test_first_user_is_admin_second_is_not(client, other):
    assert register(client, "alice").json()["is_admin"] is True
    assert register(other, "bob").json()["is_admin"] is False
    assert client.get("/web/me").json()["username"] == "alice"

def test_register_validation(client, other):
    assert register(client, "alice", "short").status_code == 422
    assert register(client, "a b", "password123").status_code == 422
    assert register(client, "alice").status_code == 200
    assert register(other, "ALICE").status_code == 409  # ชื่อซ้ำ ไม่สนตัวพิมพ์เล็ก/ใหญ่

def test_login_and_logout(client, other):
    register(client, "alice")
    assert other.post("/web/login", json={"username": "alice", "password": "wrong-pass"}).status_code == 401
    assert other.post("/web/login", json={"username": "nobody", "password": "password123"}).status_code == 401
    assert other.post("/web/login", json={"username": "alice", "password": "password123"}).status_code == 200
    assert other.get("/web/me").status_code == 200
    other.post("/web/logout")
    assert other.get("/web/me").status_code == 401

def test_requires_login(client):
    assert client.get("/web/chats").status_code == 401
    assert send(client).status_code == 401

def test_send_creates_chat_and_keeps_history(client):
    register(client)
    r = send(client, "สวัสดี")
    assert r.status_code == 200
    chat_id = r.json()["chat_id"]
    assert r.json()["answer"] == "echo:สวัสดี"
    assert client.fake.calls[-1][1] == f"webchat/{chat_id}"

    send(client, "ต่อ", chat_id)
    chats = client.get("/web/chats").json()
    assert len(chats) == 1 and chats[0]["title"] == "สวัสดี"
    msgs = client.get(f"/web/chats/{chat_id}/messages").json()
    assert [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant"]
    assert msgs[1]["tools"] == ["calculate"]

def test_users_cannot_see_each_others_chats(client, other):
    register(client, "alice")
    register(other, "bob")
    chat_id = send(client, "ความลับของ alice").json()["chat_id"]
    assert other.get("/web/chats").json() == []
    assert other.get(f"/web/chats/{chat_id}/messages").status_code == 404
    assert send(other, "แอบดู", chat_id).status_code == 404
    assert other.delete(f"/web/chats/{chat_id}").status_code == 404
    assert other.patch(f"/web/chats/{chat_id}", json={"title": "x"}).status_code == 404

def test_rename_and_delete(client):
    register(client)
    chat_id = send(client, "hello").json()["chat_id"]
    assert client.patch(f"/web/chats/{chat_id}", json={"title": "ชื่อใหม่"}).status_code == 200
    assert client.get("/web/chats").json()[0]["title"] == "ชื่อใหม่"
    assert client.delete(f"/web/chats/{chat_id}").status_code == 200
    assert client.get("/web/chats").json() == []
    assert f"webchat/{chat_id}" in client.fake.resets

def test_agent_failure_creates_no_chat_and_hides_details(client):
    register(client)
    r = send(client, "boom")
    assert r.status_code == 502
    assert "รายละเอียดภายใน" not in r.text
    assert client.get("/web/chats").json() == []

def test_index_page_has_security_headers(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "default-src 'self'" in r.headers["content-security-policy"]

DOC = "ลาพักร้อนได้ปีละ 10 วัน".encode()

def upload(c, name="a.txt", data=DOC):
    return c.post("/web/knowledge", files={"file": (name, data, "application/octet-stream")})

def kb():
    return api.app.state.kb

def test_upload_search_delete(client):
    register(client)
    assert upload(client).status_code == 200
    kb().drain()
    docs = client.get("/web/knowledge").json()["documents"]
    assert docs[0]["status"] == "ready" and docs[0]["chunks"] >= 1 and docs[0]["can_delete"] is True
    assert kb().invoke("ลาพักร้อน")[0].metadata["source"] == "a.txt"
    assert client.delete(f"/web/knowledge/{docs[0]['id']}").status_code == 200
    assert client.get("/web/knowledge").json()["documents"] == []
    assert kb().invoke("ลาพักร้อน") == []

def test_upload_rules(client, monkeypatch):
    assert upload(client).status_code == 401
    register(client)
    assert upload(client, "old.doc").status_code == 415
    assert upload(client, "run.exe").status_code == 415
    assert upload(client, "fake.pdf", b"this is not a pdf").status_code == 415
    assert upload(client, "empty.txt", b"").status_code == 415
    monkeypatch.setenv("MAX_UPLOAD_MB", "0.001")
    assert upload(client, "big.txt", b"x" * 5000).status_code == 413
    monkeypatch.setenv("MAX_UPLOAD_MB", "20")
    assert upload(client).status_code == 200
    assert upload(client, "copy.txt").status_code == 409  # เนื้อหาซ้ำ
    kb().drain()

def test_only_owner_or_admin_can_delete(client, other):
    register(client, "alice")   # คนแรก = admin
    register(other, "bob")
    upload(other, "bob.txt", "ห้องประชุมชั้น 5".encode())
    upload(client, "alice.txt", DOC)
    kb().drain()
    docs = {d["filename"]: d for d in client.get("/web/knowledge").json()["documents"]}
    assert other.delete(f"/web/knowledge/{docs['alice.txt']['id']}").status_code == 403
    assert client.delete(f"/web/knowledge/{docs['bob.txt']['id']}").status_code == 200  # admin ลบของคนอื่นได้
    assert other.delete(f"/web/knowledge/{docs['bob.txt']['id']}").status_code == 404

def test_admin_only_upload_switch(client, other, monkeypatch):
    register(client, "alice")
    register(other, "bob")
    monkeypatch.setenv("KB_UPLOAD_ADMIN_ONLY", "true")
    assert upload(other).status_code == 403
    assert upload(client).status_code == 200
    kb().drain()

def test_admin_approval_and_duplicate_email(client, other, monkeypatch):
    monkeypatch.setenv("REQUIRE_ADMIN_APPROVAL", "true")
    # คนแรกเป็น Admin อนุมัติทันที
    r1 = client.post("/web/register", json={"username": "alice", "email": "alice@test.com", "password": "password123"})
    assert r1.status_code == 200 and r1.json()["is_admin"] is True

    # คนที่สองติดสถานะรออนุมัติ และห้ามใช้อีเมลซ้ำกับ alice
    dup = other.post("/web/register", json={"username": "bob", "email": "ALICE@test.com", "password": "password123"})
    assert dup.status_code == 409

    r2 = other.post("/web/register", json={"username": "bob", "email": "bob@test.com", "password": "password123"})
    assert r2.status_code == 200 and r2.json()["pending_approval"] is True
    assert other.post("/web/login", json={"username": "bob", "password": "password123"}).status_code == 403

    # Admin กดอนุมัติแล้ว bob จึงล็อกอินได้
    bob_id = [u["id"] for u in client.get("/web/users").json()["users"] if u["username"] == "bob"][0]
    assert client.patch(f"/web/users/{bob_id}", json={"is_approved": True}).status_code == 200
    assert other.post("/web/login", json={"username": "bob", "password": "password123"}).status_code == 200
