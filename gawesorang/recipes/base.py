"""Kontrak dasar resep lini produksi.

Satu lini konten = satu resep: cara membuat brief, cara render
artefak, dan ringkasan publikasi. Orkestrator tidak peduli isi
resepnya — dia hanya memindahkan tiket antar tahap.
"""

from typing import Dict, List, Optional

from .. import models


class LineRecipe:
    """Kontrak yang harus dipenuhi tiap lini konten."""

    id = "generic"
    label = "Lini Umum"

    # -- pre-produksi --
    def prompt_hint(self, n: int) -> str:
        """Instruksi untuk AI: hasilkan n item brief."""
        raise NotImplementedError

    def offline_items(self, n: int) -> List[Dict]:
        """Brief cadangan tanpa jaringan."""
        raise NotImplementedError

    def normalize_item(self, item: Dict, ticket: str,
                       line: str) -> Optional[models.Brief]:
        """Validasi hasil AI menjadi Brief; None jika tidak layak."""
        raise NotImplementedError

    # -- produksi --
    def render(self, brief: models.Brief,
               outdir: str) -> List[Dict[str, str]]:
        """Tulis berkas artefak ke outdir; kembalikan daftar berkas."""
        raise NotImplementedError

    # -- publikasi --
    def summary(self, brief: models.Brief,
                artifact: models.Artifact) -> Dict:
        """Entri ringkas untuk manifest galeri."""
        raise NotImplementedError
