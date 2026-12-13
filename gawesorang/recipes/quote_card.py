"""Lini 1: kartu kutipan (quote card) 1080x1350.

AI menyusun tema+kutipan; render SVG (cairosvg) -> PNG.
"""

import os
from typing import Dict, List, Optional

from .. import models
from .base import LineRecipe
from .design_utils import PALETTES, FONTS, wrap_text, esc


class QuoteCardRecipe(LineRecipe):
    id = "kartu_kutipan"
    label = "Kartu Kutipan"

    def prompt_hint(self, n: int) -> str:
        return (
            f"Hasilkan {n} item kartu kutipan motivasi berbahasa "
            "Indonesia yang orisinal. Skema JSON per item: "
            '{"title": "...", "theme": "kata kunci tema", '
            '"quote": "kutipan max 140 karakter", '
            '"keywords": ["..."], "author_penulis": "nama tokoh", '
            '"palette": {"bg": "#hex", "fg": "#hex", "accent": "#hex"}, '
            '"layout": "klasik|modern|tumpuk"}. '
            "Kutipan harus karya bebas ciptaan sendiri (bukan kutipan "
            "berhak cipta pihak lain).")

    def offline_items(self, n: int) -> List[Dict]:
        from ..ai import _OFFLINE_TOPICS
        import random
        k = min(n, len(_OFFLINE_TOPICS))
        out = []
        for theme, quote in random.sample(_OFFLINE_TOPICS, k=k):
            pal = dict(random.choice(PALETTES))
            out.append({
                "title": f"Kartu Kutipan: {theme.title()}",
                "theme": theme,
                "quote": quote,
                "author_penulis": "GaweSorang",
                "keywords": [theme, "kutipan", "motivasi"],
                "palette": pal,
                "layout": random.choice(["klasik", "modern", "tumpuk"]),
            })
        return out

    def normalize_item(self, item: Dict, ticket: str,
                       line: str) -> Optional[models.Brief]:
        theme = str(item.get("theme", "")).strip().lower()
        quote = str(item.get("quote", "")).strip()
        title = str(item.get("title", "")).strip()
        if not theme or not quote or len(quote) > 160:
            return None
        pal = item.get("palette") or {}
        bg = str(pal.get("bg", "")) or PALETTES[0]["bg"]
        fg = str(pal.get("fg", "")) or PALETTES[0]["fg"]
        accent = str(pal.get("accent", "")) or PALETTES[0]["accent"]
        layout = str(item.get("layout", "modern")).lower()
        if layout not in ("klasik", "modern", "tumpuk"):
            layout = "modern"
        return models.Brief(
            ticket=ticket, line=line,
            title=title or f"Kartu {theme.title()}",
            theme=theme, keywords=[str(k) for k in item.get("keywords", [])][:6],
            palette={"bg": bg, "fg": fg, "accent": accent},
            recipe="quote_card_v1",
            extra={"quote": quote,
                    "author": str(item.get("author_penulis", "GaweSorang")),
                    "layout": layout})

    def render(self, brief: models.Brief, outdir: str) -> List[Dict[str, str]]:
        import cairosvg
        pal = brief.palette
        layout = brief.extra.get("layout", "modern")
        quote = brief.extra.get("quote", "")
        author = brief.extra.get("author", "GaweSorang")
        font = FONTS[0][1] if layout == "klasik" else FONTS[1][1]

        lines = wrap_text(quote, 30 if layout != "tumpuk" else 22).split("\n")
        n = len(lines)
        if layout == "tumpuk":
            body_y0, lh = 460, 74
        else:
            body_y0, lh = 520, 68
        tspans = "".join(
            f'<tspan x="90" dy="{0 if i == 0 else lh}">{esc(l)}</tspan>'
            for i, l in enumerate(lines))
        quote_size = 54 if layout == "klasik" else 58

        svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="1350">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="{esc(pal.get("bg", "#1a1033"))}"/>
      <stop offset="1" stop-color="#0d1b4c"/>
    </linearGradient>
    <filter id="soft"><feGaussianBlur stdDeviation="18"/></filter>
  </defs>
  <rect width="1080" height="1350" fill="url(#bg)"/>
  <circle cx="850" cy="220" r="190" fill="{esc(pal.get("accent", "#d4af37"))}" opacity="0.22" filter="url(#soft)"/>
  <circle cx="180" cy="1150" r="240" fill="#8a5cf6" opacity="0.25" filter="url(#soft)"/>
  <rect x="70" y="150" width="120" height="8" fill="{esc(pal.get("accent", "#d4af37"))}"/>
  <text x="70" y="120" font-family="{esc(font)}" font-size="34"
        fill="{esc(pal.get("accent", "#d4af37"))}" letter-spacing="6">GAWESORANG</text>
  <text x="70" y="245" font-family="{esc(font)}" font-size="30"
        fill="{esc(pal.get("fg", "#f5e7c8"))}" opacity="0.85" letter-spacing="2">KARTU KUTIPAN</text>
  <text x="70" y="{body_y0 - 40}" font-family="{esc(font)}" font-size="120"
        fill="{esc(pal.get("accent", "#d4af37"))}">“</text>
  <text x="90" y="{body_y0}" font-family="{esc(font)}" font-size="{quote_size}"
        fill="{esc(pal.get("fg", "#f5e7c8"))}" line-height="1.5">{tspans}</text>
  <rect x="70" y="{body_y0 + lh * n + 40}" width="540" height="3"
        fill="{esc(pal.get("accent", "#d4af37"))}" opacity="0.8"/>
  <text x="70" y="{body_y0 + lh * n + 110}" font-family="{esc(font)}"
        font-size="36" fill="{esc(pal.get("accent", "#d4af37"))}">— {esc(author)}</text>
  <text x="70" y="1290" font-family="{esc(font)}" font-size="26"
        fill="{esc(pal.get("fg", "#f5e7c8"))}" opacity="0.6">#{esc(brief.theme)} · pabrik konten otonom</text>
</svg>"""
        base = os.path.join(outdir, brief.ticket)
        svg_path = base + ".svg"
        png_path = base + ".png"
        with open(svg_path, "w", encoding="utf-8") as f:
            f.write(svg)
        cairosvg.svg2png(url=svg_path, write_to=png_path,
                         output_width=1080, output_height=1350)
        return [{"path": png_path, "kind": "png"},
                {"path": svg_path, "kind": "svg"}]

    def summary(self, brief: models.Brief, artifact: models.Artifact) -> Dict:
        png = next((f["path"] for f in artifact.files if f["kind"] == "png"),
                   "")
        return {
            "line": self.id, "label": self.label,
            "title": brief.title, "theme": brief.theme,
            "quote": brief.extra.get("quote", ""),
            "author": brief.extra.get("author", ""),
            "image": png,
            "url": "",
        }
