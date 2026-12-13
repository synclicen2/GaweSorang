"""Mesin status: SQLite di data/state.db.

Menyimpan tiket, recap, dan event pipeline.
Satu berkas, tanpa server — kompatibel dengan GitHub Actions.
"""

import json
import os
import sqlite3
import threading
import datetime
from typing import Any, Dict, List, Optional

from . import models

_LOCK = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets (
    id TEXT PRIMARY KEY,
    line TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    brief TEXT,
    artifact TEXT,
    publication TEXT,
    score REAL DEFAULT 0,
    note TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS recaps (
    id TEXT PRIMARY KEY,
    at TEXT NOT NULL,
    horizon_h INTEGER DEFAULT 12,
    totals TEXT,
    per_line TEXT,
    insights TEXT,
    proposals TEXT
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    kind TEXT NOT NULL,
    ticket TEXT,
    worker TEXT,
    detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_tickets_status ON tickets(status);
CREATE INDEX IF NOT EXISTS idx_tickets_line ON tickets(line);
CREATE INDEX IF NOT EXISTS idx_events_ticket ON events(ticket);
"""


def utcnow() -> str:
    return datetime.datetime.now(
        datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class StateDB:
    """Antarmuka status sistem (tiket, rekap, event)."""

    def __init__(self, path: Optional[str] = None):
        from .config import data_dir
        self.path = path or os.path.join(data_dir(), "state.db")
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        with self.conn:
            self.conn.executescript(SCHEMA)

    # ---------- tiket ----------
    def upsert_ticket(self, t: models.Ticket) -> None:
        with _LOCK, self.conn:
            self.conn.execute(
                """INSERT INTO tickets
                   (id, line, status, created_at, updated_at,
                    brief, artifact, publication, score, note)
                   VALUES (?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET
                     status=excluded.status,
                     updated_at=excluded.updated_at,
                     brief=excluded.brief,
                     artifact=excluded.artifact,
                     publication=excluded.publication,
                     score=excluded.score,
                     note=excluded.note""",
                (t.id, t.line, t.status, t.created_at, t.updated_at,
                 json.dumps(t.brief) if t.brief else None,
                 json.dumps(t.artifact) if t.artifact else None,
                 json.dumps(t.publication) if t.publication else None,
                 t.score, t.note))

    def get_ticket(self, ticket_id: str) -> Optional[models.Ticket]:
        r = self.conn.execute(
            "SELECT * FROM tickets WHERE id=?", (ticket_id,)).fetchone()
        if not r:
            return None
        return models.Ticket.from_dict({
            "id": r["id"], "line": r["line"], "status": r["status"],
            "created_at": r["created_at"], "updated_at": r["updated_at"],
            "brief": json.loads(r["brief"]) if r["brief"] else None,
            "artifact": json.loads(r["artifact"]) if r["artifact"] else None,
            "publication": json.loads(r["publication"]) if r["publication"] else None,
            "score": r["score"], "note": r["note"],
        })

    def tickets_by_status(self, status: str) -> List[models.Ticket]:
        rows = self.conn.execute(
            "SELECT id FROM tickets WHERE status=? ORDER BY updated_at",
            (status,)).fetchall()
        out = []
        for r in rows:
            t = self.get_ticket(r["id"])
            if t:
                out.append(t)
        return out

    def tickets_by_line(self, line: str,
                        statuses: Optional[List[str]] = None
                        ) -> List[models.Ticket]:
        q = "SELECT id FROM tickets WHERE line=?"
        args: List[Any] = [line]
        if statuses:
            q += " AND status IN (%s)" % ",".join("?" * len(statuses))
            args += statuses
        rows = self.conn.execute(q + " ORDER BY updated_at", args).fetchall()
        out = []
        for r in rows:
            t = self.get_ticket(r["id"])
            if t:
                out.append(t)
        return out

    def all_tickets(self) -> List[models.Ticket]:
        rows = self.conn.execute(
            "SELECT id FROM tickets ORDER BY updated_at").fetchall()
        out = []
        for r in rows:
            t = self.get_ticket(r["id"])
            if t:
                out.append(t)
        return out

    def count_tickets(self, status: Optional[str] = None) -> int:
        if status:
            return self.conn.execute(
                "SELECT COUNT(*) c FROM tickets WHERE status=?",
                (status,)).fetchone()["c"]
        return self.conn.execute(
            "SELECT COUNT(*) c FROM tickets").fetchone()["c"]

    # ---------- rekap ----------
    def save_recap(self, r: models.Recap) -> None:
        with _LOCK, self.conn:
            self.conn.execute(
                """INSERT OR REPLACE INTO recaps
                   (id, at, horizon_h, totals, per_line, insights, proposals)
                   VALUES (?,?,?,?,?,?,?)""",
                (r.id, r.at, r.horizon_h,
                 json.dumps(r.totals), json.dumps(r.per_line),
                 json.dumps(r.insights), json.dumps(r.proposals)))

    def latest_recap(self) -> Optional[models.Recap]:
        r = self.conn.execute(
            "SELECT * FROM recaps ORDER BY at DESC, id DESC LIMIT 1"
        ).fetchone()
        if not r:
            return None
        return models.Recap.from_dict({
            "id": r["id"], "at": r["at"], "horizon_h": r["horizon_h"],
            "totals": json.loads(r["totals"]),
            "per_line": json.loads(r["per_line"]),
            "insights": json.loads(r["insights"]),
            "proposals": json.loads(r["proposals"]),
        })

    # ---------- event ----------
    def add_event(self, kind: str, ticket: Optional[str] = None,
                  worker: Optional[str] = None,
                  detail: Optional[Dict[str, Any]] = None) -> None:
        with _LOCK, self.conn:
            self.conn.execute(
                """INSERT INTO events (at, kind, ticket, worker, detail)
                   VALUES (?,?,?,?,?)""",
                (utcnow(), kind, ticket, worker,
                 json.dumps(detail or {}, ensure_ascii=False)))

    def recent_events(self, limit: int = 20) -> List[Dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [{
            "at": r["at"], "kind": r["kind"], "ticket": r["ticket"],
            "worker": r["worker"],
            "detail": json.loads(r["detail"] or "{}"),
        } for r in rows]

    def close(self) -> None:
        self.conn.close()
