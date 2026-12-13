"""Worker Evaluasi: menutup lingkaran.

Menyusun rekap: performa tiap lini (dari ledger + tickets),
lalu meminta AI (atau aturan offline) mengusulkan keputusan
untuk siklus berikutnya. Usulan ini yang dibaca orkestrator
sebelum inisiasi baru.
"""

import json
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from .. import models
from ..ai import AIClient, offline_recap_proposals
from .base import Worker


class EvaluationWorker(Worker):
    name = "worker.evaluasi"

    def run(self, horizon_h: Optional[int] = None
            ) -> Optional[models.Recap]:
        hz = horizon_h or int(
            self.policy.get("orchestrator.evaluation_horizon_h", 12))
        cutoff = (datetime.now(timezone.utc) -
                  timedelta(hours=hz)).strftime("%Y-%m-%dT%H:%M:%SZ")

        tickets = self.state.all_tickets()
        totals = {
            "tickets_total": len(tickets),
            "published_24h": 0,
            "failed_24h": 0,
            "avg_score": 0.0,
        }
        scored = [t for t in tickets if t.status == models.STATUS_EVALUATED]
        if scored:
            totals["avg_score"] = round(
                sum(t.score for t in scored) / len(scored), 2)
        per_line: Dict[str, Dict] = {}
        for t in tickets:
            li = per_line.setdefault(t.line, {
                "total": 0, "published": 0, "failed": 0, "themes": []})
            li["total"] += 1
            if t.updated_at >= cutoff:
                if t.status == models.STATUS_PUBLISHED:
                    totals["published_24h"] += 1
                    li["published"] += 1
                elif t.status == models.STATUS_FAILED:
                    totals["failed_24h"] += 1
                    li["failed"] += 1
            if t.brief and t.brief.get("theme"):
                li["themes"].append(t.brief["theme"])
            if t.status == models.STATUS_FAILED and t.updated_at >= cutoff:
                pass
        # tema terakhir tiap lini (untuk hindari pengulangan)
        recent_themes: Dict[str, List[str]] = {
            ln: [t.brief["theme"] for t in tickets
                 if t.line == ln and t.brief and t.brief.get("theme")
                 and t.updated_at >= cutoff]
            for ln in per_line}
        for ln, li in per_line.items():
            li["themes"] = li["themes"][-10:]

        # ---- AI / offline: insights + proposals ----
        ai = AIClient(self.policy)
        prompt = (
            "Anda analis pabrik konten. Berikut data kinerja:\n"
            + json.dumps({"totals": totals, "per_line": per_line},
                         ensure_ascii=False)
            + "\nBalas JSON dengan skema: "
            '{"insights": ["..."], "proposals": ["..."]}. '
            "Insights = pola yang terlihat. Proposals = keputusan "
            "konkret untuk siklus berikutnya (maksimal 3, singkat).")
        out: Dict = {}
        if ai.token:
            out = ai.ask_json(prompt, lambda: offline_recap_proposals(
                totals, per_line)) or {}
        else:
            out = offline_recap_proposals(totals, per_line)
        insights = [str(x) for x in (out.get("insights") or [])][:5]
        proposals = [str(x) for x in (out.get("proposals") or [])][:3]

        rid = f"R-{datetime.now(timezone.utc).strftime('%m%d%H%M')}"
        recap = models.Recap(
            id=rid, horizon_h=hz, totals=totals, per_line=per_line,
            insights=insights, proposals=proposals)
        self.state.save_recap(recap)

        # beri skor tiket terpublikasi yang belum dievaluasi
        for t in tickets:
            if t.status == models.STATUS_PUBLISHED:
                t.status = models.STATUS_EVALUATED
                t.score = _score(t)
                t.updated_at = models._now()
                self.state.upsert_ticket(t)
        self.log("evaluate", subject=rid, result="ok",
                 detail={"published_24h": totals["published_24h"],
                         "usulan": proposals})
        return recap


def _score(t: models.Ticket) -> float:
    """Skor sederhana: keberhasilan tahap + kelengkapan data."""
    s = 50.0
    if t.brief:
        s += 10
    if t.artifact and t.artifact.get("files"):
        s += 10
    if t.publication and t.publication.get("url"):
        s += 10
    if t.note.startswith("render gagal"):
        s -= 30
    return max(0.0, min(100.0, s))
