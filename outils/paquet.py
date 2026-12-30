"""Archive du code à distribuer : le code et les fichiers Docker seulement.

Usage : python outils/paquet.py [dossier de sortie]   (défaut : dist/)

Mêmes fichiers que l'image Docker (voir .dockerignore), plus le guide, la note
des licences et les exemples de réglages. Jamais : config.json, acces.json,
données (mesures, verites, profils, reperes, pubs…), sauvegardes .bak,
copies de travail, journal de développement (README.md), CLAUDE.md.
La liste des fichiers mis dans l'archive est affichée ; le contenu est vérifié
(aucun chemin personnel connu, aucun fichier de données).
"""
import datetime
import fnmatch
import glob
import os
import sys
import zipfile

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GARDER = ["LICENSE", "*.py", "requirements.txt", "config.exemple.json", "LICENCES-TIERS.md", "GUIDE.md", "GUIDE.en.md", "CHANGELOG.md", "CHANGELOG.en.md", "ASSISTANT.md", "API.md", "API.en.md",
          "langues/*.json",
          "outil/*.py", "outil/*.vbs", "outil/web/*.html", "outil/web/*.js", "outil/web/*.css", "outil/*.cmd",
          "outils/*.py", "scripts_emby/*", "exemples_scripts/*.py", "installation/*", "docker/Dockerfile", "docker/entree.py",
          "docker/docker-compose.yml", "docker/docker-compose.emby.yml","docker/.env.exemple", ".dockerignore"]
JAMAIS = ["*.bak*", "config.json", "acces.json", "*.npz", "*.VPrj", "*.edl", "*.ts", "*.mp4",
          "docker/.env", "*/__pycache__/*",
          # Propres à l'installation de l'auteur : publication (site, GitHub),
          # déploiement sur sa machine Linux, essais limités à une chaîne.
          "outils/publication/*", "outils/deployer.py", "outils/bump_*.py", "outils/cv_detail.py"]


def sensibles():
    """Ce qui ne doit pas sortir : nom d'utilisateur, dossier personnel et nom de
    cette machine, adresses du réseau local."""
    import getpass
    import socket
    out = {b"192.168.", b"10.0.0."}
    for v in (os.path.expanduser("~"), getpass.getuser(), socket.gethostname()):
        if v and len(v) >= 4:
            out |= {v.encode(), v.replace("\\", "\\\\").encode(), v.replace("\\", "/").encode()}
    return out


def sans_mentions_publiques(contenu):
    """Contenu sans les mentions publiques voulues, avant la recherche de sensibles() :
    le dépôt GitHub des versions (réglage « github » de la clé « publication » de
    config.json), dans son adresse ou seul (« compte/dépôt », que les scripts de
    mise à jour donnent à l'API de GitHub), dont le compte peut commencer comme le
    nom d'utilisateur de cette machine."""
    import json
    try:
        with open(os.path.join(RACINE, "config.json"), encoding="utf-8-sig") as f:
            depot = (json.load(f).get("publication") or {}).get("github")
    except (OSError, ValueError):
        depot = None
    return contenu.replace(depot.encode(), b"") if depot else contenu


def fichiers():
    out = []
    for motif in GARDER:
        for p in glob.glob(os.path.join(RACINE, motif)):
            rel = os.path.relpath(p, RACINE).replace(os.sep, "/")
            if os.path.isfile(p) and not any(fnmatch.fnmatch(rel, j) or fnmatch.fnmatch(os.path.basename(rel), j)
                                             for j in JAMAIS):
                out.append(rel)
    return sorted(set(out))


def main(argv):
    sortie = argv[0] if argv else os.path.join(RACINE, "dist")
    os.makedirs(sortie, exist_ok=True)
    liste = fichiers()
    alertes = []
    secrets = sensibles()
    for rel in liste:
        if rel == "outils/paquet.py":
            continue
        with open(os.path.join(RACINE, rel), "rb") as f:
            contenu = sans_mentions_publiques(f.read())
        for s in secrets:
            if s in contenu:
                alertes.append(f"{rel} contient {s.decode()}")
    if alertes:
        print("Archive NON créée, à corriger d'abord :")
        print("\n".join("  " + a for a in alertes))
        return 1
    nom = os.path.join(sortie, f"detecteur-{datetime.date.today():%Y-%m-%d}.zip")
    with zipfile.ZipFile(nom, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in liste:
            z.write(os.path.join(RACINE, rel), "detecteur/" + rel)
    print(f"{len(liste)} fichiers -> {nom} ({os.path.getsize(nom) / 1e6:.1f} Mo)")
    for rel in liste:
        print("  " + rel)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
