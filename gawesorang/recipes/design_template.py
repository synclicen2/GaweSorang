"""Lini 2: template desain media sosial.

Satu brief -> banyak varian (komposisi grid + warna):
  - feed IG 1080x1080 (3 varian)
  - story 1080x1920 (2 varian)
PNG + SVG (SVG = sumber yang bisa diedit pengguna).
"""

import os
from typing import Dict, List, Optional

from .. import models
from .base import LineRecipe
from .design_utils import PALETTES, FONTS, wrap_text, esc


class DesignTemplateRecipe(LineRecipe):
    id = "template_desain"
    label = "Template Desain"

    def prompt_hint(self, n: int) -> str:
        return (
            f"Hasilkan {n} konsep template desain media sosial untuk "
            "kebutuhan umum (pengumuman acara, promo, tips). Skema JSON "
            "per item: "
            '{"title": "...", "theme": "kata kunci", "purpose": "pengumuman|promo|tips", '
            '"headline": "max 32 karakter", "sub": "max 60 karakter", '
            '"keywords": ["..."], "palette": {"bg":"#hex","fg":"#hex","accent":"#hex"}, '
            '"grid": "blok|diagonal|kartu"}. Konten harus generik (tanpa merek).')

    def offline_items(self, n: int) -> List[Dict]:
        base = [
            {"theme": "pengumuman", "purpose": "pengumuman",
             "headline": "SABTU · 19.00 WIB",
             "sub": "Sesi belajar bersama terbuka untuk umum"},
            {"theme": "promo", "purpose": "promo",
             "headline": "POTONGAN 40%",
             "sub": "Berlaku akhir pekan ini saja"},
            {"theme": "tips", "purpose": "tips",
             "headline": "3 LANGKAH CEPAT",
             "sub": "Cara memulai tanpa berpikir rumit"},
        ]
        import random
        out = []
        for i in range(n):
            b = random.choice(base)
            pal = dict(random.choice(PALETTES))
            out.append({
                "title": f"Template {b['purpose'].title()} #{i+1}",
                "theme": b["theme"], "purpose": b["purpose"],
                "headline": b["headline"], "sub": b["sub"],
                "keywords": [b["theme"], "template", "desain"],
                "palette": pal,
                "grid": random.choice(["blok", "diagonal", "kartu"]),
            })
        return out

    def normalize_item(self, item: Dict, ticket: str,
                       line: str) -> Optional[models.Brief]:
        theme = str(item.get("theme", "")).strip().lower()
        headline = str(item.get("headline", "")).strip()
        if not theme or not headline or len(headline) > 40:
            return None
        pal = item.get("palette") or {}
        bg = str(pal.get("bg", "")) or PALETTES[0]["bg"]
        fg = str(pal.get("fg", "")) or PALETTES[0]["fg"]
        accent = str(pal.get("accent", "")) or PALETTES[0]["accent"]
        grid = str(item.get("grid", "blok")).lower()
        if grid not in ("blok", "diagonal", "kartu"):
            grid = "blok"
        purpose = str(item.get("purpose", "pengumuman")).lower()
        return models.Brief(
            ticket=ticket, line=line,
            title=str(item.get("title", "")) or f"Template {theme}",
            theme=theme,
            keywords=[str(k) for k in item.get("keywords", [])][:6],
            palette={"bg": bg, "fg": fg, "accent": accent},
            recipe="design_template_v1",
            extra={"headline": headline,
                    "sub": str(item.get("sub", ""))[:80],
                    "purpose": purpose, "grid": grid})

    def render(self, brief: models.Brief, outdir: str) -> List[Dict[str, str]]:
        import cairosvg
        files: List[Dict[str, str]] = []
        pal = brief.palette
        grid = brief.extra.get("grid", "blok")
        headline = brief.extra.get("headline", "")
        sub = brief.extra.get("sub", "")

        # ---- feed 1080x1080, 3 varian warna ----
        for vi, vp in enumerate(PALETTES):
            svg = self._feed_svg(pal=vp, brief=brief, variant=vi,
                                 headline=headline, sub=sub, grid=grid)
            base = os.path.join(outdir, f"{brief.ticket}-feed{vi}")
            self._write(svg, base)
            files += [{"path": base + ".png", "kind": "png"},
                      {"path": base + ".svg", "kind": "svg"}]

        # ---- story 1080x1920, 2 varian ----
        for vi in (0, 1):
            svg = self._story_svg(pal=PALETTES[vi], brief=brief, variant=vi,
                                  headline=headline, sub=sub, grid=grid)
            base = os.path.join(outdir, f"{brief.ticket}-story{vi}")
            self._write(svg, base)
            files += [{"path": base + ".png", "kind": "png"},
                      {"path": base + ".svg", "kind": "svg"}]
        return files

    def _write(self, svg: str, base: str) -> None:
        import cairosvg
        with open(base + ".svg", "w", encoding="utf-8") as f:
            f.write(svg)
        w = 1080
        h = 1080 if "feed" in os.path.basename(base) else 1920
        cairosvg.svg2png(url=base + ".svg", write_to=base + ".png",
                         output_width=w, output_height=h)

    # ---------- komposer SVG ----------
    def _feed_svg(self, pal, brief, variant, headline, sub, grid) -> str:
        font = FONTS[1][1]
        hl = wrap_text(headline, 16).split("\n")
        tspans = "".join(
            f'<tspan x="90" dy="{0 if i == 0 else 92}">{esc(l)}</tspan>'
            for i, l in enumerate(hl))
        if grid == "diagonal":
            deco = ('<polygon points="0,1080 540,300 1080,1080" '
                    f'fill="{pal["accent"]}" opacity="0.20"/>'
                    '<polygon points="0,1080 540,480 1080,1080" '
                    f'fill="#8a5cf6" opacity="0.25"/>')
        elif grid == "kartu":
            deco = (f'<rect x="70" y="70" width="940" height="940" rx="48" '
                    f'fill="{pal["panel"]}" opacity="0.9"/>'
                    f'<rect x="70" y="70" width="940" height="14" rx="7" '
                    f'fill="{pal["accent"]}"/>')
        else:  # blok
            deco = (f'<rect x="0" y="830" width="1080" height="250" '
                    f'fill="{pal["accent"]}" opacity="0.9"/>'
                    f'<rect x="70" y="760" width="260" height="10" '
                    f'fill="{pal["fg"]}"/>')
        return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="1080">
  <defs>
    <linearGradient id="bg{variant}" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="{pal["bg"]}"/>
      <stop offset="1" stop-color="#0d1b4c"/>
    </linearGradient>
    <filter id="soft"><feGaussianBlur stdDeviation="16"/></filter>
  </defs>
  <rect width="1080" height="1080" fill="url(#bg{variant})"/>
  <circle cx="900" cy="140" r="150" fill="{pal["glow"]}" opacity="0.30" filter="url(#soft)"/>
  {deco}
  <text x="90" y="130" font-family="{esc(font)}" font-size="30" letter-spacing="6"
        fill="{pal["accent"]}">TEMPLATE · {esc(brief.extra.get("purpose","umum").upper())}</text>
  <text x="90" y="330" font-family="{esc(font)}" font-size="86" font-weight="bold"
        fill="{pal["fg"]}">{tspans}</text>
  <text x="90" y="{330 + 92 * len(hl) + 60}" font-family="{esc(font)}" font-size="38"
        fill="{pal["fg"]}" opacity="0.85">{esc(wrap_text(sub, 40).replace(chr(10), " "))}</text>
  <text x="90" y="1000" font-family="{esc(font)}" font-size="26"
        fill="{pal["fg"]}" opacity="0.65">GaweSorang · editable SVG tersedia</text>
</svg>"""

    def _story_svg(self, pal, brief, variant, headline, sub, grid) -> str:
        font = FONTS[0 if variant == 0 else 2][1]
        hl = wrap_text(headline, 14).split("\n")
        tspans = "".join(
            f'<tspan x="90" dy="{0 if i == 0 else 100}">{esc(l)}</tspan>'
            for i, l in enumerate(hl))
        if grid == "kartu":
            deco = (f'<rect x="60" y="620" width="960" height="900" rx="54" '
                    f'fill="{pal["panel"]}" opacity="0.92"/>')
        else:
            deco = (f'<rect x="60" y="620" width="960" height="10" '
                    f'fill="{pal["accent"]}"/>'
                    f'<circle cx="540" cy="380" r="260" fill="{pal["glow"]}" '
                    f'opacity="0.28" filter="url(#soft)"/>')
        return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="1920">
  <defs>
    <linearGradient id="sbg{variant}" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="{pal["bg"]}"/>
      <stop offset="1" stop-color="#0d1b4c"/>
    </linearGradient>
    <filter id="soft"><feGaussianBlur stdDeviation="18"/></filter>
  </defs>
  <rect width="1080" height="1920" fill="url(#sbg{variant})"/>
  {deco}
  <text x="90" y="220" font-family="{esc(font)}" font-size="34" letter-spacing="8"
        fill="{pal["accent"]}">GAWESORANG</text>
  <text x="90" y="840" font-family="{esc(font)}" font-size="96" font-weight="bold"
        fill="{pal["fg"]}">{tspans}</text>
  <text x="90" y="{840 + 100 * len(hl) + 70}" font-family="{esc(font)}" font-size="44"
        fill="{pal["fg"]}" opacity="0.85">{esc(wrap_text(sub, 34).replace(chr(10), " "))}</text>
  <text x="90" y="1840" font-family="{esc(font)}" font-size="28"
        fill="{pal["fg"]}" opacity="0.6">#{esc(brief.theme)} · sumber SVG editable</text>
</svg>"""

    def summary(self, brief: models.Brief, artifact: models.Artifact) -> Dict:
        pngs = [f["path"] for f in artifact.files if f["kind"] == "png"]
        cover = pngs[0] if pngs else ""
        return {
            "line": self.id, "label": self.label,
            "title": brief.title, "theme": brief.theme,
            "purpose": brief.extra.get("purpose", ""),
            "headline": brief.extra.get("headline", ""),
            "sub": brief.extra.get("sub", ""),
            "variants": len(pngs), "image": cover, "url": "",
        }
