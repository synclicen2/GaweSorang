"""GaweSorang — pabrik konten otonom.

Admin -> Orkestrator (manajer) -> worker per tahap
(Pre-Produksi, Produksi, Publikasi, Evaluasi), dengan
lingkaran umpan balik keputusan berbasis rekap evaluasi.
"""

__version__ = "0.1.0"


def _register_builtin_lines() -> None:
    """Daftarkan resep lini bawaan saat paket dimuat."""
    from .recipes import register, REGISTRY
    if "kartu_kutipan" not in REGISTRY:
        from .recipes.quote_card import QuoteCardRecipe
        register(QuoteCardRecipe())
    if "template_desain" not in REGISTRY:
        from .recipes.design_template import DesignTemplateRecipe
        register(DesignTemplateRecipe())


_register_builtin_lines()
