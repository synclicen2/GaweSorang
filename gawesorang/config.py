"""Konfigurasi sistem: memuat policy.json (panel kendali ADMIN).

policy.json adalah satu-satunya tempat kebijakan berubah —
perubahan oleh ADMIN tercatat di ledger.
"""

import json
import os
import time
from typing import Any, Dict, List, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def repo_root() -> str:
    return ROOT


def data_dir() -> str:
    env = os.environ.get("GAWE_DATA_DIR")
    if env:
        return env
    return os.path.join(ROOT, "data")


def docs_dir() -> str:
    env = os.environ.get("GAWE_DOCS_DIR")
    if env:
        return env
    return os.path.join(ROOT, "docs")


def gallery_dir() -> str:
    return os.path.join(docs_dir(), "gallery")


DEFAULT_POLICY: Dict[str, Any] = {
    "admin": "synclicen2",
    "orchestrator": {
        "mode": "autopilot",             # autopilot | assisted
        "batch_size": 2,                  # tiket per lini per siklus
        "evaluation_horizon_h": 12,
        "min_publish_interval_min": 0,
        "approval_gate": None,            # None = tanpa gerbang manual
    },
    "workers": {
        "preproduction": {"enabled": True, "provider": "github-models"},
        "production": {"enabled": True, "provider": "cairosvg"},
        "publication": {"enabled": True, "provider": "pages"},
        "evaluation": {"enabled": True, "provider": "traffic+ai"},
    },
    "ai": {
        "primary_model": "openai/gpt-4.1",
        "fallback_models": [
            "deepseek/DeepSeek-V3-0324",
            "meta/Llama-4-Scout-17B-16E-Instruct",
            "microsoft/Phi-4",
        ],
        "temperature": 0.7,
        "max_tokens": 700,
        "request_timeout_s": 60,
        "max_retries": 3,
        "offline_fallback": True,         # generator heuristik offline
        "token_env": "GITHUB_TOKEN",     # di Actions via secret; lokal via env
        "base_url": "https://models.github.ai/inference",
    },
    "publication": {
        "channels": ["gallery"],
        "site_url": "https://synclicen2.github.io/GaweSorang/",
    },
    "lines": ["kartu_kutipan", "template_desain"],
    "roles": {
        "admin": ["*"],
        "orchestrator": [
            "ticket.create", "ticket.update",
            "worker.dispatch", "policy.read",
            "recap.read", "line.enable", "line.disable",
        ],
        "worker": ["ticket.read", "ticket.update", "recap.read"],
    },
}


class Policy:
    """Panel kendali ADMIN: baca/tulis policy.json."""

    def __init__(self, path: Optional[str] = None):
        self.path = path or os.path.join(ROOT, "policy.json")
        self.data: Dict[str, Any] = {}
        self.load()

    def load(self) -> None:
        if os.path.exists(self.path):
            with open(self.path, "r", encoding="utf-8") as f:
                self.data = json.load(f)
        else:
            self.data = json.loads(json.dumps(DEFAULT_POLICY))
            self.save()

    def save(self) -> None:
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=2, ensure_ascii=False)
            f.write("\n")

    def get(self, dotted: str, default: Any = None) -> Any:
        cur: Any = self.data
        for part in dotted.split("."):
            if not isinstance(cur, dict) or part not in cur:
                return default
            cur = cur[part]
        return cur

    def set(self, dotted: str, value: Any) -> None:
        parts = dotted.split(".")
        cur = self.data
        for p in parts[:-1]:
            cur = cur.setdefault(p, {})
        cur[parts[-1]] = value
        self.save()
