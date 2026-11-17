"""เทสต์หัวข้อ 4ก: ถามผู้ใช้ก่อนค้นเว็บ (ไม่เรียก LLM จริง ไม่ใช้อินเทอร์เน็ต)"""
import sqlite3

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from agents.graph import (
    ASK_WEB_MARK, ASK_WEB_QUESTION,
    _make_router, _make_worker, _normalize_reply,
)
from db import _ensure_ask_web_column


# ---------- ตัวปลอม ----------
class FakeLLM:
    """คืนคำตอบที่กำหนดไว้ และนับจำนวนครั้งที่ถูกเรียก"""
    def __init__(self, reply='[{"agent": "general", "task": "x"}]'):
        self.reply, self.calls = reply, 0

    def invoke(self, messages):
        self.calls += 1
        return AIMessage(content=self.reply)


class FakeAgent:
    """จำ input ล่าสุดไว้ แล้วต่อท้ายด้วยคำตอบที่กำหนด"""
    def __init__(self, answer):
        self.answer, self.last_input = answer, None

    def invoke(self, payload):
        self.last_input = payload["messages"]
        return {"messages": payload["messages"] + [AIMessage(content=self.answer)]}


def _router_state(text, pending=None):
    state = {"messages": [HumanMessage(content="ลาคลอดได้กี่วัน"),
                          AIMessage(content="ไม่พบข้อมูล..."),
                          HumanMessage(content=text)]}
    if pending is not None:               # None = จำลอง checkpoint เก่าที่ไม่มีคีย์นี้
        state["pending_web"] = pending
    return state


def _worker_state(task="ลาคลอดได้กี่วัน", standalone=False, user_text=None):
    item = {"agent": "knowledge", "task": task}
    if standalone:
        item["standalone"] = True
    return {"messages": [HumanMessage(content=user_text or task)],
            "plan": [item], "step": 0, "turn_start": 0}


# ---------- _normalize_reply ----------
@pytest.mark.parametrize("raw, expected", [
    ("ค้นเว็บ", "ค้นเว็บ"),
    ("ค้นเลยครับ", "ค้นเลย"),
    ("ไม่ต้องนะคะ", "ไม่ต้อง"),
    ("OK!", "ok"),
    ("  ใช่ค่ะ ", "ใช่"),
])
def test_normalize_reply(raw, expected):
    assert _normalize_reply(raw) == expected


# ---------- router ----------
@pytest.mark.parametrize("reply", ["ค้นเว็บ", "ค้นเลยครับ", "ok"])
def test_router_yes_goes_to_research_without_llm(reply):
    llm = FakeLLM()
    out = _make_router(llm)(_router_state(reply, pending="ลาคลอดได้กี่วัน"))
    assert llm.calls == 0
    assert out["plan"] == [{"agent": "research", "task": "ลาคลอดได้กี่วัน", "standalone": True}]
    assert out["pending_web"] == ""
    assert out["turn_start"] == 2


@pytest.mark.parametrize("reply", ["ไม่ต้อง", "ไม่เอาครับ", "no"])
def test_router_no_ends_turn(reply):
    llm = FakeLLM()
    out = _make_router(llm)(_router_state(reply, pending="ลาคลอดได้กี่วัน"))
    assert llm.calls == 0
    assert out["plan"] == []
    assert out["pending_web"] == ""
    assert out["messages"][0].type == "ai"


def test_router_other_text_cancels_pending():
    llm = FakeLLM('[{"agent": "knowledge", "task": "ลาพักร้อนได้กี่วัน"}]')
    out = _make_router(llm)(_router_state("แล้วลาพักร้อนล่ะ", pending="ลาคลอดได้กี่วัน"))
    assert llm.calls == 1
    assert out["plan"][0]["agent"] == "knowledge"
    assert out["pending_web"] == ""


def test_router_explicit_web_without_pending_uses_previous_question():
    """เมื่อไม่มี pending_web แต่ผู้ใช้พิมพ์สั่ง 'ค้นเว็บ' อย่างชัดเจน ระบบต้องดึงคำถามก่อนหน้าส่งเข้า research ทันทีโดยไม่เปลือง LLM"""
    llm = FakeLLM()
    out = _make_router(llm)(_router_state("ค้นเว็บ", pending=""))
    assert llm.calls == 0
    assert out["plan"] == [{"agent": "research", "task": "ลาคลอดได้กี่วัน", "standalone": True}]
    assert out["pending_web"] == ""


def test_router_yes_without_pending_uses_llm():
    """คำตอบรับสั้นๆ (เช่น 'ตกลง' / 'ok') เมื่อไม่มี pending_web ต้องส่งให้ Router LLM ตีความตามปกติ"""
    llm = FakeLLM('[{"agent": "general", "task": "ตกลง"}]')
    _make_router(llm)(_router_state("ตกลง", pending=""))
    assert llm.calls == 1


def test_router_old_checkpoint_without_key():
    llm = FakeLLM()
    out = _make_router(llm)(_router_state("สวัสดี"))
    assert llm.calls == 1
    assert out["pending_web"] == ""


# ---------- worker ----------
@pytest.mark.parametrize("answer", [
    f"ฉันไม่พบข้อมูลดังกล่าวในเอกสารครับ {ASK_WEB_MARK}",
    "ฉันไม่พบข้อมูลดังกล่าวในเอกสารครับ",                                   # โมเดลลืมใส่เครื่องหมาย
    f"ฉันไม่พบข้อมูลดังกล่าวในเอกสารครับ\n\n{ASK_WEB_QUESTION} {ASK_WEB_MARK}",  # โมเดลถามเองแล้ว
])
def test_knowledge_not_found_sets_pending(answer):
    out = _make_worker(FakeAgent(answer), ask_web=True)(_worker_state())
    text = out["messages"][-1].content
    assert ASK_WEB_MARK not in text
    assert text.count(ASK_WEB_QUESTION) == 1
    assert out["pending_web"] == "ลาคลอดได้กี่วัน"
    assert out["step"] == 1


def test_knowledge_found_no_pending():
    out = _make_worker(FakeAgent("ลาคลอดได้ 98 วันครับ"), ask_web=True)(_worker_state())
    assert "pending_web" not in out
    assert out["messages"][-1].content == "ลาคลอดได้ 98 วันครับ"


def test_non_knowledge_worker_never_asks():
    out = _make_worker(FakeAgent("ไม่พบข้อมูลดังกล่าวในเอกสาร"))(_worker_state())
    assert "pending_web" not in out
    assert ASK_WEB_QUESTION not in out["messages"][-1].content


def test_standalone_sends_original_question():
    agent = FakeAgent("ผลการค้นเว็บ...")
    _make_worker(agent)(_worker_state(standalone=True, user_text="ค้นเว็บ"))
    sent = agent.last_input[-1].content
    assert "ลาคลอดได้กี่วัน" in sent
    assert "ค้นเว็บ" not in sent


# ---------- migration ----------
def test_ask_web_migration_is_idempotent():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, chat_id TEXT, role TEXT, content TEXT)")
    c.execute("INSERT INTO messages (chat_id, role, content) VALUES ('a', 'user', 'old')")
    _ensure_ask_web_column(c)
    _ensure_ask_web_column(c)                     # รันซ้ำต้องไม่ error
    assert c.execute("SELECT ask_web FROM messages").fetchone()[0] == 0
