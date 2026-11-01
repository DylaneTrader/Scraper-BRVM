"""
Tests de Scraper BRVM : scrapers, lecteurs de données, modules quant et skills.

    python -m pytest tests -q

Les données de marché (``data/actions``…) sont celles du dépôt ; aucun test ne les modifie.
"""

from __future__ import annotations

import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))
