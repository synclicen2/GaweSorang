"""Buku besar sistem (audit trail) — append-only ke data/ledger.jsonl.

Prinsip: kekuasaan penuh ADMIN, keterlacakan penuh.
Setiap tindakan orkestrator/worker tercatat: siapa, kapan, apa.
"""

import json
import os
import threading
from typing import Any, Dict, List, Optional

_LOCK = threading.Lock()


class Ledger:
    """Catatan append-only; dibaca dashboard & evaluator."""

    def __init__(self, path: Optional[str] = None):
        from .config import data_dir
        self.path = path or os.path.join(data_dir(), "ledger.jsonl")
        os.makedirs(os.path.dirname(self.path), exist_ok=True)

    def log(self, actor: str, action: str, subject: str = "",
            result: str = "", detail: Optional[Dict[str, Any]] = None,
            at: Optional[str] = None) -> Dict[str, Any]:
        import datetime
        ts = at or datetime.datetime.now(
            datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        entry = {
            "at": ts, "actor": actor, "action": action,
            "subject": subject, "result": result,
            "detail": detail or {},
        }
        with _LOCK:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry

    def entries(self, limit: int = 50,
                actor: Optional[str] = None) -> List[Dict[str, Any]]:
        if not os.path.exists(self.path):
            return []
        out: List[Dict[str, Any]] = []
        with open(self.path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    e = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if actor and e.get("actor") != actor:
                    continue
                out.append(e)
        return out[-limit:]

    def tail(self, limit: int = 10) -> List[Dict[str, Any]]:
        return self.entries(limit=limit)

    def size(self) -> int:
        if not os.path.exists(self.path):
            return 0
        n = 0
        with open(self.path, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    n += 1
        return n
