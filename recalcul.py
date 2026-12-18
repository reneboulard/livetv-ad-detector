"""Recalcul différé des profils (étape 4 du plan Docker).

« ✓ Valider » n'intègre que la validation ; le profil de la chaîne (avec les
empreintes et la bibliothèque de pubs) est recalculé plus tard, dans un
processus à part en priorité basse :
  - `recalcul_delai_min` minutes (30) après la dernière validation de la chaîne ;
  - au plus tard à `recalcul_avant` (17:00), avant les enregistrements du soir.

Usage : python recalcul.py attendre      attend l'échéance et recalcule (lancé
                                         par l'outil ; s'arrête quand tout est fait)
        python recalcul.py maintenant    recalcule tout de suite ce qui attend
        python recalcul.py etat          affiche ce qui attend
"""
import datetime
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lib"))
import reglages   # noqa: E402
from langues import j as _j, jr as _jr  # noqa: E402
import detect     # noqa: E402
import matin      # noqa: E402

# Même copie de données que l'outil en mode d'essai (voir outil\donnees.py)
_ESSAI = os.environ.get("OUTIL_RACINE", "")
if _ESSAI and __name__ == "__main__":
    matin.MES = os.path.join(_ESSAI, "mesures")
    matin.VER = os.path.join(_ESSAI, "verites")
    matin.PROF = os.path.join(_ESSAI, "profils")
    matin.STATE = os.path.join(_ESSAI, "bilan_state.json")
    matin.BILAN = os.path.join(_ESSAI, "bilan.csv")
    detect.REPERES_DIR = os.path.join(_ESSAI, "reperes")


def dossier():
    return os.path.join(os.path.dirname(matin.PROF), "recalcul")


def _chemin(nom):
    return os.path.join(dossier(), nom)


def verrou_calcul(attendre=False):
    """Tenu pendant une calibration (aussi par matin.py) : une seule à la fois."""
    return reglages.verrou(_chemin(".calcul"), attendre)


def _modifier(nom, fonction):
    """Lit, modifie et réécrit un fichier de suivi sans course entre processus."""
    with reglages.verrou(_chemin(".suivi"), attendre=True):
        d = matin.load_json(_chemin(nom), {})
        r = fonction(d)
        matin.save_json(_chemin(nom), d)
        return r


def attente():
    return matin.load_json(_chemin("attente.json"), {})


# ---------------------------------------------------------------- demandes
def demander(tag):
    """La chaîne `tag` a changé : à recalculer."""
    def f(d):
        e = d.get(tag) or {"premiere": time.time()}
        e.update(derniere=time.time(), maintenant=False)
        e.pop("pas_avant", None)
        d[tag] = e
    if tag:
        _modifier("attente.json", f)


def maintenant():
    def f(d):
        for e in d.values():
            e["maintenant"] = True
            e.pop("pas_avant", None)
    _modifier("attente.json", f)


def fait(tag, depuis):
    """La chaîne a été recalculée à partir de `depuis` : on la retire, sauf si
    une nouvelle validation est arrivée pendant le calcul."""
    def f(d):
        if tag in d and d[tag]["derniere"] <= depuis:
            del d[tag]
    _modifier("attente.json", f)


def echeance(e):
    """Moment prévu du recalcul d'une demande."""
    if e.get("maintenant"):
        return 0.0
    t = e["derniere"] + 60 * reglages.get("recalcul_delai_min")
    try:
        h, m = (int(x) for x in reglages.get("recalcul_avant").split(":"))
        premiere = datetime.datetime.fromtimestamp(e["premiere"])
        limite = premiere.replace(hour=h, minute=m, second=0, microsecond=0)
        if limite <= premiere:
            limite += datetime.timedelta(days=1)
        t = min(t, limite.timestamp())
    except ValueError:                       # « jamais » : pas d'heure limite
        pass
    return max(t, e.get("pas_avant", 0.0))


# ---------------------------------------------------------------- calcul
def _score(tag):
    p = matin.load_profile(tag) or {}
    return {"exactes": p.get("eff_exactes", p.get("perf_exactes")),
            "limites": p.get("eff_limites", p.get("perf_limites")),
            "choix": p.get("choix"), "revisions": p.get("n_fichiers")}


def _calibrer(tag):
    metas = {n[:-5]: matin.load_json(os.path.join(matin.MES, n), {})
             for n in os.listdir(matin.MES) if n.endswith(".json")}
    items = [(n, m) for n, m in metas.items()
             if m.get("channel") == tag and m.get("verite")
             and os.path.exists(os.path.join(matin.VER, n + ".VPrj"))]
    if not items:
        return "  (aucune révision active : profil inchangé)"
    pre, post = matin.paddings()
    detect._REP_CACHE.clear()
    return matin.calibrate(tag, items, pre, post)


def executer(journal=print):
    """Recalcule les chaînes arrivées à échéance. False si un autre calcule."""
    with verrou_calcul() as libre:
        if not libre:
            return False
        for tag, e in sorted(attente().items()):
            if echeance(e) > time.time():
                continue
            debut, avant = time.time(), _score(tag)
            _modifier("resultats.json", lambda d: d.update(en_cours=tag))
            journal(_j("j.recalcul.recalcul_profil", a=tag))
            try:
                detail, erreur = _calibrer(tag), ""
            except Exception as ex:
                detail, erreur = "", f"{type(ex).__name__} : {ex}"
            r = {"fin": time.time(), "duree_s": round(time.time() - debut),
                 "avant": avant, "apres": _score(tag), "erreur": erreur}
            _modifier("resultats.json",
                      lambda d: (d.pop("en_cours", None), d.setdefault("chaines", {}).update({tag: r})))
            if erreur:
                journal(_j("j.recalcul.recalcul_impossible_nouvel_essai", a=tag, b=erreur))

                def reporter(d):
                    if tag in d:
                        d[tag].update(maintenant=False, pas_avant=time.time() + 600)
                _modifier("attente.json", reporter)
            else:
                journal(detail)
                fait(tag, debut)
    return True


def etat():
    """Ce que l'outil affiche."""
    with verrou_calcul() as libre:
        pass
    r = matin.load_json(_chemin("resultats.json"), {})
    return {"en_cours": None if libre else (r.get("en_cours") or "…"),
            "attente": [{"chaine": t, "echeance": max(echeance(e), time.time())}
                        for t, e in sorted(attente().items())],
            "resultats": [dict(v, chaine=t) for t, v in sorted(r.get("chaines", {}).items())
                          if time.time() - v.get("fin", 0) < 12 * 3600]}


def attendre():
    """Reste là jusqu'à ce que tout ce qui attend soit recalculé."""
    while True:
        with reglages.verrou(_chemin(".attente")) as seul:
            if not seul:
                return
            while attente():
                if any(echeance(e) <= time.time() for e in attente().values()):
                    executer(journal=lambda m: print(m, flush=True))
                time.sleep(5)
        if not attente():                    # demande arrivée en sortant
            return


def assurer():
    """Lance au besoin le processus qui attend (indépendant de la fenêtre de
    l'outil : la fermer n'annule pas le recalcul)."""
    if not attente():
        return
    with reglages.verrou(_chemin(".attente")) as libre:
        if not libre:
            return
    options = {"start_new_session": True} if os.name != "nt" else \
        {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
    with open(_chemin("journal.txt"), "a", encoding="utf-8") as f:
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "attendre"],
                         stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                         env=dict(os.environ, PYTHONIOENCODING="utf-8"), close_fds=True, **options)


def main(argv):
    action = argv[0] if argv else ""
    if action in ("attendre", "maintenant"):
        import measure
        measure.priorite_basse()
        print(_j("j.recalcul.recalcul", a=f"{datetime.datetime.now():%Y-%m-%d %H:%M}", b=action), flush=True)
        if action == "maintenant":
            maintenant()
            if not executer():
                print(_j("j.recalcul.un_recalcul_est_deja"))
        else:
            attendre()
    elif action == "etat":
        for a in etat()["attente"]:
            print(a["chaine"], time.strftime("%H:%M", time.localtime(a["echeance"])))
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
