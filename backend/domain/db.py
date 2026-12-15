"""SQLite persistence layer for AdvocateCall cases, clauses, transcript logs, and SMS receipts."""

import json
import sqlite3
from pathlib import Path
from typing import Any


DB_PATH = Path(__file__).resolve().parent.parent / "advocate_call.db"


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS cases (
                case_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                provider TEXT NOT NULL,
                category TEXT NOT NULL,
                goal TEXT NOT NULL,
                target_amount REAL NOT NULL,
                caller_phone TEXT DEFAULT '',
                policy_title TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'ready',
                call_sid TEXT DEFAULT '',
                proposed_amount REAL DEFAULT NULL,
                proposed_summary TEXT DEFAULT '',
                settlement_status TEXT NOT NULL DEFAULT 'none',
                steer_queue TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS policy_clauses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id TEXT NOT NULL,
                clause_id TEXT NOT NULL,
                section TEXT NOT NULL,
                title TEXT NOT NULL,
                text TEXT NOT NULL,
                cited_count INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY(case_id) REFERENCES cases(case_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS transcript_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id TEXT NOT NULL,
                speaker TEXT NOT NULL,
                event_type TEXT NOT NULL,
                content TEXT NOT NULL,
                cited_sections TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                FOREIGN KEY(case_id) REFERENCES cases(case_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS sms_receipts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                case_id TEXT NOT NULL,
                sid TEXT NOT NULL,
                recipient TEXT NOT NULL,
                status TEXT NOT NULL,
                body TEXT NOT NULL,
                mode TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(case_id) REFERENCES cases(case_id) ON DELETE CASCADE
            );
            """
        )


def list_cases() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM cases ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]


def get_case(case_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM cases WHERE case_id = ?", (case_id,)).fetchone()
        if not row:
            return None
        case = dict(row)
        case["steer_queue"] = json.loads(case["steer_queue"] or "[]")
        clauses = conn.execute(
            "SELECT clause_id, section, title, text, cited_count FROM policy_clauses WHERE case_id = ? ORDER BY id",
            (case_id,),
        ).fetchall()
        events = conn.execute(
            "SELECT id, speaker, event_type, content, cited_sections, created_at FROM transcript_events WHERE case_id = ? ORDER BY id",
            (case_id,),
        ).fetchall()
        receipts = conn.execute(
            "SELECT id, sid, recipient, status, body, mode, created_at FROM sms_receipts WHERE case_id = ? ORDER BY id DESC",
            (case_id,),
        ).fetchall()
        case["clauses"] = [dict(c) for c in clauses]
        case["events"] = [
            {**dict(e), "cited_sections": json.loads(e["cited_sections"] or "[]")} for e in events
        ]
        case["sms_receipts"] = [dict(s) for s in receipts]
        return case


def create_case(case_data: dict[str, Any], clauses: list[dict[str, str]]) -> dict[str, Any]:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO cases (case_id, title, provider, category, goal, target_amount, caller_phone, policy_title, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                case_data["case_id"],
                case_data["title"],
                case_data["provider"],
                case_data["category"],
                case_data["goal"],
                case_data["target_amount"],
                case_data.get("caller_phone", ""),
                case_data["policy_title"],
                case_data.get("status", "ready"),
                case_data["created_at"],
            ),
        )
        for clause in clauses:
            conn.execute(
                """
                INSERT INTO policy_clauses (case_id, clause_id, section, title, text)
                VALUES (?, ?, ?, ?, ?)
                """,
                (case_data["case_id"], clause["clause_id"], clause["section"], clause["title"], clause["text"]),
            )
    created = get_case(case_data["case_id"])
    assert created is not None
    return created


def replace_clauses(case_id: str, policy_title: str, clauses: list[dict[str, str]]) -> None:
    with get_conn() as conn:
        conn.execute("UPDATE cases SET policy_title = ? WHERE case_id = ?", (policy_title, case_id))
        conn.execute("DELETE FROM policy_clauses WHERE case_id = ?", (case_id,))
        for clause in clauses:
            conn.execute(
                """
                INSERT INTO policy_clauses (case_id, clause_id, section, title, text)
                VALUES (?, ?, ?, ?, ?)
                """,
                (case_id, clause["clause_id"], clause["section"], clause["title"], clause["text"]),
            )


def append_event(
    case_id: str,
    speaker: str,
    event_type: str,
    content: str,
    created_at: str,
    cited_sections: list[str] | None = None,
) -> dict[str, Any]:
    cited = cited_sections or []
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO transcript_events (case_id, speaker, event_type, content, cited_sections, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (case_id, speaker, event_type, content, json.dumps(cited), created_at),
        )
        for sec in cited:
            conn.execute(
                "UPDATE policy_clauses SET cited_count = cited_count + 1 WHERE case_id = ? AND section = ?",
                (case_id, sec),
            )
        return {
            "id": cur.lastrowid,
            "speaker": speaker,
            "event_type": event_type,
            "content": content,
            "cited_sections": cited,
            "created_at": created_at,
        }


def enqueue_steer(case_id: str, instruction: str) -> list[str]:
    with get_conn() as conn:
        row = conn.execute("SELECT steer_queue FROM cases WHERE case_id = ?", (case_id,)).fetchone()
        queue = json.loads(row["steer_queue"] or "[]") if row else []
        queue.append(instruction)
        conn.execute("UPDATE cases SET steer_queue = ? WHERE case_id = ?", (json.dumps(queue), case_id))
        return queue


def pop_all_steers(case_id: str) -> list[str]:
    with get_conn() as conn:
        row = conn.execute("SELECT steer_queue FROM cases WHERE case_id = ?", (case_id,)).fetchone()
        queue = json.loads(row["steer_queue"] or "[]") if row else []
        conn.execute("UPDATE cases SET steer_queue = '[]' WHERE case_id = ?", (case_id,))
        return queue


def update_case_fields(case_id: str, **fields: Any) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k} = ?" for k in fields)
    vals = [*fields.values(), case_id]
    with get_conn() as conn:
        conn.execute(f"UPDATE cases SET {cols} WHERE case_id = ?", vals)


def add_sms_receipt(case_id: str, receipt: dict[str, str], created_at: str) -> dict[str, Any]:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO sms_receipts (case_id, sid, recipient, status, body, mode, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                case_id,
                receipt["sid"],
                receipt["to"],
                receipt["status"],
                receipt["body"],
                receipt["mode"],
                created_at,
            ),
        )
        return {
            "id": cur.lastrowid,
            "sid": receipt["sid"],
            "recipient": receipt["to"],
            "status": receipt["status"],
            "body": receipt["body"],
            "mode": receipt["mode"],
            "created_at": created_at,
        }


def list_all_receipts() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT r.*, c.title AS case_title, c.provider, c.settlement_status
            FROM sms_receipts r
            JOIN cases c ON r.case_id = c.case_id
            ORDER BY r.id DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]
