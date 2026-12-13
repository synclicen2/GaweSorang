"""Struktur data inti yang mengalir antar tahap.

Mata uang antar tahap (content-agnostic):
  Pre-Produksi  -> BRIEF      (spesifikasi apa yang harus dibuat)
  Produksi      -> ARTEFAK   (file jadi: PNG/SVG, dsb.)
  Publikasi     -> REKAMAN   (tersebar ke mana, URL)
  Evaluasi      -> REKAP     (performa + usulan langkah)
"""

from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional


# ---- Status tiket di sepanjang pipeline ----
STATUS_PLANNED = "planned"      # baru direncanakan orkestrator
STATUS_BRIEFED = "briefed"      # naskah/brief sudah jadi
STATUS_PRODUCED = "produced"    # artefak sudah dirender
STATUS_PUBLISHED = "published"  # sudah tersebar (Pages)
STATUS_EVALUATED = "evaluated"  # sudah diukur
STATUS_FAILED = "failed"        # gagal di tahap mana pun

ALL_STATUSES = [
    STATUS_PLANNED, STATUS_BRIEFED, STATUS_PRODUCED,
    STATUS_PUBLISHED, STATUS_EVALUATED, STATUS_FAILED,
]


def _now() -> str:
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Brief:
    """Keluaran worker Pre-Produksi: spesifikasi pembuatan konten."""
    ticket: str
    line: str                     # id lini produksi (mis. kartu_kutipan)
    title: str                    # judul konten
    theme: str                    # tema/pesan utama
    keywords: List[str] = field(default_factory=list)
    palette: Dict[str, str] = field(default_factory=dict)  # bg/fg/accent
    target: str = "gallery"       # tujuan publikasi
    recipe: str = ""              # resep produksi yang dipilih
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Brief":
        return cls(
            ticket=d["ticket"], line=d["line"], title=d.get("title", ""),
            theme=d.get("theme", ""), keywords=d.get("keywords", []),
            palette=d.get("palette", {}), target=d.get("target", "gallery"),
            recipe=d.get("recipe", ""), extra=d.get("extra", {}))


@dataclass
class Artifact:
    """Keluaran worker Produksi: artefak jadi beserta berkasnya."""
    ticket: str
    line: str
    files: List[Dict[str, str]] = field(default_factory=list)
    # [{"path": "docs/gallery/x/kartu.png", "kind": "png"}, ...]
    meta: Dict[str, Any] = field(default_factory=dict)
    produced_at: str = field(default_factory=_now)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Artifact":
        return cls(ticket=d["ticket"], line=d["line"],
                   files=d.get("files", []), meta=d.get("meta", {}),
                   produced_at=d.get("produced_at", _now()))


@dataclass
class Publication:
    """Keluaran worker Publikasi: rekaman penyebaran."""
    ticket: str
    line: str
    url: str = ""
    channels: List[str] = field(default_factory=list)
    published_at: str = field(default_factory=_now)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Publication":
        return cls(ticket=d["ticket"], line=d["line"], url=d.get("url", ""),
                   channels=d.get("channels", []),
                   published_at=d.get("published_at", _now()))


@dataclass
class Recap:
    """Keluaran worker Evaluasi: rekap performa + usulan keputusan."""
    id: str
    at: str = field(default_factory=_now)
    horizon_h: int = 12           # jendela evaluasi (jam)
    totals: Dict[str, Any] = field(default_factory=dict)
    per_line: Dict[str, Any] = field(default_factory=dict)
    insights: List[str] = field(default_factory=list)
    proposals: List[str] = field(default_factory=list)  # usulan langkah

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Recap":
        return cls(id=d["id"], at=d.get("at", _now()),
                   horizon_h=d.get("horizon_h", 12),
                   totals=d.get("totals", {}), per_line=d.get("per_line", {}),
                   insights=d.get("insights", []),
                   proposals=d.get("proposals", []))


@dataclass
class Ticket:
    """Tiket pekerjaan yang berpindah tahap; dimiliki orkestrator."""
    id: str
    line: str
    status: str = STATUS_PLANNED
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    brief: Optional[Dict[str, Any]] = None
    artifact: Optional[Dict[str, Any]] = None
    publication: Optional[Dict[str, Any]] = None
    score: float = 0.0            # skor evaluasi (0-100)
    note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Ticket":
        return cls(id=d["id"], line=d["line"], status=d.get("status", STATUS_PLANNED),
                   created_at=d.get("created_at", _now()),
                   updated_at=d.get("updated_at", _now()),
                   brief=d.get("brief"), artifact=d.get("artifact"),
                   publication=d.get("publication"), score=d.get("score", 0.0),
                   note=d.get("note", ""))
