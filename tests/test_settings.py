# tests/test_settings.py
from __future__ import annotations

import pytest

from agents.search import _allowed_domains, _apply_site_query
from db import init_db
from knowledge import KnowledgeBase
from providers import clear_runtime_overrides, get_env, set_runtime_overrides


@pytest.fixture(autouse=True)
def clean_overrides():
    clear_runtime_overrides()
    yield
    clear_runtime_overrides()


def test_runtime_overrides_take_precedence(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    assert get_env("LLM_PROVIDER") == "groq"
    set_runtime_overrides({"LLM_PROVIDER": "matcha"})
    assert get_env("LLM_PROVIDER") == "matcha"
    set_runtime_overrides({"LLM_PROVIDER": None})
    assert get_env("LLM_PROVIDER") == "groq"


def test_settings_validation_and_persistence(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_DB", str(tmp_path / "app.sqlite"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("KB_CHROMA_DIR", str(tmp_path / "chroma"))
    monkeypatch.setenv("TABLES_DB", str(tmp_path / "tables.sqlite"))
    init_db()

    kb = KnowledgeBase()

    # overlap >= chunk_size ต้องไม่ผ่าน
    with pytest.raises(ValueError, match="chunk_overlap"):
        kb.update_settings({"chunk_size": 300, "chunk_overlap": 300})

    view = kb.update_settings(
        {
            "llm_provider": "matcha",
            "matcha_model": "gpt-4.1-mini",
            "embedding_provider": "matcha",
            "matcha_embedding_model": "Qwen3-Embedding-4B",
            "chunk_size": 600,
            "chunk_overlap": 60,
            "top_k": 5,
            "kb_max_distance": 0.70,
            "ocr_provider": "vision",
            "ocr_vision_model": "ict-vllm/typhoon-ocr-1-5",
            "search_allowed_domains": "go.th, phuket-vichit.go.th",
            "crawl_domains": ["www.phuket-vichit.go.th"],
        }
    )

    assert view["llm_provider"] == "matcha"
    assert view["matcha_model"] == "gpt-4.1-mini"
    assert view["chunk_size"] == 600
    assert view["chunk_overlap"] == 60
    assert view["top_k"] == 5
    assert view["kb_max_distance"] == pytest.approx(0.70)
    assert view["ocr_provider"] == "vision"
    assert _allowed_domains() == ["go.th", "phuket-vichit.go.th"]
    assert "site:go.th" in _apply_site_query("ประกาศสอบราคา", _allowed_domains())

    # ทดสอบโหลดค่าที่บันทึกไว้กลับมาในอินสแตนซ์ใหม่
    clear_runtime_overrides()
    kb2 = KnowledgeBase()
    kb2.load_saved_settings()
    assert kb2.chunk_size == 600
    assert kb2.k == 5
    assert get_env("MATCHA_MODEL") == "gpt-4.1-mini"

    kb.close()
    kb2.close()


def test_table_narrative_columns_update(tmp_path, monkeypatch):
    monkeypatch.setenv("TABLES_DB", str(tmp_path / "tables.sqlite"))
    from tables import TableStore

    ts = TableStore()
    ts.create(
        "doc1234567890",
        1,
        "report.xlsx",
        "Sheet1",
        ["รหัส", "ชื่อโครงการ", "หมายเหตุ"],
        [["001", "โครงการปรับปรุงถนน", "ดำเนินการในเขตเทศบาล"], ["002", "โครงการจัดซื้อ", "งบประมาณปี 2569"]],
    )

    metas = ts.list_tables_meta()
    assert len(metas) == 1
    tname = metas[0]["name"]

    res = ts.set_narrative_columns(tname, ["ชื่อโครงการ", "หมายเหตุ"])
    assert res["narrative"] == [1, 2]

    metas_after = ts.list_tables_meta()
    assert metas_after[0]["narrative"] == ["ชื่อโครงการ", "หมายเหตุ"]
