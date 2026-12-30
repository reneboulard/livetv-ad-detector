"""Point d'entrée du conteneur : prépare le dossier des données, enregistre le mot
de passe au premier démarrage, puis lance l'outil web et le service d'analyse.
Si l'un des deux s'arrête, l'autre est arrêté aussi (le conteneur redémarre)."""
import os
import signal
import subprocess
import sys
import time

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [RACINE, os.path.join(RACINE, "outil")]
import reglages  # noqa: E402
import acces     # noqa: E402

DOSSIERS = ("mesures", "verites", "profils", "reperes", "pubs", "fiches", "demandes", "journaux",
            "validations", "recalcul", "archive")


def preparer():
    for d in DOSSIERS:
        os.makedirs(reglages.donnees(d), exist_ok=True)
    os.makedirs(reglages.donnees_outil("cache"), exist_ok=True)


def mot_de_passe():
    """Premier démarrage : le mot de passe vient de DETECTEUR_MOT_DE_PASSE_FICHIER
    (un secret Docker, préférable) ou de DETECTEUR_MOT_DE_PASSE."""
    if acces.charger():
        return
    mdp = os.environ.get("DETECTEUR_MOT_DE_PASSE", "")
    fichier = os.environ.get("DETECTEUR_MOT_DE_PASSE_FICHIER", "")
    if fichier:
        try:
            with open(fichier, encoding="utf-8") as f:
                mdp = f.read().strip()
        except OSError as ex:
            print(f"Mot de passe : {fichier} illisible ({ex})", flush=True)
    if not mdp:
        print("Aucun mot de passe défini : l'outil web refusera de démarrer. Définissez "
              "DETECTEUR_MOT_DE_PASSE_FICHIER ou DETECTEUR_MOT_DE_PASSE (premier démarrage), "
              "ou : docker compose exec detecteur python outil/acces.py definir", flush=True)
        return
    try:
        acces.definir(os.environ.get("DETECTEUR_UTILISATEUR", "admin"), mdp)
        print(f"Accès créé pour « {os.environ.get('DETECTEUR_UTILISATEUR', 'admin')} ». "
              "Retirez maintenant le mot de passe de l'environnement.", flush=True)
    except ValueError as ex:
        print(f"Mot de passe refusé : {ex}", flush=True)


def claude():
    """Compose transmet une variable vide quand elle n'est pas remplie : elle est
    retirée, pour que Claude ne la prenne pas pour une clé. Aucune valeur au journal."""
    noms = ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")
    for n in noms:
        if not os.environ.get(n, "").strip():
            os.environ.pop(n, None)
    if all(n in os.environ for n in noms):
        print("Claude : clé API et jeton d'abonnement donnés tous les deux ; la clé API "
              "l'emporte (facturée). Gardez-en un seul.", flush=True)


def versions():
    """Au journal : les versions dont dépendent les mesures."""
    import platform
    import numpy
    try:
        ff = subprocess.run([reglages.ffmpeg(), "-version"], capture_output=True, text=True,
                            timeout=20).stdout.splitlines()[0]
    except (OSError, IndexError, subprocess.SubprocessError):
        ff = "ffmpeg introuvable"
    print(f"Versions : Python {platform.python_version()}, numpy {numpy.__version__}, {ff}", flush=True)


def main():
    claude()
    versions()
    preparer()
    mot_de_passe()
    procs = {
        "outil web": subprocess.Popen([sys.executable, os.path.join(RACINE, "outil", "serveur.py"),
                                       "--sans-navigateur"], cwd=RACINE),
        "analyse": subprocess.Popen([sys.executable, os.path.join(RACINE, "postprocess.py"), "surveiller"],
                                    cwd=RACINE),
    }

    def arreter(*_):
        for p in procs.values():
            if p.poll() is None:
                p.terminate()
    signal.signal(signal.SIGTERM, arreter)
    signal.signal(signal.SIGINT, arreter)
    code = 0
    while True:
        fini = [(n, p) for n, p in procs.items() if p.poll() is not None]
        if fini:
            n, p = fini[0]
            print(f"« {n} » s'est arrêté (code {p.returncode}) : arrêt du conteneur", flush=True)
            code = p.returncode or 0
            arreter()
            break
        time.sleep(1)
    for p in procs.values():
        try:
            p.wait(timeout=20)
        except subprocess.TimeoutExpired:
            p.kill()
    return code


if __name__ == "__main__":
    sys.exit(main())
