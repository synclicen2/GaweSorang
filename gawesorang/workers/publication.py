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
from ..config import docs_dir, gallery_dir, ROOT
from .base import Worker
from ..recipes import get


def _rel_to_docs(p: str) -> str:
    """Path relatif terhadap docs/ untuk dipakai di GitHub Pages.

    Menerima absolut sandbox, rel-root (dari artefak produksi),
    atau rel-docs; selalu mengembalikan rel-docs.
    """
    d = docs_dir()
    if os.path.isabs(p):
        try:
            rp = os.path.relpath(p, d)
        except ValueError:
            return p.replace(os.sep, "/")
        return rp.replace(os.sep, "/")
    # relatif root repo (mis. docs/gallery/x.png)
    try:
        ap = os.path.normpath(os.path.join(ROOT, p))
        rp = os.path.relpath(ap, d)
    except ValueError:
        return p
    return rp.replace(os.sep, "/")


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
        entry["files"] = [_rel_to_docs(f["path"]) for f in art.files]
        if entry.get("image"):
            entry["image"] = _rel_to_docs(entry["image"])
        elif entry["files"]:
            pngs = [f for f in entry["files"] if f.endswith(".png")]
            if pngs:
                entry["image"] = pngs[0]
        # ganti entri lama untuk tiket yang sama
        manifest["items"] = [x for x in manifest.get("items", [])
                              if x.get("ticket") != t.id]
        manifest["items"].append(entry)
        manifest["items"].sort(key=lambda x: x.get("published_at", ""))

        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, ensure_ascii=False)
        # berkas galeri dijamin ada (hasil render worker produksi)
        for f in entry["files"]:
            assert os.path.exists(
                os.path.join(docs_dir(), f)), f"berkas galeri hilang: {f}"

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
                 detail={"kanal": pub.channels,
                         "berkas": entry["files"]})
        return pub
