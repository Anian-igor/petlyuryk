"""Детектор мови uk/ru."""

from petlyuryk.lang.backends import LinguaScorer, RuScorer, StaticScorer, default_scorer
from petlyuryk.lang.detector import Detection, Detector, DetectorConfig, TokenInfo, label_token, tokenize
from petlyuryk.lang.lexicon import Lexicon

__all__ = [
    "Detection",
    "Detector",
    "DetectorConfig",
    "Lexicon",
    "LinguaScorer",
    "RuScorer",
    "StaticScorer",
    "TokenInfo",
    "default_scorer",
    "label_token",
    "tokenize",
]
