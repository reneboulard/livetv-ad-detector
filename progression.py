"""Ce que l'apprentissage apporte, enregistrement par enregistrement.

À chaque validation, bilan.csv garde deux notes du même enregistrement :
  - « detecteur » : avec ce que les validations précédentes ont appris ;
  - « sans »      : avec les règles générales seulement, comme sur une
                    installation neuve (matin.sans_apprentissage).
La comparaison porte sur le même enregistrement : la difficulté d'une émission
ne la brouille pas, comme elle brouille une simple courbe des notes.

Les validations d'avant cette fonction n'ont pas de note « sans » : elle est
calculée après coup (`completer`, lancé par l'outil à son démarrage).

Usage : python progression.py completer   calcule les notes « sans » manquantes
        python progression.py etat        affiche la comparaison par chaîne
"""
import csv
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lib"))
import reglages   # noqa: E402
from langues import j as _j  # noqa: E402
import detect     # noqa: E402
import matin      # noqa: E402

N_DERNIERS = 10     # enregistrements comparés, par chaîne
MIN_JUGER = 3       # en dessous : trop tôt pour conclure
GAIN_NET = 0.8      # « vos validations aident » : au plus 80 % des corrections d'avant
DEJA_BON = 0.8      # part de limites exactes sans apprentissage : « déjà bon »


def corrections(r):
    """Ce que l'usager a à corriger : limites à déplacer, pauses manquées,
    pauses en trop."""
    return (int(r["limites"]) - int(r["exactes"])
            + int(r["manquees"]) + int(r["en_trop"]))


def temps(r, ref):
    """Temps en erreur d'une détection, d'après sa note `r` (bilan.csv) et les
    pauses validées `ref` : pub manquée + émission prise pour de la pub, en
    secondes, et part juste en % (temps commun / temps de l'une ou de l'autre).
    Arrondi vers le bas : 100 % seulement sans une seconde d'erreur."""
    total = sum(e - s for s, e in ref)
    rappel, precision = float(r["rappel"]) / 100, float(r["precision"]) / 100
    if not total:
        return None
    commun = rappel * total
    en_trop = commun / precision - commun if precision else 0.0
    erreur = round(total - commun + en_trop)
    pct = int(100 * commun / (total + en_trop))
    return {"s": erreur, "pct": 100 if not erreur else min(pct, 99)}


def _lignes():
    if not os.path.exists(matin.BILAN):
        return []
    with open(matin.BILAN, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))


def _active(nom):
    return os.path.exists(os.path.join(matin.VER, nom + ".VPrj"))


def manquantes(lignes=None):
    """Notes du détecteur sans leur note « sans », calculables ici."""
    lignes = _lignes() if lignes is None else lignes
    faites = {r["fichier"] for r in lignes if r["outil"] == "sans"}
    return [r for r in lignes if r["outil"] == "detecteur"
            and r["fichier"] not in faites and _active(r["fichier"])
            and os.path.exists(os.path.join(matin.MES, r["fichier"] + ".npz"))]


def par_chaine():
    """{chaîne: comparaison des derniers enregistrements validés actifs}, dans
    l'ordre des validations."""
    lignes = _lignes()
    sans = {r["fichier"]: r for r in lignes if r["outil"] == "sans"}
    attente = {}
    for r in manquantes(lignes):
        attente[r["chaine"]] = attente.get(r["chaine"], 0) + 1
    det = {}
    for r in sorted((r for r in lignes if r["outil"] == "detecteur"),
                    key=lambda r: r["date"]):          # tri stable
        if _active(r["fichier"]):
            det.setdefault(r["chaine"], []).append(r)
    out = {}
    for tag, rs in det.items():
        paires = [(r, sans[r["fichier"]]) for r in rs if r["fichier"] in sans]
        paires = paires[-N_DERNIERS:]
        avec = sum(corrections(a) for a, _ in paires)
        ss = sum(corrections(b) for _, b in paires)
        lim = sum(int(b["limites"]) + 2 * int(b["manquees"]) for _, b in paires)
        ex = sum(int(b["exactes"]) for _, b in paires)
        if len(paires) < MIN_JUGER:
            verdict = "tot"
        elif avec <= GAIN_NET * ss and avec < ss:
            verdict = "aide"
        elif lim and ex >= DEJA_BON * lim:
            verdict = "deja_bon"
        elif avec > ss:
            verdict = "pas_encore"
        else:
            verdict = "peu"
        out[tag] = {"n": len(paires), "avec": avec, "sans": ss, "verdict": verdict,
                    "reste": max(0, MIN_JUGER - len(rs)),
                    "attente": attente.get(tag, 0)}
    return out


# ------------------------------------------------- validations d'avant
def _verrou():
    return reglages.verrou(os.path.join(os.path.dirname(matin.BILAN),
                                        "recalcul", ".progression"))


def completer(journal=print):
    """Calcule les notes « sans » manquantes, les plus récentes d'abord."""
    with _verrou() as libre:
        if not libre:
            return 0
        n = 0
        for r in reversed(manquantes()):
            nom = r["fichier"]
            try:
                meta = matin.load_json(os.path.join(matin.MES, nom + ".json"), {})
                s = matin.sans_apprentissage(
                    r["chaine"], matin.load_npz(nom, meta),
                    detect.read_vprj(os.path.join(matin.VER, nom + ".VPrj")),
                    *matin.marges(meta))
                matin.write_rows([dict(matin.row(nom, r["chaine"], "sans", s),
                                       date=r["date"])])
                n += 1
            except Exception as ex:      # une mesure abîmée n'arrête pas les autres
                journal(_j("j.progression.impossible", a=nom, b=f"{type(ex).__name__} : {ex}"))
        journal(_j("j.progression.faites", a=n))
        return n


def assurer():
    """Lance au besoin `completer` dans un processus à part."""
    if not manquantes():
        return
    with _verrou() as libre:
        if not libre:
            return
    options = {"start_new_session": True} if os.name != "nt" else \
        {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
    journal = os.path.join(os.path.dirname(matin.BILAN), "recalcul", "journal.txt")
    with open(journal, "a", encoding="utf-8") as f:
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "completer"],
                         stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                         env=dict(os.environ, PYTHONIOENCODING="utf-8"), close_fds=True, **options)


def main(argv):
    if os.environ.get("OUTIL_RACINE"):       # mêmes données que l'outil en mode d'essai
        sys.path.insert(0, os.path.join(ROOT, "outil"))
        import donnees  # noqa: F401
    if argv == ["completer"]:
        import measure
        measure.priorite_basse()
        completer(lambda m: print(m, flush=True))
    elif argv == ["etat"]:
        for tag, p in sorted(par_chaine().items()):
            print(f"{tag:<8}{p['n']:>3}  {p['avec']:>3} / {p['sans']:<3}  {p['verdict']}")
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
