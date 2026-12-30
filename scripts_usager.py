"""Scripts de l'utilisateur, lancés à la fin d'une étape (comme le post-traitement
d'Emby, mais pour le détecteur).

Un script existe avec le bon nom dans le dossier des scripts : il est exécuté.
Sinon, rien ne se passe. Aucun réglage à activer, aucun redémarrage.

  apres_analyse.py      fin de l'analyse (réussie ou non), copie automatique comprise
  apres_validation.py   fin de « ✓ Valider », copie refaite comprise
  apres_export.py       export vérifié (ou accepté) et rangé à sa destination

Dossier : <code>/scripts, ou le réglage « scripts » (Docker : /donnees/scripts).
Il est à côté du code, et non dans les données, parce que le dossier des données
est modifiable par tous les comptes sous Windows. L'outil web ne crée ni ne
modifie jamais ces scripts, et l'assistant Claude n'y a pas accès.

Le script reçoit un objet JSON sur son entrée standard ; ce qu'il affiche va au
journal du détecteur. Il tourne à part, en priorité basse, au plus LIMITE_MIN
minutes : un script lent, bloqué ou en erreur ne change rien au résultat.

Usage :
  python scripts_usager.py essayer <analyse|validation|export> [vidéo]
        lance le script tout de suite et attend la fin (« essai » : vrai)
  python scripts_usager.py declencher analyse <vidéo> [echec]
        pour un post-traitement qui n'est pas postprocess.py
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lib"))
import reglages   # noqa: E402
import langues  # noqa: E402
from langues import j as _j  # noqa: E402

VERSION = 1                      # des informations transmises : on ajoute, on ne renomme pas
SCRIPTS = {"analyse": "apres_analyse.py", "validation": "apres_validation.py",
           "export": "apres_export.py"}
LIMITE_MIN = 30
LIGNES_MAX, LARGEUR_MAX = 100, 500
SECRETS = ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN", "DETECTEUR_MOT_DE_PASSE", "MOT_DE_PASSE")


def dossier():
    return os.path.abspath(reglages.get("scripts") or os.path.join(ROOT, "scripts"))


def chemin(evenement):
    """Script de l'événement, ou None s'il n'existe pas."""
    p = os.path.join(dossier(), SCRIPTS[evenement])
    return p if os.path.isfile(p) else None


def actifs():
    return [{"evenement": e, "fichier": f} for e, f in SCRIPTS.items() if chemin(e)]


def _journal(message, niveau="INFO"):
    import postprocess
    postprocess.journal(message, niveau)


def _infos(evenement, video, **autres):
    """Informations transmises au script, relues sur le disque."""
    import detect
    nom = os.path.splitext(os.path.basename(video or ""))[0]
    try:
        with open(reglages.donnees("mesures", nom + ".json"), encoding="utf-8-sig") as f:
            meta = json.load(f)
    except (OSError, ValueError):
        meta = {}
    c = meta.get("coupure") or {}
    copie = c.get("fichier") if c.get("etat") == "fait" else None
    if copie and not os.path.exists(copie):
        copie = None
    if video and copie and not os.path.exists(video):
        video = copie                    # mode « remplacer » : la copie a pris la place de l'original
    edl = os.path.splitext(video)[0] + ".edl" if video else ""
    pauses = None
    if edl and os.path.exists(edl):
        try:
            pauses = [list(p) for p in detect.read_edl(edl)]
        except (OSError, ValueError):
            pass
    d = {"version": VERSION, "evenement": evenement, "resultat": "reussi", "essai": False,
         "date": time.strftime("%Y-%m-%dT%H:%M:%S"), "nom": nom, "video": video or None,
         "chaine": meta.get("channel") or None, "canal": meta.get("channel_number") or None,
         "emission": detect.group_of(meta.get("video") or video or "") if nom else None,
         "edl": edl if pauses is not None else None, "pauses": pauses, "copie": copie}
    d.update(autres)
    return d


def declencher(evenement, video, **autres):
    """Lance le script de l'événement, s'il existe, dans un processus à part, et
    revient tout de suite. Ne lève jamais d'erreur : l'étape est déjà finie."""
    try:
        if not chemin(evenement):
            return False
        infos = json.dumps(_infos(evenement, video, **autres)).encode("ascii")
        options = {"start_new_session": True} if os.name != "nt" else \
            {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
             | subprocess.BELOW_NORMAL_PRIORITY_CLASS}
        p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "lancer", evenement],
                             stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             env=dict(os.environ, PYTHONIOENCODING="utf-8"), close_fds=True, **options)
        p.stdin.write(infos)
        p.stdin.close()
        return True
    except Exception as ex:
        try:
            _journal(_j("j.script.impossible", a=evenement, b=f"{type(ex).__name__} : {ex}"), "ERROR")
        except Exception:
            pass
        return False


def _tuer(p):
    """Arrête le script et ce qu'il a lancé."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            p.kill()


def executer(evenement, infos, limite_min=LIMITE_MIN):
    """Exécute le script et écrit son déroulement au journal. Rend son code
    (None : absent, impossible à lancer ou arrêté)."""
    script = chemin(evenement)
    if not script:
        return None
    nom = os.path.basename(script)
    _journal(_j("j.script.debut", a=nom, b=infos.get("nom") or "-"))
    env = {k: v for k, v in os.environ.items() if k not in SECRETS and k != langues.ETIQUETER}
    env["PYTHONIOENCODING"] = "utf-8"
    debut = time.time()
    options = {"start_new_session": True} if os.name != "nt" else \
        {"creationflags": subprocess.CREATE_NO_WINDOW}
    bloque = False
    with tempfile.TemporaryFile() as entree, tempfile.TemporaryFile() as sortie:
        entree.write(json.dumps(infos).encode("ascii"))
        entree.seek(0)
        try:
            p = subprocess.Popen([sys.executable, script], stdin=entree, stdout=sortie,
                                 stderr=subprocess.STDOUT, cwd=os.path.dirname(script), env=env, **options)
        except OSError as ex:
            _journal(_j("j.script.impossible", a=nom, b=ex), "ERROR")
            return None
        try:
            p.wait(timeout=limite_min * 60)
        except subprocess.TimeoutExpired:
            bloque = True
            _tuer(p)
            try:
                p.wait(timeout=30)
            except subprocess.TimeoutExpired:
                pass
        sortie.seek(0)
        lignes = sortie.read(1 << 20).decode("utf-8", "replace").splitlines()
    rate = bloque or p.returncode != 0
    gardees = [l for l in lignes if l.strip()]
    if len(gardees) > LIGNES_MAX:        # le début, et la fin (l'erreur y est)
        gardees = gardees[:LIGNES_MAX // 2] + ["…"] + gardees[-LIGNES_MAX // 2:]
    for l in gardees:
        _journal(_j("j.script.ligne", a=nom, b=l[:LARGEUR_MAX]), "ERROR" if rate else "INFO")
    if bloque:
        _journal(_j("j.script.bloque", a=nom, b=limite_min), "ERROR")
        return None
    if rate:
        _journal(_j("j.script.echec", a=nom, b=p.returncode), "ERROR")
    else:
        _journal(_j("j.script.fini", a=nom, b=round(time.time() - debut, 1)))
    return p.returncode


def main(argv):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    action, evenement = (argv + ["", ""])[:2]
    if evenement not in SCRIPTS:
        print(__doc__)
        return 2
    if action == "lancer":               # processus à part de declencher()
        if os.name != "nt":
            os.nice(10)
        executer(evenement, json.loads(sys.stdin.buffer.read()))
        return 0
    video = os.path.abspath(argv[2]) if len(argv) > 2 else ""
    if action == "declencher" and video:
        declencher(evenement, video, resultat="echec" if argv[3:4] == ["echec"] else "reussi")
        return 0
    if action == "essayer":
        if not chemin(evenement):
            print(_j("j.script.absent", a=os.path.join(dossier(), SCRIPTS[evenement])))
            return 1
        autres = {"export": video or None} if evenement == "export" else {}
        return 0 if executer(evenement, _infos(evenement, video, essai=True, **autres)) == 0 else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
