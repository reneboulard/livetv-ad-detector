"""Analyse des enregistrements d'Emby déjà sur le disque.

Proposée à la fin d'une installation neuve réussie (installation/ubuntu.sh,
windows.ps1, docker.sh), pour que l'usager ait tout de suite des
enregistrements à valider : les profils des chaînes s'apprennent à la
validation, sans attendre les prochains enregistrements.

Seuls sont proposés les enregistrements dont Emby donne la chaîne : minuterie
terminée (timers.json) dont la chaîne existe encore dans la base d'Emby
(library.db). Ce sont le {channelname} et le {channelnumber} que le
post-traitement d'Emby aurait reçus, pour que l'analyse soit rangée sous la
même chaîne que les enregistrements suivants. Sinon, rien n'est proposé.

Écartés : chaîne introuvable, vidéo absente, déjà analysée (mesure, ou demande
en file), avec un .VPrj (projet VideoReDo ou validation), en cours
d'écriture, plus courte que 10 min. Choix : au plus N par chaîne (4), les plus
récents, une émission différente d'abord ; les émissions jeunesse en dernier
(rarement des pauses). Les vidéos qui ont déjà un .edl (Comskip ou autre
outil) sont proposées à part, avec « non » par défaut : leur .edl est gardé
sous <nom>.edl.avant-detecteur avant que le détecteur écrive le sien.

Les demandes passent par la file du post-traitement (postprocess.deposer),
traitées une à une, à priorité basse.

Usage :
  python analyser_existants.py              liste, puis demande
  python analyser_existants.py --liste      liste seulement (rien n'est déposé)
  python analyser_existants.py --oui        dépose sans demander (sans les .edl)
  options : --par-chaine N, --avec-edl (avec --oui : aussi les vidéos avec un .edl)
Code de sortie : 0 (y compris rien à proposer ou refus), 2 option inconnue.
"""
import datetime
import os
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lib"))
import reglages   # noqa: E402
import emby       # noqa: E402
import postprocess   # noqa: E402
import langues    # noqa: E402
from langues import j as _j   # noqa: E402

PAR_CHAINE = 4            # PROFIL_CHAINE_MIN (3) validés, plus une marge
DUREE_MIN = 600           # s : enregistrement interrompu ou trop court pour apprendre
REPOS = 120               # s : fichier modifié depuis moins longtemps = en cours d'écriture
SUFFIXE_EDL = ".edl.avant-detecteur"
VIDEOS = (".ts", ".mkv", ".mp4", ".m2ts", ".mpg", ".mpeg", ".avi", ".wtv")


def _date(t):
    return str(t.get("StartDate") or "")


def _duree(t):
    try:
        d0 = datetime.datetime.strptime(_date(t)[:19], "%Y-%m-%dT%H:%M:%S")
        d1 = datetime.datetime.strptime(str(t.get("EndDate") or "")[:19], "%Y-%m-%dT%H:%M:%S")
        return (d1 - d0).total_seconds()
    except ValueError:
        return None


def inventaire():
    """(candidats, écartés par raison). Candidat : {video, chaine, canal,
    emission, date, duree, jeunesse, edl}."""
    chaines = emby.chaines()
    candidats, ecartes = [], {}
    maintenant = time.time()
    mesures = reglages.donnees("mesures")
    for video, t in emby.minuteries_terminees():
        def ecarter(raison):
            ecartes[raison] = ecartes.get(raison, 0) + 1
        if not video.lower().endswith(VIDEOS) or not os.path.isfile(video):
            continue                    # vidéo effacée ou déplacée : pas un enregistrement présent
        base = os.path.splitext(video)[0]
        nom = os.path.basename(base)
        c = chaines.get(str(t.get("ChannelId") or ""))
        if not c:
            ecarter("chaine")
            continue
        if os.path.exists(os.path.join(mesures, nom + ".npz")) or postprocess.doublon(video):
            ecarter("analyse")
            continue
        if os.path.exists(base + ".VPrj"):
            ecarter("vprj")
            continue
        try:
            if maintenant - os.path.getmtime(video) < REPOS:
                ecarter("en_cours")
                continue
        except OSError:
            continue
        d = _duree(t)
        if d is not None and d < DUREE_MIN:
            ecarter("courte")
            continue
        candidats.append({"video": video, "chaine": c[0], "canal": c[1],
                          "emission": (t.get("Name") or nom).strip(), "date": _date(t),
                          "duree": d or 0, "jeunesse": bool(t.get("IsKids")),
                          "edl": os.path.exists(base + ".edl")})
    return candidats, ecartes


def choisir(candidats, par_chaine=PAR_CHAINE):
    """(sans .edl, avec .edl) : par chaîne, au plus `par_chaine` en tout, les
    vidéos sans .edl d'abord ; dans chaque groupe, les plus récentes, une
    émission différente d'abord, la jeunesse en dernier."""
    par = {}
    for c in candidats:
        par.setdefault((c["chaine"], c["canal"]), []).append(c)
    sans, avec = [], []
    for cle in sorted(par):
        pris = []
        for groupe, sortie in (([c for c in par[cle] if not c["edl"]], sans),
                               ([c for c in par[cle] if c["edl"]], avec)):
            groupe.sort(key=lambda c: c["date"], reverse=True)
            groupe.sort(key=lambda c: c["jeunesse"])          # stable : récentes d'abord
            vues = {p["emission"].lower() for p in pris}
            ordre = []
            for c in groupe:                    # une vidéo par émission d'abord
                if c["emission"].lower() not in vues:
                    vues.add(c["emission"].lower())
                    ordre.append(c)
            ordre += [c for c in groupe if c not in ordre]
            for c in ordre[:max(0, par_chaine - len(pris))]:
                pris.append(c)
                sortie.append(c)
    return sans, avec


def _afficher(liste):
    chaine = None
    for c in liste:
        if (c["chaine"], c["canal"]) != chaine:
            chaine = (c["chaine"], c["canal"])
            print("   " + _j("j.exist.chaine", a=c["chaine"], b=c["canal"]))
        print("     " + _j("j.exist.ligne", a=c["date"][:10], b=c["emission"],
                           c=round(c["duree"] / 60)))


def _heures(liste):
    """Heures de vidéo, une décimale, avec la virgule en français."""
    h = f"{sum(c['duree'] for c in liste) / 3600:.1f}"
    return h.replace(".", ",") if langues.choisir() == "fr" else h


def _oui(question, defaut):
    """Réponse oui/non au clavier ; sans clavier (fin de fichier) : `defaut`."""
    try:
        r = input("   " + question + " " + (_j("j.exist.oui_non_o") if defaut
                                            else _j("j.exist.oui_non_n")) + " ").strip().lower()
    except (EOFError, OSError):
        print()
        return False                    # personne pour répondre : jamais oui d'office
    if not r:
        return defaut
    return r[0] in ("o", "y")


def deposer(liste):
    n = 0
    for c in liste:
        if c["edl"]:
            base = os.path.splitext(c["video"])[0]
            garde = base + SUFFIXE_EDL
            if not os.path.exists(garde):       # jamais écraser une copie plus ancienne
                try:
                    shutil.copy2(base + ".edl", garde)
                except OSError as ex:
                    print("   " + _j("j.exist.edl_copie_impossible", a=c["video"], b=ex))
                    continue
        if postprocess.deposer(c["video"], c["chaine"], c["canal"], source="installation"):
            n += 1
    if n:
        postprocess.lancer_traitement()
    return n


def main(argv):
    for flux in (sys.stdout, sys.stderr):
        try:
            flux.reconfigure(errors="replace")
        except (AttributeError, OSError):
            pass
    a = list(argv)
    if "-h" in a or "--help" in a:
        print(__doc__)
        return 0
    liste_seule, oui, avec_edl = "--liste" in a, "--oui" in a, "--avec-edl" in a
    par_chaine = PAR_CHAINE
    if "--par-chaine" in a:
        try:
            par_chaine = max(1, int(a[a.index("--par-chaine") + 1]))
        except (IndexError, ValueError):
            print("--par-chaine N")
            return 2
    inconnues = [x for x in a if x.startswith("-") and x not in
                 ("--liste", "--oui", "--avec-edl", "--par-chaine")]
    if inconnues:
        print(_j("j.exist.option_inconnue", a=" ".join(inconnues)))
        return 2

    if not os.path.isfile(emby.chemin()):
        print("   " + _j("j.exist.emby_introuvable"))
        return 0
    candidats, ecartes = inventaire()
    sans, avec = choisir(candidats, par_chaine)
    raisons = [_j("j.exist.ecarte_" + r, a=n) for r, n in sorted(ecartes.items())]
    surplus = len(candidats) - len(sans) - len(avec)
    if surplus:
        raisons.append(_j("j.exist.surplus", a=surplus, b=par_chaine))
    raisons = (" ; " if langues.choisir() == "fr" else "; ").join(raisons)
    if not sans and not avec:
        print("   " + _j("j.exist.rien"))
        if raisons:
            print("   " + _j("j.exist.ecartes", a=raisons))
        return 0

    print("   " + _j("j.exist.intro"))
    if sans:
        print()
        _afficher(sans)
    if raisons:
        print()
        print("   " + _j("j.exist.ecartes", a=raisons))
    if avec:
        print()
        print("   " + _j("j.exist.avec_edl_intro", a=len(avec), b=SUFFIXE_EDL))
        _afficher(avec)
    print()
    print("   " + _j("j.exist.duree", a=_heures(sans + avec)))
    if liste_seule:
        return 0

    choisis = []
    if sans and (oui or _oui(_j("j.exist.question", a=len(sans), b=_heures(sans)), True)):
        choisis += sans
    if avec and ((oui and avec_edl) or (not oui and _oui(
            _j("j.exist.question_edl", a=len(avec), b=SUFFIXE_EDL), False))):
        choisis += avec
    if not choisis:
        print("   " + _j("j.exist.aucune"))
        return 0
    n = deposer(choisis)
    print("   " + _j("j.exist.deposees", a=n))
    print("   " + _j("j.exist.suite"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
