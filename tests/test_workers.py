"""Uji Fase 2: AI offline + 4 worker (jalur tanpa jaringan)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gawesorang import models
from gawesorang.ai import AIClient, offline_brief, offline_recap_proposals
from gawesorang.config import Policy
from gawesorang.ledger import Ledger
from gawesorang.rbac import RBAC
from gawesorang.state import StateDB
from gawesorang.workers import (
    PreProductionWorker, ProductionWorker,
    PublicationWorker, EvaluationWorker)
from gawesorang.recipes import register, reset
from gawesorang.recipes.base import LineRecipe

class DummyRecipe(LineRecipe):
    """Resep uji: brief -> berkas teks dummy."""
    id = "dummy"
    label = "Lini Uji"

    def prompt_hint(self, n):
        return f"buat {n} item dummy"

    def offline_items(self, n):
        from gawesorang.ai import offline_brief
        return offline_brief("dummy", n)["items"]

    def normalize_item(self, item, ticket, line):
        if not item.get("theme"):
            return None
        return models.Brief(
            ticket=ticket, line=line, title=item.get("title", "uji"),
            theme=item["theme"], keywords=item.get("keywords", []),
            palette=item.get("palette", {}),
            extra={"quote": item.get("quote", "")})

    def render(self, brief, outdir):
        p = os.path.join(outdir, f"{brief.ticket}.txt")
        with open(p, "w", encoding="utf-8") as f:
            f.write(brief.extra.get("quote", "uji"))
        return [{"path": p, "kind": "txt"}]

    def summary(self, brief, artifact):
        return {"title": brief.title, "line": brief.line,
                "url": artifact.files[0]["path"]}


class WorkerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        register(DummyRecipe())
        self.policy = Policy()
        self.state = StateDB(path=os.path.join(self.tmp.name, "state.db"))
        self.ledger = Ledger(path=os.path.join(self.tmp.name, "ledger.jsonl"))
        self.rbac = RBAC(self.policy)
        # gallery dir dipakai worker produksi via config.gallery_dir();
        # kita biarkan default repo docs/gallery — dibersihkan di tearDown

    def tearDown(self):
        reset()
        self.state.close()
        self.tmp.cleanup()
        from gawesorang.config import gallery_dir
        import shutil
        g = os.path.join(gallery_dir(), "dummy")
        if os.path.isdir(g):
            shutil.rmtree(g, ignore_errors=True)
        m = os.path.join(gallery_dir(), os.pardir, "manifest.json")
        mf = os.path.join(os.path.dirname(gallery_dir()), "manifest.json")
        if os.path.exists(mf) and os.path.basename(mf) == "manifest.json":
            try:
                os.remove(mf)
            except OSError:
                pass


class TestAIClientOffline(WorkerCase):
    def test_no_token_offline(self):
        import os
        old = os.environ.pop("GITHUB_TOKEN", None)
        try:
            ai = AIClient(self.policy)
            self.assertEqual(ai.complete([{"role": "user", "content": "x"}]),
                             None)
            out = ai.ask_json(
                "buat item",
                lambda: offline_brief("dummy", 1))
            self.assertIn("items", out)
            self.assertGreaterEqual(len(out["items"]), 1)
        finally:
            if old is not None:
                os.environ["GITHUB_TOKEN"] = old

    def test_stub_textplain_falls_back(self):
        """Endpoint menjawab teks polos 'OK' (bukan JSON chat):
        complete() harus None dan ask_json jatuh ke offline."""
        import threading
        from http.server import HTTPServer, BaseHTTPRequestHandler
        import os

        class Stub(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                body = b"OK\r\n"          # teks polos, bukan JSON
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        srv = HTTPServer(("127.0.0.1", 0), Stub)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        old_tok = os.environ.get("GITHUB_TOKEN")
        os.environ["GITHUB_TOKEN"] = "stub-token"
        old_base = self.policy.data["ai"].get("base_url")
        try:
            self.policy.data["ai"]["base_url"] = f"http://127.0.0.1:{port}"
            ai = AIClient(self.policy)
            self.assertEqual(
                ai.complete([{"role": "user", "content": "tes"}]), None)
            out = ai.ask_json("buat item",
                              lambda: offline_brief("dummy", 1))
            self.assertIn("items", out)  # fallback offline aktif
        finally:
            srv.shutdown()
            if old_tok is not None:
                os.environ["GITHUB_TOKEN"] = old_tok
            else:
                os.environ.pop("GITHUB_TOKEN", None)
            if old_base:
                self.policy.data["ai"]["base_url"] = old_base


class TestPreProduction(WorkerCase):
    def test_offline_brief_flow(self):
        import os
        old = os.environ.pop("GITHUB_TOKEN", None)
        try:
            w = PreProductionWorker(self.policy, self.state,
                                     self.ledger, self.rbac)
            ts = w.run("dummy", n=2, avoid_themes=["disiplin"])
            self.assertGreaterEqual(len(ts), 1)
            for t in ts:
                self.assertEqual(t.status, models.STATUS_BRIEFED)
                got = self.state.get_ticket(t.id)
                self.assertIsNotNone(got.brief)
                self.assertNotEqual(
                    (got.brief or {}).get("theme", "").lower(), "disiplin")
        finally:
            if old is not None:
                os.environ["GITHUB_TOKEN"] = old


class TestFullPipeline(WorkerCase):
    def test_through_evaluasi(self):
        import os
        old = os.environ.pop("GITHUB_TOKEN", None)
        try:
            wp = PreProductionWorker(self.policy, self.state, self.ledger, self.rbac)
            wprod = ProductionWorker(self.policy, self.state, self.ledger, self.rbac)
            wpub = PublicationWorker(self.policy, self.state, self.ledger, self.rbac)
            wev = EvaluationWorker(self.policy, self.state, self.ledger, self.rbac)
            ts = wp.run("dummy", n=1)
            self.assertTrue(ts)
            t = ts[0]
            t = self.state.get_ticket(t.id)
            art = wprod.run(t)
            self.assertIsNotNone(art)
            self.assertTrue(art.files[0]["path"].endswith(".txt"))
            t = self.state.get_ticket(t.id)
            pub = wpub.run(t)
            self.assertIsNotNone(pub)
            self.assertIn("gallery", pub.channels)
            t = self.state.get_ticket(t.id)
            self.assertEqual(t.status, models.STATUS_PUBLISHED)
            r = wev.run()
            self.assertIsNotNone(r)
            self.assertTrue(r.proposals)
            t = self.state.get_ticket(t.id)
            self.assertEqual(t.status, models.STATUS_EVALUATED)
            self.assertGreater(t.score, 0)
        finally:
            if old is not None:
                os.environ["GITHUB_TOKEN"] = old


class TestOfflineRecapProps(unittest.TestCase):
    def test_rules(self):
        out = offline_recap_proposals(
            {"published_24h": 0, "failed_24h": 0}, {})
        self.assertTrue(out["proposals"])
        out2 = offline_recap_proposals(
            {"published_24h": 3, "failed_24h": 5}, {})
        self.assertTrue(any("kegagalan" in p.lower()
                            for p in out2["proposals"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
