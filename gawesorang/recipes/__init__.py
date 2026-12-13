"""Registri resep lini produksi (plug-in)."""

from typing import Dict, List

from .base import LineRecipe  # noqa: F401 — re-export untuk kenyamanan

REGISTRY: Dict[str, LineRecipe] = {}


def register(recipe: LineRecipe) -> None:
    REGISTRY[recipe.id] = recipe


def reset() -> None:
    """Khusus pengujian: kosongkan registri."""
    REGISTRY.clear()


def get(line: str) -> LineRecipe:
    r = REGISTRY.get(line)
    if r is None:
        raise KeyError(
            f"resep lini '{line}' belum terdaftar; daftar: {list(REGISTRY)}")
    return r


def all_ids() -> List[str]:
    return list(REGISTRY.keys())
