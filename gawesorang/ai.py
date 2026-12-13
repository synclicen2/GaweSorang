"""Lapisan AI worker — 100% gratis via GitHub Models.

Rantai ketersediaan:
  1. GitHub Models (GPT-4.1 -> DeepSeek-V3 -> Llama-4 -> Phi-4)
  2. Jaring pengaman: generator heuristik offline (tanpa jaringan),
     agar pabrik tidak pernah berhenti.
"""

import json
import os
import random
import re
import urllib.request
import urllib.error
from typing import Any, Callable, Dict, List, Optional


class OfflineAIError(Exception):
    pass


class AIClient:
    """Klien inference: primary + fallback, retry, timeout."""

    def __init__(self, policy):
        self.policy = policy
        ai = policy.data.get("ai", {})
        self.primary: str = ai.get("primary_model", "openai/gpt-4.1")
        self.fallbacks: List[str] = list(ai.get("fallback_models", []))
        self.temperature: float = float(ai.get("temperature", 0.7))
        self.max_tokens: int = int(ai.get("max_tokens", 700))
        self.timeout: int = int(ai.get("request_timeout_s", 60))
        self.max_retries: int = int(ai.get("max_retries", 3))
        self.offline_fallback: bool = bool(ai.get("offline_fallback", True))
        env = ai.get("token_env", "GITHUB_TOKEN")
        self.base_url: str = ai.get("base_url", "").rstrip("/")
        self.token: str = os.environ.get(env, "")

    # ---------------- tingkat rendah ----------------
    def _post_chat(self, model: str, messages: List[Dict[str, str]],
                    temperature: float, max_tokens: int
                    ) -> Optional[str]:
        url = f"{self.base_url}/chat/completions"
        payload = json.dumps({
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }).encode()
        req = urllib.request.Request(
            url, data=payload, headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            }, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                body = json.loads(r.read().decode())
            return body["choices"][0]["message"]["content"]
        except (urllib.error.URLError, urllib.error.HTTPError, KeyError,
                IndexError, TimeoutError, json.JSONDecodeError, OSError):
            return None

    def complete(self, messages: List[Dict[str, str]],
                 temperature: Optional[float] = None,
                 max_tokens: Optional[int] = None) -> Optional[str]:
        """Coba primary lalu fallback; None jika semua gagal."""
        if not self.token or not self.base_url:
            return None
        chain = [self.primary] + self.fallbacks
        t = self.temperature if temperature is None else temperature
        m = self.max_tokens if max_tokens is None else max_tokens
        last_err: Optional[str] = None
        for attempt in range(1, self.max_retries + 1):
            for model in chain:
                out = self._post_chat(model, messages, t, m)
                if out and out.strip():
                    return out
                last_err = f"model {model} gagal (percobaan {attempt})"
        if last_err:
            print(f"[ai] rantai inference gagal: {last_err}")
        return None

    # ---------------- tingkat tinggi ----------------
    def ask_json(self, prompt: str, fallback: Callable[[], str],
                 temperature: Optional[float] = None) -> Dict[str, Any]:
        """Minta LLM membalas JSON; jika gagal -> generator offline."""
        raw = self.complete(
            [{"role": "system",
              "content": "Anda mesin konten. Balas HANYA JSON valid, "
                          "tanpa penjelasan, tanpa blok kode."},
             {"role": "user", "content": prompt}],
            temperature=temperature)
        if raw:
            parsed = _try_json(raw)
            if parsed is not None:
                return parsed
        if not self.offline_fallback:
            raise OfflineAIError("inference gagal dan offline_fallback off")
        print("[ai] memakai generator heuristik offline")
        return _try_json(fallback()) or {}


def _try_json(raw) -> Optional[Dict[str, Any]]:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str):
        return None
    raw = raw.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\n?", "", raw)
        raw = re.sub(r"\n?```$", "", raw)
    try:
        d = json.loads(raw)
        return d if isinstance(d, dict) else None
    except json.JSONDecodeError:
        # coba ambil objek pertama
        m = re.search(r"\{.*\}", raw, re.S)
        if m:
            try:
                d = json.loads(m.group(0))
                return d if isinstance(d, dict) else None
            except json.JSONDecodeError:
                return None
        return None


# ============ generator heuristik offline ============

_OFFLINE_TOPICS = [
    ("disiplin", "Rajin pangkal pandai"),
    ("konsistensi", "Sedikit tapi rutin mengalahkan banyak tapi sesekali"),
    ("fokus", "Tongkat kayu dan tongkat besi keduanya jadi besar kalau diarahkan"),
    ("belajar", "Tidak ada yang menghambat belajar selain berhenti mencoba"),
    ("keberanian", "Takut boleh, mundur jangan"),
    ("kesabaran", "Pohon besar tumbuh dari biji yang tidak terburu-buru"),
    ("kerja keras", "Keringat hari ini adalah penghematan penyesalan esok"),
    ("kemajuan", "Jangan bandingkan dirimu dengan orang lain, bandingkan dengan dirimu kemarin"),
]

_OFFLINE_PALETTE = [
    {"bg": "#1a1033", "fg": "#f5e7c8", "accent": "#d4af37",
     "deep": "#1220a520"},
    {"bg": "#0d1b4c", "fg": "#e8d9a8", "accent": "#c9a227",
     "deep": "#5b2a8630"},
    {"bg": "#2a1b4d", "fg": "#fff3d6", "accent": "#ffd700",
     "deep": "#1a1033"},
]


def offline_brief(line: str, n: int = 1) -> Dict[str, Any]:
    """Brief darurat tanpa jaringan."""
    themes = random.sample(_OFFLINE_TOPICS, k=min(n, len(_OFFLINE_TOPICS)))
    items = []
    for theme, quote in themes:
        pal = random.choice(_OFFLINE_PALETTE)
        items.append({
            "line": line,
            "title": f"Kartu Kutipan: {theme.title()}",
            "theme": theme,
            "quote": quote,
            "keywords": [theme, "kutipan", "motivasi", "kartu"],
            "palette": pal,
            "layout": random.choice(["klasik", "modern", "tumpuk"]),
        })
    return {"items": items}


def offline_recap_proposals(totals: Dict[str, Any],
                            per_line: Dict[str, Any]) -> Dict[str, Any]:
    """Usulan keputusan darurat berbasis aturan sederhana."""
    props: List[str] = []
    pub = int(totals.get("published_24h", 0))
    fail = int(totals.get("failed_24h", 0))
    if pub == 0:
        props.append("Belum ada publikasi — jalankan siklus produksi.")
    if fail > 2:
        props.append("Kegagalan naik — periksa worker produksi.")
    props.append("Pertahankan ritme publikasi berkala.")
    return {"insights": ["Data terbatas (mode offline)."],
            "proposals": props}
