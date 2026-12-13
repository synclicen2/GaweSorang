"""Worker Produksi: merender ARTEFAK dari brief.

Worker ini hanya memanggil resep lini (svg -> png, dsb.);
tidak berhubungan langsung dengan platform eksternal.
Path yang disimpan relatif terhadap root repo (portabel).
"""

import os
from typing import List, Optional

from .. import models
from .base import Worker
from ..recipes import get
from ..config import ROOT


def _rel_to_root(p: str) -> str:
    try:
        return os.path.relpath(p, ROOT).replace(os.sep, "/")
    except ValueError:
        return p


class ProductionWorker(Worker):
    name = "worker.produksi"

    def run(self, t: models.Ticket) -> Optional[models.Artifact]:
        if not t.brief:
            self.log("produce", subject=t.id, result="gagal",
                     detail={"alasan": "tiket tanpa brief"})
            return None
        brief = models.Brief.from_dict(t.brief)
        recipe = get(t.line)
        from ..config import gallery_dir
        line_dir = os.path.join(gallery_dir(), t.line)
        os.makedirs(line_dir, exist_ok=True)
        try:
            files = recipe.render(brief, line_dir)
        except Exception as e:  # jaring pengaman render
            self.log("produce", subject=t.id, result="gagal",
                     detail={"alasan": str(e)})
            t.status = models.STATUS_FAILED
            t.note = f"render gagal: {e}"
            t.updated_at = models._now()
            self.state.upsert_ticket(t)
            return None
        if not files:
            self.log("produce", subject=t.id, result="gagal",
                     detail={"alasan": "resep tidak menghasilkan berkas"})
            t.status = models.STATUS_FAILED
            t.note = "render tanpa berkas"
            t.updated_at = models._now()
            self.state.upsert_ticket(t)
            return None
        # simpan path relatif root repo
        files = [{"path": _rel_to_root(f["path"]), "kind": f["kind"]}
                 for f in files]
        art = models.Artifact(ticket=t.id, line=t.line, files=files,
                              meta={"recipe": brief.recipe or "default"})
        t.status = models.STATUS_PRODUCED
        t.artifact = art.to_dict()
        t.updated_at = models._now()
        self.state.upsert_ticket(t)
        self.log("produce", subject=t.id, result="ok",
                 detail={"berkas": [f["path"] for f in files]})
        return art
