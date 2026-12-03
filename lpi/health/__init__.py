"""Deterministic consumer food-label health analysis and alternatives engine."""

from lpi.health.additives import decode_additive, decode_additives, search_additives
from lpi.health.alternatives import find_healthier_alternatives
from lpi.health.ingredients_parser import parse_ingredients_insights
from lpi.health.scorer import infer_consumer_category, score_product

__all__ = [
    "decode_additive",
    "decode_additives",
    "find_healthier_alternatives",
    "infer_consumer_category",
    "parse_ingredients_insights",
    "score_product",
    "search_additives",
]
