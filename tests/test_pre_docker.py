# tests/test_pre_docker.py
from __future__ import annotations

import sqlite3
from types import SimpleNamespace

from agents.graph import AgentRunner
from web import _client_ip


class DummyCheckpointer:
    def delete_thread(self, tid: str) -> None:
        pass


def test_client_ip_respects_trust_proxy(monkeypatch):
    req = SimpleNamespace(
        headers={"x-forwarded-for": "203.150.10.5, 10.0.0.1", "x-real-ip": "203.150.10.9"},
        client=SimpleNamespace(host="172.17.0.1"),
    )

    # ค่าเริ่มต้น TRUST_PROXY=false ต้องไม่อ่าน X-Forwarded-For (กันปลอม IP)
    monkeypatch.setenv("TRUST_PROXY", "false")
    assert _client_ip(req) == "172.17.0.1"

    # เมื่อเปิด TRUST_PROXY=true ต้องได้ IP ตัวแรกของ X-Forwarded-For
    monkeypatch.setenv("TRUST_PROXY", "true")
    assert _client_ip(req) == "203.150.10.5"


def test_trim_checkpoints_keeps_only_latest_n(tmp_path):
    db_file = str(tmp_path / "memory.sqlite")
    conn = sqlite3.connect(db_file, check_same_thread=False)
    conn.execute("CREATE TABLE checkpoints (thread_id TEXT, checkpoint_id TEXT)")
    conn.execute("CREATE TABLE writes (thread_id TEXT, checkpoint_id TEXT, val TEXT)")

    # จำลองแชทเว็บที่มี 10 checkpoints
    for i in range(10):
        cid = f"cp_{i:04d}"
        conn.execute("INSERT INTO checkpoints VALUES (?, ?)", ("webchat/room1", cid))
        conn.execute("INSERT INTO writes VALUES (?, ?, ?)", ("webchat/room1", cid, "data"))
    conn.commit()

    runner = AgentRunner(graph=None, checkpointer=DummyCheckpointer(), conn=conn, db_path=db_file)
    trimmed = runner.trim_checkpoints(keep_per_thread=3)
    assert trimmed == 7

    remaining = [
        r[0]
        for r in conn.execute(
            "SELECT checkpoint_id FROM checkpoints WHERE thread_id = 'webchat/room1' ORDER BY checkpoint_id"
        ).fetchall()
    ]
    assert remaining == ["cp_0007", "cp_0008", "cp_0009"]

    remaining_writes = conn.execute("SELECT COUNT(*) FROM writes WHERE thread_id = 'webchat/room1'").fetchone()[0]
    assert remaining_writes == 3
    runner.close()
