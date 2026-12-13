"""Resep bawaan yang didaftarkan otomatis."""

from .quote_card import QuoteCardRecipe
from .design_template import DesignTemplateRecipe
from . import register

register(QuoteCardRecipe())
register(DesignTemplateRecipe())
