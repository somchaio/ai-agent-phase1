"""tests/test_round4_smart_api_and_chats.py - ชุดทดสอบสำหรับรอบที่ 4:
1) One-Click cURL Parser & Interactive JSON Root Path / Field Mapper + PDPA Masking
2) Smart API Tool Hints & Short TTL Cache ใน query_data_api
3) ระบบปักหมุดห้องแชท (is_pinned) และจัดโฟลเดอร์หมวดหมู่แชท (folder_name)"""
from __future__ import annotations

from fastapi.testclient import TestClient

import api
from agents.tools import make_data_api_tools, reset_privileged_table_access, set_privileged_table_access
from db import init_db, upsert_api_connection
from smart_api_chat import (
    apply_smart_json_mapping,
    clear_smart_api_cache,
    discover_json_array_paths,
    ensure_round4_schema,
    parse_curl_command,
    save_smart_api_config,
)


def test_parse_curl_multiline_command():
    sample_curl = """
    curl -X POST 'https://api.agency.go.th/v2/tourism/stats?province=Phuket&year=2569' \\
      -H 'Authorization: Bearer my-secret-token-999' \\
      -H 'X-Dept-Code: TH-83' \\
      -d '{"limit": 10}'
    """
    parsed = parse_curl_command(sample_curl)
    assert parsed["method"] == "POST"
    assert parsed["url"] == "https://api.agency.go.th/v2/tourism/stats"
    assert parsed["auth_header"] == "Authorization"
    assert parsed["api_key"] == "my-secret-token-999"
    assert parsed["extra_headers"] == {"X-Dept-Code": "TH-83"}
    assert parsed["default_params"]["province"] == "Phuket"
    assert parsed["default_params"]["limit"] == 10
    assert "province" in parsed["suggested_param_hints"]


def test_json_mapper_filters_fields_and_masks_pii():
    sample_payload = {
        "meta": {"version": "1.0", "debug_trace": "x" * 500},
        "data": {
            "items": [
                {
                    "case_code": "TK-101",
                    "province": "ภูเก็ต",
                    "contact_name": "นายวิชัย ใจดี",
                    "phone": "0891234567",
                    "unused_blob": "ข้อมูลขยะขนาดใหญ่ที่ไม่ต้องส่งให้ LLM",
                }
            ]
        },
    }
    paths = discover_json_array_paths(sample_payload)
    assert paths[0]["path"] == "data.items"
    assert "case_code" in paths[0]["fields"]

    mapped_user = apply_smart_json_mapping(
        sample_payload,
        json_root_path="data.items",
        selected_fields=["case_code", "province", "contact_name", "phone"],
        mask_pii=True,
    )
    assert "TK-101" in mapped_user
    assert "unused_blob" not in mapped_user
    assert "debug_trace" not in mapped_user
    assert "0891234567" not in mapped_user
    assert "วิชัย" not in mapped_user


def test_smart_api_tool_hints_and_ttl_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_DB", str(tmp_path / "app.sqlite"))
    init_db()
    ensure_round4_schema()
    clear_smart_api_cache()

    upsert_api_connection(
        "gw_tour01",
        name="API สถิตินักท่องเที่ยว",
        category="data_api",
        url="https://api.tourism.example.org/v1/visitors",
        api_key="tok-123",
        auth_header="X-API-Key",
    )
    save_smart_api_config(
        "gw_tour01",
        {
            "http_method": "GET",
            "json_root_path": "result.rows",
            "selected_fields": ["province", "visitors"],
            "tool_description": "ดึงจำนวนนักท่องเที่ยวรายจังหวัด",
            "param_hints": "province, year",
            "cache_ttl_sec": 180,
        },
    )

    api_tools = {t.name: t for t in make_data_api_tools()}
    listing = api_tools["list_data_apis"].invoke({})
    assert "ดึงจำนวนนักท่องเที่ยวรายจังหวัด" in listing
    assert "province, year" in listing

    # จำลอง DNS public IP และ requests.get เพื่อเช็กว่ายิง HTTP แค่ครั้งเดียวแล้วติด TTL Cache
    import agents.tools as tools_mod

    monkeypatch.setattr(tools_mod, "_check_public_url", lambda u: None)
    hit_counter = {"n": 0}

    class FakeResp:
        status_code = 200
        url = "https://api.tourism.example.org/v1/visitors"

        def raise_for_status(self):
            pass

        def json(self):
            return {
                "result": {
                    "rows": [
                        {"province": "ภูเก็ต", "visitors": 125000, "extra_noise": "skip_me"}
                    ]
                }
            }

    def fake_get(*args, **kwargs):
        hit_counter["n"] += 1
        return FakeResp()

    monkeypatch.setattr(tools_mod.requests, "get", fake_get)

    tok = set_privileged_table_access(True)
    try:
        out1 = api_tools["query_data_api"].invoke({"provider_id": "gw_tour01", "params_json": '{"year": "2569"}'})
        out2 = api_tools["query_data_api"].invoke({"provider_id": "gw_tour01", "params_json": '{"year": "2569"}'})
        assert hit_counter["n"] == 1  # รอบที่ 2 ต้องดึงจาก TTL Cache ทันที
        assert "125000" in out1 and "125000" in out2
        assert "extra_noise" not in out1
    finally:
        reset_privileged_table_access(tok)


def test_chat_pinning_and_folders_sorting(tmp_path, monkeypatch):
    class FakeRes:
        answer = "รับทราบครับ"
        agent = "general"
        route = "direct"
        tools_used = []
        ask_web = False
        sources = []

    class FakeAgent:
        def chat(self, *a, **kw):
            return FakeRes()

        def reset(self, *a, **kw):
            pass

        def purge_expired(self, *a, **kw):
            return 0

        def close(self):
            pass

    monkeypatch.setattr(api, "build_agent", lambda *a, **kw: FakeAgent())
    monkeypatch.setenv("APP_DB", str(tmp_path / "app.sqlite"))
    monkeypatch.setenv("TABLES_DB", str(tmp_path / "tables.sqlite"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("KB_CHROMA_DIR", str(tmp_path / "chroma"))
    monkeypatch.setenv("REQUIRE_ADMIN_APPROVAL", "false")
    monkeypatch.setenv("RATE_LIMIT_PER_MIN", "100")

    with TestClient(api.app) as client:
        r_reg = client.post("/web/register", json={"username": "alice", "password": "password123"})
        assert r_reg.status_code == 200

        c1 = client.post("/web/chat", json={"message": "แชทเรื่องที่ 1"}).json()["chat_id"]
        c2 = client.post("/web/chat", json={"message": "แชทเรื่องที่ 2"}).json()["chat_id"]

        # ปักหมุดแชทที่ 1 และจัดเข้าโฟลเดอร์ "โครงการสำคัญ"
        org_res = client.patch(
            f"/web/chats/{c1}/organize",
            json={"is_pinned": True, "folder_name": "โครงการสำคัญ"},
        )
        assert org_res.status_code == 200
        assert org_res.json()["is_pinned"] is True
        assert org_res.json()["folder_name"] == "โครงการสำคัญ"

        # เมื่อดึงรายการแชท แชทที่ 1 ที่ปักหมุดต้องลอยขึ้นมาอยู่อันดับแรกสุดเสมอแม้สร้างก่อน
        chats = client.get("/web/chats").json()
        assert chats[0]["id"] == c1
        assert chats[0]["is_pinned"] is True
        assert chats[0]["folder_name"] == "โครงการสำคัญ"
        assert chats[1]["id"] == c2

        folders = client.get("/web/chat-folders").json()["folders"]
        assert folders == ["โครงการสำคัญ"]
