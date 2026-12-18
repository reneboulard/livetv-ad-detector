"""Cadre commun des scripts d'analyse qui jugent un dossier de code donné
(cv.py, cv_detail.py, confiance.py).

- Données (mesures, verites, profils, pubs, gabarits…) : celles de
  l'installation où se trouve ce script, c'est-à-dire le réglage « donnees »
  de SON config.json (ou de DETECTEUR_DONNEES), sinon son dossier. Jamais
  celles que trouverait le code jugé : une copie de travail n'a pas de données.
- Repères : ceux du code jugé s'il a son propre dossier reperes\ (copie de
  travail de l'assistant, dossier de développement), sinon ceux des données.

Avant le 2026-12-11, ces scripts prenaient mesures\, verites\ et profils\ à
côté d'eux-mêmes : sur une installation dont les données sont ailleurs
(installation sous Linux, Docker), ils ne trouvaient aucune révision et ne disaient rien.
"""
import os
import sys

INSTALLATION = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def donnees_installation():
    """Dossier des données de l'installation de ce script."""
    sys.path.insert(0, INSTALLATION)
    try:
        import reglages
        base = os.path.abspath(reglages.donnees())
    finally:
        sys.path.remove(INSTALLATION)
        sys.modules.pop("reglages", None)       # le code jugé importera le sien
    return base


def charger(code):
    """Importe detect et matin depuis le dossier `code`, réglés sur les données
    de l'installation. Rend (detect, matin, dossier des données)."""
    code = os.path.abspath(code)
    base = donnees_installation()
    # Prime sur le config.json du code jugé (une copie de travail en reprend un).
    os.environ["DETECTEUR_DONNEES"] = base
    sys.path.insert(0, code)
    import detect
    import matin
    matin.MES = os.path.join(base, "mesures")
    matin.VER = os.path.join(base, "verites")
    matin.PROF = os.path.join(base, "profils")
    propres = os.path.join(code, "reperes")
    detect.REPERES_DIR = propres if os.path.isdir(propres) else os.path.join(base, "reperes")
    return detect, matin, base


def exiger_revisions(n, base):
    """Arrêt en erreur quand aucune révision n'est trouvée : un résultat vide
    ne doit jamais passer pour « aucun recul »."""
    if n:
        return
    print(f"ERREUR : aucune révision validée trouvée (verites et mesures de {base}). "
          "Rien n'a été jugé.", file=sys.stderr)
    sys.exit(3)
