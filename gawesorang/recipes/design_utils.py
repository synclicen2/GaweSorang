"""Palet & util bersama untuk lini desain.

Skema warna sistem: purple haze, gold, biru malam.
"""

PALETTES = [
    {"bg": "#1a1033", "panel": "#2a1b4d", "fg": "#f5e7c8",
     "accent": "#d4af37", "glow": "#8a5cf6"},   # purple haze + gold
    {"bg": "#0d1b4c", "panel": "#1220a5", "fg": "#e8d9a8",
     "accent": "#c9a227", "glow": "#5b2a86"},   # biru malam + gold
    {"bg": "#1220a5", "panel": "#1a1033", "fg": "#fff3d6",
     "accent": "#ffd700", "glow": "#7c3aed"},   # biru malam pekat
]

FONTS = [
    ("serif", "Georgia, 'Noto Serif', serif"),
    ("sans", "'Helvetica Neue', 'Noto Sans', sans-serif"),
    ("mono", "'Courier New', monospace"),
]


def wrap_text(text: str, width: int) -> str:
    """Pecah teks jadi beberapa baris tampilan (SVG <tspan>)."""
    words = text.split()
    lines, cur = [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if len(trial) <= width:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return "\n".join(lines)


def esc(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;")
             .replace(">", "&gt;").replace('"', "&quot;"))
