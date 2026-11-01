"""
typographie.py : règles typographiques des textes produits par le dépôt
============================================================================

Aucun tiret cadratin dans ce que le dépôt publie ou génère : il est remplacé par une
virgule. ``sans_cadratin`` s'applique aux textes venus d'ailleurs (articles de presse, fiches
société, réponses d'un modèle) ; les textes écrits dans le dépôt n'en contiennent pas, ce que
vérifie ``tests/test_typographie.py``.
"""

from __future__ import annotations

import re

CADRATIN = "\u2014"
_MOTIF = re.compile(r"\s*" + CADRATIN + r"\s*")


def sans_cadratin(texte):
    """Texte sans tiret cadratin (remplacé par une virgule) ; une valeur non textuelle est rendue telle quelle."""
    if not isinstance(texte, str) or CADRATIN not in texte:
        return texte
    return _MOTIF.sub(", ", texte).strip(", ") if texte.strip() != CADRATIN else "n.d."
