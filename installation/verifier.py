"""Bilan d'une installation du détecteur (sans Docker) : réglages, ffmpeg,
dossiers, réponse de l'outil web. Lancé par les scripts d'installation, avec le
Python de l'installation et sous l'utilisateur du service :

    python installation/verifier.py [--sans-web]

Lignes « ok : », « ATTENTION : » (à regarder, ne bloque pas) et « ERREUR : »
(l'installation ne marchera pas). Code de sortie : 0 sans erreur, 1 sinon.
Ne modifie rien (un fichier d'essai est créé puis effacé dans chaque dossier
où le détecteur doit écrire).
"""
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [RACINE, os.path.join(RACINE, "outil")]
os.chdir(RACINE)

erreurs = 0


def ok(t):
    print(f"   ok : {t}")


def avis(t):
    print(f"   ATTENTION : {t}")


def erreur(t):
    global erreurs
    erreurs += 1
    print(f"   ERREUR : {t}")


def ecriture(d):
    f = os.path.join(d, f".essai-ecriture-{os.getpid()}")
    try:
        with open(f, "w") as h:
            h.write("x")
        os.remove(f)
        return True
    except OSError:
        return False


def version(prog):
    try:
        r = subprocess.run([prog, "-hide_banner", "-version"], capture_output=True, text=True,
                           timeout=30, errors="replace")
        return r.stdout.splitlines()[0] if r.returncode == 0 and r.stdout else None
    except (OSError, subprocess.SubprocessError):
        return None


def main(argv):
    try:
        import reglages
    except Exception as ex:                       # noqa: BLE001
        erreur(f"réglages illisibles : {ex}")
        return 1
    ok(f"Python {sys.version.split()[0]} ({sys.executable})")
    try:
        import numpy
        ok(f"numpy {numpy.__version__}")
    except ImportError:
        erreur("numpy absent de cet environnement Python")
    try:
        import detect, matin, measure, postprocess  # noqa: F401,E401
        ok("modules du détecteur")
    except Exception as ex:                       # noqa: BLE001
        erreur(f"modules du détecteur : {ex}")

    # Réglages
    if os.path.exists(reglages.FICHIER):
        ok(f"réglages : {reglages.FICHIER}")
    else:
        avis(f"{reglages.FICHIER} absent : valeurs par défaut")
    if os.path.exists(reglages.FICHIER_OUTIL):
        ok(f"réglages écrits par l'outil : {reglages.FICHIER_OUTIL}")

    # ffmpeg
    emby_present = bool(reglages.get("emby")) and os.path.isdir(reglages.emby_data())
    for nom, prog in (("ffmpeg", reglages.ffmpeg()), ("ffprobe", reglages.ffprobe())):
        v = version(prog)
        if not v:
            erreur(f"{nom} ne démarre pas ({prog})")
            continue
        ok(f"{nom} : {v.split(' Copyright')[0]}")
        serie = re.search(r"version (?:n)?(\d+\.\d+)", v)
        if nom == "ffmpeg" and emby_present and (not serie or serie.group(1) != "5.1"):
            avis("ffmpeg n'est pas de la série 5.1 (celle d'Emby et de l'image Docker) : "
                 "mesures un peu différentes d'une autre installation")

    # Dossiers
    enreg = reglages.get("enregistrements")
    if not enreg:
        erreur("dossier des enregistrements non réglé : relancez l'installation avec le dossier "
               "où Emby enregistre (-Enregistrements, --enregistrements), ou mettez-le dans "
               "config.json (« enregistrements »)")
    elif not os.path.isdir(enreg):
        erreur(f"dossier des enregistrements introuvable : {enreg}")
    elif not ecriture(enreg):
        erreur(f"écriture impossible dans {enreg} (le .edl est écrit à côté de la vidéo)")
    else:
        ok(f"enregistrements : {enreg} (écriture possible)")
    d = reglages.donnees()
    if not os.path.isdir(d):
        erreur(f"dossier des données introuvable : {d}")
    elif not ecriture(d):
        erreur(f"écriture impossible dans les données : {d}")
    else:
        ok(f"données : {d} (écriture possible)")
    if emby_present:
        ok(f"données d'Emby : {reglages.emby_data()}")
    else:
        avis("données d'Emby introuvables (« emby ») : marges et bibliothèques non lues")

    # Accès et outil web
    ecoute = reglages.get("ecoute") or "127.0.0.1"
    acces = reglages.donnees("acces.json")
    if ecoute not in ("127.0.0.1", "localhost", "::1") and not os.path.exists(acces):
        erreur(f"outil ouvert au réseau ({ecoute}) sans mot de passe : il refusera de démarrer "
               "(outil/acces.py definir <nom>)")
    elif os.path.exists(acces):
        ok("mot de passe défini")
    if "--sans-web" not in argv:
        port = reglages.get("port") or 8765
        url = f"http://127.0.0.1:{port}/"
        code = None
        for _ in range(15):                       # le service vient peut-être de démarrer
            try:
                with urllib.request.urlopen(url, timeout=5) as r:
                    code = r.status
            except urllib.error.HTTPError as ex:   # 302, 401… : le serveur répond
                code = ex.code
            except (urllib.error.URLError, OSError):
                time.sleep(2)
                continue
            break
        if code:
            ok(f"l'outil répond sur {url} (HTTP {code})")
        else:
            erreur(f"l'outil ne répond pas sur {url}")
    return 1 if erreurs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
