"""Uji Fase 4: orkestrator end-to-end.

Dua mode diuji:
  - siklus ganda jalur offline (deterministik, tanpa jaringan)
  - integritas snapshot & manifest
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.pop("GITHUB_TOKEN", None)   # paksa jalur offline


class _DirCase(unittest.TestCase):
    """Isolasi data/docs per test via env override."""

    def setUp(self):
        from gawesorang.recipes import register, reset
        reset()
        from gawesorang.recipes.quote_card import QuoteCardRecipe
        from gawesorang.recipes.design_template import DesignTemplateRecipe
        register(QuoteCardRecipe())
        register(DesignTemplateRecipe())
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["GAWE_DATA_DIR"] = os.path.join(self.tmp.name, "data")
        os.environ["GAWE_DOCS_DIR"] = os.path.join(self.tmp.name, "docs")
        os.makedirs(self.tmp.name, exist_ok=True)

    def tearDown(self):
        os.environ.pop("GAWE_DATA_DIR", None)
        os.environ.pop("GAWE_DOCS_DIR", None)
        self.tmp.cleanup()

from gawesorang import models
from gawesorang.config import Policy, docs_dir, gallery_dir
from gawesorang.ledger import Ledger
from gawesorang.rbac import RBAC
from gawesorang.state import StateDB
from gawesorang.orchestrator import Orchestrator
import shutil


def _clean_docs():
    for d in (gallery_dir(),):
        if os.path.isdir(d):
            shutil.rmtree(d, ignore_errors=True)
    for f in ("manifest.json", "snapshot.json"):
        p = os.path.join(docs_dir(), f)
        if os.path.exists(p):
            os.remove(p)


class TestOrchestratorCycle(_DirCase):

    def test_double_cycle_offline(self):
        self.policy = Policy()
        self.state = StateDB()
        self.ledger = Ledger()
        self.rbac = RBAC(self.policy)
        orch = Orchestrator(self.policy, self.state, self.ledger, self.rbac)
        # siklus 1
        out1 = orch.cycle()
        self.assertGreaterEqual(out1["created"], 1)
        self.assertGreaterEqual(out1["published"], 1)
        # manifest & snapshot nyata
        m = json.load(open(os.path.join(docs_dir(), "manifest.json"),
                           encoding="utf-8"))
        self.assertGreaterEqual(len(m["items"]), 1)
        for it in m["items"]:
            for f in it["files"]:
                fp = os.path.join(docs_dir(), f)
                self.assertTrue(os.path.exists(fp), f"berkas hilang: {f}")
        snap = json.load(open(os.path.join(docs_dir(), "snapshot.json"),
                              encoding="utf-8"))
        self.assertEqual(snap["totals"]["tickets"], out1["created"])
        self.assertIsNotNone(snap["latest_recap"])

        # siklus 2 — anti-repetisi tema
        out2 = orch.cycle()
        self.assertGreaterEqual(out2["created"], 1)
        snap2 = json.load(open(os.path.join(docs_dir(), "snapshot.json"),
                               encoding="utf-8"))
        self.assertGreaterEqual(snap2["totals"]["tickets"], out1["created"])

        # pastikan galeri PNG valid
        from PIL import Image
        n_png = 0
        for root, _, files in os.walk(gallery_dir()):
            for fn in files:
                if fn.endswith(".png"):
                    p = os.path.join(root, fn)
                    im = Image.open(p)
                    self.assertEqual(im.size[0], 1080)
                    n_png += 1
        self.assertGreaterEqual(n_png, 3)

        # ledger terisi & urut
        entries = self.ledger.entries(limit=100)
        self.assertGreaterEqual(len(entries), 10)
        kinds = [e["action"] for e in entries]
        self.assertIn("cycle.start", kinds)
        self.assertIn("cycle.end", kinds)

        # semua tiket dievaluasi
        for t in self.state.all_tickets():
            self.assertIn(t.status, (models.STATUS_EVALUATED,
                                     models.STATUS_FAILED))
            if t.status == models.STATUS_EVALUATED:
                self.assertGreater(t.score, 0)

        # rekap punya usulan
        r = self.state.latest_recap()
        self.assertTrue(r.proposals)


class TestSnapshotIntegrity(_DirCase):
    def test_manifest_and_snapshot_fields(self):
        self.policy = Policy()
        self.state = StateDB()
        self.ledger = Ledger()
        self.rbac = RBAC(self.policy)
        orch = Orchestrator(self.policy, self.state, self.ledger,
                            self.rbac)
        orch.cycle(lines=["kartu_kutipan"])
        m = json.load(open(os.path.join(docs_dir(), "manifest.json"),
                           encoding="utf-8"))
        it = m["items"][0]
        for k in ("ticket", "title", "line", "image", "published_at",
                  "files"):
            self.assertIn(k, it)
        self.assertTrue(it["image"].endswith(".png"))
        self.assertFalse(os.path.isabs(it["image"]))  # relatif untuk Pages
        self.assertTrue(os.path.exists(os.path.join(docs_dir(), it["image"])))
        snap = json.load(open(os.path.join(docs_dir(), "snapshot.json"),
                              encoding="utf-8"))
        for k in ("generated_at", "policy_mode", "totals",
                  "by_line", "latest_recap", "recent_ledger",
                  "recent_events"):
            self.assertIn(k, snap)


if __name__ == "__main__":
    unittest.main(verbosity=2)
