import ast
import time

import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding
from langchain_core.messages import AIMessage, HumanMessage

from agents.graph import AgentRunner, _parse_plan, _recent_history
from agents.tools import _eval
from rag_utils import build_retriever


# ---- Router: แปลงคำตอบเป็นแผนงาน ----
def test_parse_plan_two_tasks():
    text = '[{"agent":"knowledge","task":"ลาพักร้อน"},{"agent":"general","task":"วันนี้วันอะไร"}]'
    plan = _parse_plan(text, "คำถามเดิม")
    assert [p["agent"] for p in plan] == ["knowledge", "general"]


def test_parse_plan_accepts_code_fence():
    plan = _parse_plan('```json\n[{"agent":"research","task":"ข่าว"}]\n```', "q")
    assert plan == [{"agent": "research", "task": "ข่าว"}]


def test_parse_plan_drops_duplicate_agent():
    text = '[{"agent":"general","task":"a"},{"agent":"general","task":"b"}]'
    assert len(_parse_plan(text, "q")) == 1


def test_parse_plan_falls_back_to_general():
    assert _parse_plan("อ่านไม่ออก", "คำถาม") == [{"agent": "general", "task": "คำถาม"}]
    assert _parse_plan('[{"agent":"foo","task":"x"}]', "คำถาม")[0]["agent"] == "general"


# ---- ตัดประวัติ ----
def test_recent_history_starts_at_human_message():
    msgs = [HumanMessage(content="a"), AIMessage(content="b"), HumanMessage(content="c"),
            AIMessage(content="d"), HumanMessage(content="e")]
    assert len(_recent_history(msgs, limit=10)) == 5
    assert [m.content for m in _recent_history(msgs, limit=2)] == ["e"]


# ---- เครื่องคิดเลขต้องปลอดภัย ----
def test_calculator_is_safe():
    assert _eval(ast.parse("2+3*4", mode="eval")) == 14
    with pytest.raises(ValueError):
        _eval(ast.parse("__import__('os').system('ls')", mode="eval"))
    with pytest.raises(ValueError):
        _eval(ast.parse("9**999", mode="eval"))


# ---- ลบประวัติ session ที่เก่า ----
class FakeCheckpointer:
    def __init__(self):
        self.deleted = []

    def delete_thread(self, thread_id):
        self.deleted.append(thread_id)


def test_purge_expired_removes_only_old_sessions(tmp_path):
    cp = FakeCheckpointer()
    runner = AgentRunner(graph=None, checkpointer=cp, db_path=str(tmp_path / "m.sqlite"))
    runner._touch("old")
    runner._touch("fresh")
    runner._meta.execute("UPDATE session_activity SET last_used = ? WHERE thread_id = 'old'",
                         (time.time() - 40 * 86400,))
    runner._meta.commit()

    assert runner.purge_expired(30) == 1
    assert cp.deleted == ["old"]
    assert runner.purge_expired(30) == 0
    assert runner.purge_expired(0) == 0  # 0 = ไม่ลบ
    runner.close()


# ---- Chroma: index เก่าต้องถูกลบ ----
def test_old_index_is_pruned(tmp_path):
    kb, chroma = tmp_path / "kb.txt", str(tmp_path / "chroma")
    emb = DeterministicFakeEmbedding(size=8)

    kb.write_text("เอกสารเวอร์ชันแรก", encoding="utf-8")
    build_retriever(str(kb), emb, persist_dir=chroma, index_tag="fake")
    kb.write_text("เอกสารเวอร์ชันสอง", encoding="utf-8")
    retriever = build_retriever(str(kb), emb, persist_dir=chroma, index_tag="fake")

    names = [getattr(c, "name", c) for c in retriever.vectorstore._client.list_collections()]
    assert len(names) == 1

def test_purge_skips_web_chats(tmp_path):
    cp = FakeCheckpointer()
    runner = AgentRunner(graph=None, checkpointer=cp, db_path=str(tmp_path / "m.sqlite"))
    runner._touch("webchat/abc")
    runner._touch("n8n:old")
    runner._meta.execute("UPDATE session_activity SET last_used = ?", (time.time() - 90 * 86400,))
    runner._meta.commit()
    assert runner.purge_expired(30) == 1
    assert cp.deleted == ["n8n:old"]
    runner.close()