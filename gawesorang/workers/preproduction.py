"""Worker Pre-Produksi: meriset dan menyusun BRIEF.

Pakai AI (GitHub Models) bila tersedia; jika tidak, generator
heuristik offline. Pilihan tema diarahkan rekap evaluasi sebelumnya
(feedback loop).
"""

import random
from typing import Dict, List, Optional

from .. import models
from ..ai import AIClient
from .base import Worker
from ..recipes import get


def _draw_offline(recipe, n: int, avoid: List[str],
                   max_rounds: int = 4) -> List[Dict]:
    """Unduh item offline berulang sampai cukup yang lolos avoid."""
    out: List[Dict] = []
    for _ in range(max_rounds):
        need = n - len(out)
        if need <= 0:
            break
        items = recipe.offline_items(need) or []
        for it in items:
            theme = str(it.get("theme", "")).strip().lower()
            if theme and theme in avoid:
                continue
            out.append(it)
            if len(out) >= n:
                break
    return out[:n]


class PreProductionWorker(Worker):
    name = "worker.preproduksi"

    def run(self, line: str, n: int = 1,
            avoid_themes: Optional[List[str]] = None
            ) -> List[models.Ticket]:
        """Hasilkan n tiket baru berstatus PLANNED (belum berbrief)."""
        recipe = get(line)
        avoid = [a.lower() for a in (avoid_themes or [])]
        tickets: List[models.Ticket] = []
        ai = AIClient(self.policy)

        briefs: List[Dict] = []
        if ai.token:
            prompt = recipe.prompt_hint(n) + (
                "\nHindari tema berikut karena baru dipakai: "
                + (", ".join(avoid) if avoid else "tidak ada")
                + ".")
            out = ai.ask_json(
                prompt,
                lambda: {"items": recipe.offline_items(n)})
            briefs = (out or {}).get("items") or []
            if not isinstance(briefs, list):
                briefs = []
        else:
            # tanpa jaringan/token: generator offline resep (sadari avoid)
            briefs = _draw_offline(recipe, n, avoid)

        # terapkan hindari tema lalu normalisasi
        for it in briefs:
            theme = str(it.get("theme", "")).lower()
            if theme and theme in avoid:
                continue
            tid = f"{line}-{_short_id()}"
            t = models.Ticket(id=tid, line=line, status=models.STATUS_PLANNED)
            self.state.upsert_ticket(t)
            b = recipe.normalize_item(it, tid, line)
            if b is None:
                t.status = models.STATUS_FAILED
                t.note = "brief dari AI tidak valid"
                t.updated_at = models._now()
                self.state.upsert_ticket(t)
                self.log("brief", subject=t.id, result="gagal",
                         detail={"alasan": "item tidak valid"})
                continue
            t.status = models.STATUS_BRIEFED
            t.brief = b.to_dict()
            t.updated_at = models._now()
            self.state.upsert_ticket(t)
            self.log("brief", subject=t.id, result="ok",
                     detail={"tema": b.theme})
            tickets.append(t)
        return tickets


def _short_id() -> str:
    import datetime
    ts = datetime.datetime.now(datetime.timezone.utc)
    rnd = random.randint(100, 999)
    return ts.strftime("%m%d%H%M") + str(rnd)
