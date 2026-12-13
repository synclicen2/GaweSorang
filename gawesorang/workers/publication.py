"""Worker Publikasi: menyalurkan artefak.

Publikasi gratis di sini = galeri GitHub Pages:
  - menulis docs/manifest.json (indeks galeri)
  - menghasilkan halaman indeks galeri
  - menghasilkan "distribusi" (halaman detail per lini)
Rekam URL kanal (site_url dari policy).
"""

import json
import os
from typing import List, Optional

from .. import models
from ..config import docs_dir, gallery_dir
from .base import Worker
from ..recipes import get


class PublicationWorker(Worker):
    name = "worker.publikasi"

    def run(self, t: models.Ticket) -> Optional[models.Publication]:
        if not t.artifact:
            self.log("publish", subject=t.id, result="gagal",
                     detail={"alasan": "tiket tanpa artefak"})
            return None
        brief = models.Brief.from_dict(t.brief or {})
        art = models.Artifact.from_dict(t.artifact)
        recipe = get(t.line)

        manifest_path = os.path.join(docs_dir(), "manifest.json")
        manifest = {"items": []}
        if os.path.exists(manifest_path):
            try:
                with open(manifest_path, "r", encoding="utf-8") as f:
                    manifest = json.load(f)
            except json.JSONDecodeError:
                manifest = {"items": []}

        entry = recipe.summary(brief, art)
        entry["ticket"] = t.id
        entry["published_at"] = models._now()
        entry["files"] = [f["path"] for f in art.files]
        # ganti entri lama untuk tiket yang sama
        manifest["items"] = [x for x in manifest.get("items", [])
                              if x.get("ticket") != t.id]
        manifest["items"].append(entry)
        manifest["items"].sort(key=lambda x: x.get("published_at", ""))

        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, ensure_ascii=False)

        site = self.policy.get("publication.site_url", "")
        pub = models.Publication(
            ticket=t.id, line=t.line,
            url=site, channels=["gallery", "manifest"],
            published_at=models._now())
        t.status = models.STATUS_PUBLISHED
        t.publication = pub.to_dict()
        t.updated_at = models._now()
        self.state.upsert_ticket(t)
        self.log("publish", subject=t.id, result="ok",
                 detail={"kanal": pub.channels, "berkas": entry["files"]})
        return pub
