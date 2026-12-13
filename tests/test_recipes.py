"""Uji Fase 3: resep lini kartu_kutipan & template_desain."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gawesorang import models
from gawesorang.recipes import register, reset, get
from gawesorang.recipes.builtin import QuoteCardRecipe, DesignTemplateRecipe  # noqa


def _png_ok(path: str) -> tuple:
    from PIL import Image
    im = Image.open(path).convert("L")
    h = im.histogram()
    nonwhite = 1 - h[255] / sum(h)
    return im.size, nonwhite


class TestQuoteCard(unittest.TestCase):
    def setUp(self):
        reset()
        from gawesorang.recipes import register as reg
        reg(QuoteCardRecipe())
        self.r = get("kartu_kutipan")

    def tearDown(self):
        reset()

    def test_normalize_valid_and_invalid(self):
        ok = {"theme": "disiplin", "quote": "Rajin pangkal pandai",
              "title": "Ujian", "keywords": ["disiplin"],
              "palette": {"bg": "#1a1033", "fg": "#f5e7c8", "accent": "#d4af37"}}
        b = self.r.normalize_item(ok, "T1", "kartu_kutipan")
        self.assertIsNotNone(b)
        self.assertEqual(b.theme, "disiplin")
        bad = {"theme": "", "quote": "x"}
        self.assertIsNone(self.r.normalize_item(bad, "T2", "kartu_kutipan"))
        longq = {"theme": "x", "quote": "y" * 200}
        self.assertIsNone(self.r.normalize_item(longq, "T3", "kartu_kutipan"))

    def test_render_real_png(self):
        b = self.r.normalize_item(
            self.r.offline_items(1)[0], "TK1", "kartu_kutipan")
        with tempfile.TemporaryDirectory() as d:
            files = self.r.render(b, d)
            kinds = {f["kind"] for f in files}
            self.assertIn("png", kinds)
            self.assertIn("svg", kinds)
            png = next(f["path"] for f in files if f["kind"] == "png")
            (w, h), nonwhite = _png_ok(png)
            self.assertEqual((w, h), (1080, 1350))
            self.assertGreater(nonwhite, 0.3)   # bukan kosong
            with open(next(f["path"] for f in files if f["kind"] == "svg"),
                      encoding="utf-8") as fh:
                svg = fh.read()
            self.assertIn("GAWESORANG", svg)


class TestDesignTemplate(unittest.TestCase):
    def setUp(self):
        reset()
        from gawesorang.recipes import register as reg
        reg(DesignTemplateRecipe())
        self.r = get("template_desain")

    def tearDown(self):
        reset()

    def test_normalize(self):
        item = {"theme": "promo", "headline": "POTONGAN 40%",
                "sub": "Akhir pekan ini", "purpose": "promo",
                "keywords": ["promo"], "grid": "diagonal",
                "palette": {"bg": "#0d1b4c", "fg": "#e8d9a8",
                            "accent": "#c9a227"}}
        b = self.r.normalize_item(item, "TD1", "template_desain")
        self.assertIsNotNone(b)
        self.assertEqual(b.extra["grid"], "diagonal")
        grid_bad = dict(item, grid="aneh")
        b2 = self.r.normalize_item(grid_bad, "TD2", "template_desain")
        self.assertEqual(b2.extra["grid"], "blok")  # fallback
        no_head = {"theme": "promo", "headline": ""}
        self.assertIsNone(self.r.normalize_item(no_head, "TD3", "template_desain"))

    def test_render_multi_variant(self):
        b = self.r.normalize_item(
            self.r.offline_items(1)[0], "TDX", "template_desain")
        with tempfile.TemporaryDirectory() as d:
            files = self.r.render(b, d)
            pngs = [f for f in files if f["kind"] == "png"]
            self.assertEqual(len(pngs), 5)  # 3 feed + 2 story
            for f in pngs:
                size, nonwhite = _png_ok(f["path"])
                self.assertGreater(nonwhite, 0.3)
                self.assertIn(size, [(1080, 1080), (1080, 1920)])
            story = [f for f in pngs if "story" in f["path"]]
            self.assertEqual(len(story), 2)


class TestRegistry(unittest.TestCase):
    def test_get_unknown_raises(self):
        reset()
        try:
            with self.assertRaises(KeyError):
                get("tidak_ada")
        finally:
            from gawesorang.recipes import register as reg
            reg(QuoteCardRecipe())
            reg(DesignTemplateRecipe())


if __name__ == "__main__":
    unittest.main(verbosity=2)
