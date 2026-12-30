"""Coupure automatique des pubs après l'analyse.

Réglage « coupe_auto » :
  - « non » (défaut) : rien ;
  - « a_cote » : copie sans pubs à côté de l'original, « <nom> - sans pub.mp4 » ;
  - « remplacer » : copie sans pubs à la place de l'original (« <nom>.mp4 ») ;
    l'original, son .edl et son .VPrj partent à la corbeille (ou dans le
    dossier « à effacer ») SEULEMENT si la copie est vérifiée exacte ;
  - « chapitre » (2026-12-17) : rien n'est coupé ; copie de l'enregistrement
    sans réencodage, « <nom> - chapitres.mkv », avec un chapitre au début de chaque
    segment d'émission (chapitres.py), et une copie du .edl à son nom.

Pauses coupées : celles du projet validé s'il existe, sinon celles du .edl,
c'est-à-dire les pauses sûres et rognées (detect.rogner_edl) : une pause
douteuse reste dans la copie, l'émission n'est pas coupée. Conversion par
ffmpeg (export_ffmpeg, profil « coupe_profil » ou celui de l'export), puis
vérification image par image comme l'export de l'outil. Une copie qui ne
passe pas la vérification est laissée « à vérifier » dans <disque>\\_export_outil,
l'original n'est pas touché.

Le .edl reste à côté de l'original en mode « a_cote » : il ne s'applique pas
à la copie (autre nom). En mode « remplacer », il part avec l'original (il
ferait sauter du programme dans la copie, déjà sans pubs).

Après la validation, l'outil demande s'il faut refaire la copie avec les pauses
validées, l'effacer ou la garder (voir plus bas). Le .edl d'une copie à chapitres
suit toujours celui de l'original (aligner_edl).

python coupure.py <video>          (le post-traitement l'appelle ; code 0 même
                                    quand il n'y a rien à faire)
python coupure.py refaire <video>  refait la copie avec les pauses validées
python coupure.py file             vide la file des copies à refaire (lancé par l'outil)
"""
import json
import os
import sys
import time

ICI = os.path.dirname(os.path.abspath(__file__))
for p in (os.path.join(ICI, "lib"), os.path.join(ICI, "outil"), ICI):
    if p not in sys.path:
        sys.path.insert(0, p)

import reglages  # noqa: E402
import langues  # noqa: E402
from langues import j as _j, jr as _jr  # noqa: E402

MODES = ("non", "a_cote", "remplacer", "chapitre")
COPIES = ("a_cote", "chapitre")     # modes qui laissent une copie à côté de l'original


class Alerte(str):
    """Message d'avertissement (journal du post-traitement : niveau WARNING)."""


def _journal(m):
    # Étiquette fixe, jamais traduite : postprocess.py en tire le niveau.
    print(("Coupure ! : " if isinstance(m, Alerte) else "Coupure : ") + m, flush=True)


def _repli(infos):
    """Message de repli sur x264 (export_ffmpeg, en français) dans la langue du journal."""
    return langues.traduire_message(infos["repli"], None)


def pauses_a_couper(nom, video):
    """[(début, fin)] en secondes, et leur source."""
    import detect
    import matin
    valide = matin.projet_valide(nom, video)
    if valide:
        return detect.read_vprj(valide), "projet validé"
    edl = os.path.splitext(video)[0] + ".edl"
    if os.path.exists(edl):
        return detect.read_edl(edl), ".edl (pauses sûres, rognées)"
    return None, "aucun .edl"


def images_gardees(pauses, fps, n):
    """Segments gardés [(1re image, dernière image)], convention du .VPrj :
    une pause [s, e[ retire les images round(s·fps) … round(e·fps) − 1."""
    out, debut = [], 0
    for s, e in sorted(pauses):
        a, b = max(0, int(round(s * fps))), min(n, int(round(e * fps)))
        if a > debut:
            out.append((debut, a - 1))
        debut = max(debut, b)
    if debut < n:
        out.append((debut, n - 1))
    return [(a, b) for a, b in out if b - a + 1 >= 1]


def couper(video, mode=None, journal=_journal):
    """Rend un dict {etat, ...} ; etat : « rien », « fait », « à vérifier », « refus »."""
    import numpy as np
    import detect
    import export_ffmpeg
    import exporter
    mode = mode or reglages.get("coupe_auto")
    if mode not in MODES:
        journal(_j("j.coupure.reglage_coupe_auto_inconnu", a=f"{mode!r}"))
        return {"etat": "refus", "raison": "réglage inconnu"}
    if mode == "non":
        return {"etat": "rien", "raison": "désactivée"}
    base = os.path.splitext(video)[0]
    nom = os.path.basename(base)
    npz = reglages.donnees("mesures", nom + ".npz")
    if not os.path.exists(npz):
        journal(_j("j.coupure.pas_mesure_rien"))
        return {"etat": "refus", "raison": "pas de mesure"}
    d = np.load(npz)
    mean, fps = d["mean"], detect.fps_of(d)
    n = len(mean)
    pauses, source = pauses_a_couper(nom, video)
    if pauses is None:
        journal(_j("j.coupure.rien", a=_source(source)))
        return {"etat": "refus", "raison": source}
    if not pauses:
        journal(_j("j.coupure.aucune_pause_rien_couper"))
        return {"etat": "rien", "raison": "aucune pause"}
    garde = images_gardees(pauses, fps, n)
    if not garde:
        journal(_j("j.coupure.tout_serait_coupe_rien"))
        return {"etat": "refus", "raison": "tout serait coupé"}
    if mode == "chapitre":
        return _copie_chapitres(video, nom, mean, pauses, source, garde, journal, fps)

    suffixe = reglages.get("coupe_suffixe") if mode == "a_cote" else ""
    destination = base + suffixe + ".mp4"
    if os.path.abspath(destination).lower() != os.path.abspath(video).lower() and os.path.exists(destination):
        journal(_j("j.coupure.existe_deja_rien_jamais", a=destination))
        return {"etat": "refus", "raison": "destination existante"}
    tmp = exporter._dossier_provisoire(destination)
    provisoire = os.path.join(tmp, os.path.basename(base + suffixe) + ".coupure-en-cours.mp4")
    if os.path.exists(provisoire):
        os.remove(provisoire)
    profil = reglages.get("coupe_profil") or None
    t0 = time.time()
    journal(_j("j.coupure.pause_depuis_images_gardees", a=len(pauses), b=_source(source), c=sum((b - a + 1 for a, b in garde)), d=n))
    try:
        infos = export_ffmpeg.convertir(video, garde, fps, n, provisoire, profil=profil)
    except Exception as ex:
        if os.path.exists(provisoire):
            os.remove(provisoire)
        journal(Alerte(_j("j.coupure.conversion_impossible_original_intact", a=ex)))
        return {"etat": "refus", "raison": str(ex)}
    duree = time.time() - t0
    if infos.get("repli"):
        journal(_repli(infos))
    v = export_ffmpeg.verifier(provisoire, mean, garde, exporter._cote, exporter.TOL)
    res = {"mode": mode, "source": source, "profil": infos.get("profil"), "verification": {
        k: v[k] for k in ("ok", "images_attendues", "images_exportees", "images_differentes")},
        "duree_s": round(duree), "date": time.strftime("%Y-%m-%d %H:%M"),
        # images gardées : permet de savoir, à la validation, si la copie
        # correspond déjà aux pauses validées (refaire_copie)
        "pauses": len(pauses), "garde": [[a, b] for a, b in garde]}
    if not v["ok"]:
        av = os.path.join(tmp, os.path.basename(base + suffixe) + ".a-verifier.mp4")
        if os.path.exists(av):
            os.remove(av)
        os.replace(provisoire, av)
        ko = [j["point"] for j in v["jonctions"] if not j["ok"]]
        journal(Alerte(_j("j.coupure.verification_echec_original", a=v["images_exportees"], b=v["images_attendues"],
                   c=_j("j.coupure.jonctions", a=", ".join(ko)) if ko else "", d=av)))
        res.update(etat="à vérifier", fichier=av)
        _noter(nom, res)
        return res

    if mode == "a_cote":
        os.replace(provisoire, destination)
        journal(_j("j.coupure.copie_sans_pubs_verifiee", a=v['images_exportees'], b=f"{duree:.0f}", c=infos.get('profil'), d=destination))
        res.update(etat="fait", fichier=destination)
        _noter(nom, res)
        return res

    # « remplacer » : l'original et ce qui ne vaut que pour lui partent d'abord
    # (corbeille ou « à effacer », récupérables), puis la copie prend sa place.
    partent = [p for p in (video, base + ".edl", base + ".edl.comskip", base + ".VPrj")
               if os.path.exists(p) and os.path.abspath(p).lower() != os.path.abspath(provisoire).lower()]
    try:
        exporter._corbeille(partent)
    except Exception as ex:
        av = os.path.join(tmp, os.path.basename(base) + ".sans-pub.mp4")
        os.replace(provisoire, av)
        journal(_j("j.coupure.original_non_deplace_copie", a=ex, b=av))
        res.update(etat="à vérifier", fichier=av)
        _noter(nom, res)
        return res
    os.replace(provisoire, destination)
    ou = exporter.dossier_a_effacer() or "corbeille de Windows"
    journal(_j("j.coupure.original_remplace_par_copie", a=v['images_exportees'], b=destination, c=ou))
    res.update(etat="fait", fichier=destination, original=ou)
    _noter(nom, res)
    return res


def _copie_chapitres(video, nom, mean, pauses, source, garde, journal, fps):
    """Mode « chapitre » : <nom> - chapitres.mkv à côté de l'original, jamais d'écrasement."""
    import chapitres
    destination = os.path.splitext(video)[0] + (reglages.get("chapitre_suffixe") or "") + chapitres.EXT
    deja = copie_auto(nom)
    if deja and deja.get("mode") == "chapitre":      # y compris sous l'ancien nom, « <nom>.mkv »
        destination = deja["fichier"]
    if os.path.abspath(destination).lower() == os.path.abspath(video).lower():
        journal(_j("j.coupure.enregistrement_est_deja_un"))
        return {"etat": "refus", "raison": "enregistrement déjà en .mkv"}
    if os.path.exists(destination):
        aligner_edl(nom, video)
        journal(_j("j.coupure.existe_deja_rien_jamais", a=destination))
        return {"etat": "refus", "raison": "destination existante"}
    provisoire = destination + ".en-cours"
    t0 = time.time()
    journal(_j("j.coupure.pause_depuis_copie_chapitres", a=len(pauses), b=_source(source), c=len(garde)))
    try:
        r = chapitres.faire(video, garde, mean, provisoire, journal=journal, fps=fps)
    except Exception as ex:
        journal(Alerte(_j("j.coupure.copie_chapitres_impossible", a=ex)))
        return {"etat": "refus", "raison": str(ex)}
    res = {"mode": "chapitre", "source": source, "verification": r["verification"],
           "chapitres": r["chapitres"], "duree_s": round(time.time() - t0),
           "date": time.strftime("%Y-%m-%d %H:%M"), "pauses": len(pauses),
           "garde": [[a, b] for a, b in garde]}
    if not r["ok"]:
        journal(_j("j.coupure.chapitres_mal_places_aucune", a=_resume(r)))
        res.update(etat="refus", raison="chapitres mal placés")
        _noter(nom, res)
        return res
    os.replace(provisoire, destination)
    journal(_j("j.coupure.copie_chapitres_verifiee", a=_resume(r), b=res['duree_s'], c=destination))
    res.update(etat="fait", fichier=destination)
    _noter(nom, res)
    aligner_edl(nom, video)
    return res


def _resume(r):
    v = r["verification"]
    return _j("j.coupure.resume_chapitres", a=v["chapitres_lus"], b=v["chapitres_attendus"],
              c=v["points_exacts"], d=v["points"])


SOURCES = {"projet validé": "j.coupure.source_projet", ".edl (pauses sûres, rognées)": "j.coupure.source_edl",
           "aucun .edl": "j.coupure.source_aucun"}


def _source(s):
    """Source des pauses (valeur gardée en français dans la fiche) dans la langue du journal."""
    return _j(SOURCES[s]) if s in SOURCES else s


def _noter(nom, res):
    """Trace dans la fiche des mesures (l'outil peut ainsi la retrouver)."""
    try:
        import matin
        p = reglages.donnees("mesures", nom + ".json")
        meta = matin.load_json(p, {})
        meta["coupure"] = res
        matin.save_json(p, meta)
    except Exception:
        pass


# ------------------------------------------------------------------
# Copie déjà faite et validation.
#
# La copie « a_cote » est faite à la fin de l'enregistrement, avec les pauses
# du .edl (prudentes). Quand l'usager valide ensuite, l'outil lui demande quoi
# en faire si elle ne correspond pas aux pauses validées :
#   - « refaire » : nouvelle copie avec les pauses validées, en arrière-plan
#     (file ci-dessous, un traitement à la fois, priorité basse) ; elle ne
#     remplace l'ancienne (qui part à la corbeille) qu'une fois vérifiée ;
#   - « effacer » : l'ancienne part à la corbeille, le .edl validé suffit ;
#   - « garder » : rien.
# Seule une copie faite par le détecteur (fiche des mesures, clé « coupure »,
# état « fait », mode « a_cote », fichier présent) est proposée ou touchée.

def _fiche(nom):
    import matin
    return matin.load_json(reglages.donnees("mesures", nom + ".json"), {})


def copie_auto(nom):
    """Ce que la fiche dit de la copie du détecteur (sans pubs ou à chapitres),
    ou None s'il n'y en a pas."""
    c = _fiche(nom).get("coupure") or {}
    if c.get("etat") != "fait" or c.get("mode") not in COPIES:
        return None
    if not c.get("fichier") or not os.path.exists(c["fichier"]):
        return None
    return c


def aligner_edl(nom, video):
    """Le .edl de l'original, recopié au nom de sa copie à chapitres (mêmes temps) :
    Emby et ComSkipper cherchent un .edl qui porte le nom de la vidéo lue. À appeler
    chaque fois que celui de l'original change. Ne fait rien sans copie à chapitres, ou
    si elle porte le nom de l'original (le même .edl sert). Jamais bloquant."""
    import shutil
    try:
        c = copie_auto(nom)
        if not c or c.get("mode") != "chapitre" or not video:
            return None
        source = os.path.splitext(video)[0] + ".edl"
        cible = os.path.splitext(c["fichier"])[0] + ".edl"
        if os.path.normcase(os.path.abspath(source)) == os.path.normcase(os.path.abspath(cible)) \
                or not os.path.exists(source):
            return None
        shutil.copyfile(source, cible + ".en-cours")
        os.replace(cible + ".en-cours", cible)
        return cible
    except Exception as ex:
        _journal(Alerte(_j("j.coupure.edl_copie_impossible", a=ex)))
        return None


def _garde_validee(nom, video):
    """Images gardées selon la validation enregistrée, ou None."""
    import numpy as np
    import detect
    import matin
    valide = matin.projet_valide(nom, video)
    npz = reglages.donnees("mesures", nom + ".npz")
    if not valide or not os.path.exists(npz):
        return None, None, None
    d = np.load(npz)
    fps, n = detect.fps_of(d), len(d["mean"])
    return [[a, b] for a, b in images_gardees(detect.read_vprj(valide), fps, n)], fps, n


def _a_jour(c, garde):
    """La copie a-t-elle déjà ces images ? Une fiche d'avant le 2026-12-13
    n'a pas la liste « garde » : on ne peut pas l'affirmer, la copie est
    donc proposée à refaire."""
    if garde is None:
        return False
    return c.get("garde") == garde


def etat_copie(nom, video):
    """Pour la fenêtre de validation : None s'il n'y a pas de copie du détecteur."""
    c = copie_auto(nom)
    if not c:
        return None
    garde = _garde_validee(nom, video)[0] if video else None
    f = etat_file()
    return {"fichier": c["fichier"], "mode": c.get("mode"), "date": c.get("date"), "source": c.get("source"),
            "pauses": c.get("pauses"),
            "images": (c.get("verification") or {}).get("images_exportees"),
            "a_jour": _a_jour(c, garde),
            "en_file": nom in [x["nom"] for x in f["attente"]] or f["en_cours"] == nom}


def effacer_copie(nom, journal=_journal):
    """Envoie la copie du détecteur à la corbeille (ou « à effacer »)."""
    import exporter
    c = copie_auto(nom)
    if not c:
        return {"etat": "rien", "raison": "aucune copie faite par le détecteur"}
    # avec ses fichiers (.edl, .nfo d'Emby…), sauf si elle porte le nom de l'original
    seule = os.path.splitext(os.path.basename(c["fichier"]))[0].lower() == nom.lower()
    exporter._corbeille([c["fichier"]] if seule else exporter.fichiers_original(c["fichier"]))
    c = dict(c, etat="effacée", effacee=time.strftime("%Y-%m-%d %H:%M"))
    _noter(nom, c)
    ou = exporter.dossier_a_effacer() or "corbeille de Windows"
    journal(_j("j.coupure.copie_chapitres_envoyee" if c.get("mode") == "chapitre" else "j.coupure.copie_sans_pub_envoyee",
               a=ou, b=c["fichier"]))
    return {"etat": "effacée", "fichier": c["fichier"], "vers": ou}


REMPLACEMENT_ESSAIS = 30     # ancienne copie ouverte (lecture dans Emby) :
REMPLACEMENT_PAUSE_S = 60    # on réessaie chaque minute pendant 30 min


def refaire_copie(video, journal=_journal):
    """Refait la copie du détecteur avec les pauses validées."""
    import numpy as np
    import export_ffmpeg
    import exporter
    nom = os.path.splitext(os.path.basename(video))[0]
    c = copie_auto(nom)
    if not c:
        return {"etat": "rien", "raison": "aucune copie faite par le détecteur"}
    garde, fps, n = _garde_validee(nom, video)
    if garde is None:
        return {"etat": "refus", "raison": "aucune validation enregistrée"}
    if _a_jour(c, garde):
        journal(_j("j.coupure.copie_deja_faite_avec"))
        return {"etat": "rien", "raison": "copie déjà à jour"}
    if not garde:
        return {"etat": "refus", "raison": "tout serait coupé"}
    if c.get("mode") == "chapitre":
        return _refaire_chapitres(video, nom, c, garde, journal, fps)
    destination = c["fichier"]
    tmp = exporter._dossier_provisoire(destination)
    racine = os.path.join(tmp, os.path.splitext(os.path.basename(destination))[0])
    provisoire = racine + ".refaite-en-cours.mp4"
    if os.path.exists(provisoire):
        os.remove(provisoire)
    mean = np.load(reglages.donnees("mesures", nom + ".npz"))["mean"]
    t0 = time.time()
    total = sum(b - a + 1 for a, b in garde)
    journal(_j("j.coupure.nouvelle_copie_avec_pauses", a=nom, b=total, c=n))
    try:
        infos = export_ffmpeg.convertir(video, [tuple(g) for g in garde], fps, n, provisoire,
                                        profil=reglages.get("coupe_profil") or None)
    except Exception as ex:
        if os.path.exists(provisoire):
            os.remove(provisoire)
        journal(Alerte(_j("j.coupure.conversion_impossible_ancienne_copie", a=ex)))
        return {"etat": "erreur", "raison": str(ex)}
    duree = time.time() - t0
    if infos.get("repli"):
        journal(_repli(infos))
    v = export_ffmpeg.verifier(provisoire, mean, [tuple(g) for g in garde], exporter._cote, exporter.TOL)
    verif = {k: v[k] for k in ("ok", "images_attendues", "images_exportees", "images_differentes")}
    if not v["ok"]:
        av = racine + ".a-verifier.mp4"
        if os.path.exists(av):
            os.remove(av)
        os.replace(provisoire, av)
        journal(Alerte(_j("j.coupure.verification_echec_images_nouvelle", a=v['images_exportees'], b=v['images_attendues'], c=av)))
        return {"etat": "à vérifier", "fichier": av, "verification": verif}
    # L'ancienne copie part à la corbeille, puis la nouvelle prend sa place.
    for essai in range(REMPLACEMENT_ESSAIS):
        try:
            if os.path.exists(destination):
                exporter._corbeille([destination])
            break
        except Exception as ex:
            if essai == 0:
                journal(_j("j.coupure.ancienne_copie_occupee_nouvel", a=ex))
            time.sleep(REMPLACEMENT_PAUSE_S)
    else:
        garde_fichier = racine + ".a-remplacer.mp4"
        os.replace(provisoire, garde_fichier)
        journal(_j("j.coupure.ancienne_copie_toujours_occupee", a=garde_fichier))
        return {"etat": "à remplacer", "fichier": garde_fichier, "verification": verif}
    os.replace(provisoire, destination)
    res = dict(c, source="projet validé", profil=infos.get("profil"), verification=verif,
               duree_s=round(duree), date=time.strftime("%Y-%m-%d %H:%M"),
               pauses=len(_pauses_validees(nom, video)), garde=garde,
               refaite=time.strftime("%Y-%m-%d %H:%M"))
    _noter(nom, res)
    journal(_j("j.coupure.copie_sans_pubs_refaite", a=v['images_exportees'], b=f"{duree:.0f}", c=destination))
    return {"etat": "fait", "fichier": destination, "verification": verif, "duree_s": round(duree)}


def _refaire_chapitres(video, nom, c, garde, journal, fps):
    """Copie à chapitres refaite avec les pauses validées ; elle remplace
    l'ancienne d'un seul coup (copie identique à l'image près, recréable en
    quelques secondes : l'ancienne n'a pas à passer par la corbeille)."""
    import chapitres
    import numpy as np
    destination = c["fichier"]
    provisoire = destination + ".en-cours"
    mean = np.load(reglages.donnees("mesures", nom + ".npz"))["mean"]
    t0 = time.time()
    journal(_j("j.coupure.chapitres_refaits_avec_pauses", a=nom, b=len(garde)))
    try:
        r = chapitres.faire(video, [tuple(g) for g in garde], mean, provisoire, journal=journal, fps=fps)
    except Exception as ex:
        journal(Alerte(_j("j.coupure.copie_chapitres_impossible_ancienne", a=ex)))
        return {"etat": "erreur", "raison": str(ex)}
    if not r["ok"]:
        journal(_j("j.coupure.chapitres_mal_places_ancienne", a=_resume(r)))
        return {"etat": "erreur", "raison": "chapitres mal placés", "verification": r["verification"]}
    for essai in range(REMPLACEMENT_ESSAIS):
        try:
            os.replace(provisoire, destination)
            break
        except OSError as ex:
            if essai == 0:
                journal(_j("j.coupure.ancienne_copie_occupee_nouvel", a=ex))
            time.sleep(REMPLACEMENT_PAUSE_S)
    else:
        os.remove(provisoire)
        journal(_j("j.coupure.ancienne_copie_toujours_occupee_2"))
        return {"etat": "occupée", "fichier": destination}
    duree = round(time.time() - t0)
    _noter(nom, dict(c, source="projet validé", verification=r["verification"], chapitres=r["chapitres"],
                     duree_s=duree, date=time.strftime("%Y-%m-%d %H:%M"),
                     pauses=len(_pauses_validees(nom, video)), garde=garde,
                     refaite=time.strftime("%Y-%m-%d %H:%M")))
    aligner_edl(nom, video)
    journal(_j("j.coupure.copie_chapitres_refaite_verifiee", a=_resume(r), b=duree, c=destination))
    return {"etat": "fait", "fichier": destination, "verification": r["verification"], "duree_s": duree}


def _pauses_validees(nom, video):
    import detect
    import matin
    valide = matin.projet_valide(nom, video)
    return detect.read_vprj(valide) if valide else []


# ---- file des copies à refaire (dossier « coupures » des données)
def _dossier():
    return reglages.donnees("coupures")


def _modifier(fonction):
    import matin
    p = os.path.join(_dossier(), "file.json")
    with reglages.verrou(os.path.join(_dossier(), ".suivi"), attendre=True):
        d = matin.load_json(p, {})
        d.setdefault("attente", {})
        d.setdefault("resultats", {})
        r = fonction(d)
        matin.save_json(p, d)
        return r


def etat_file():
    import matin
    d = matin.load_json(os.path.join(_dossier(), "file.json"), {})
    att = d.get("attente", {})
    return {"en_cours": d.get("en_cours"),
            "mode_en_cours": att.get(d.get("en_cours"), {}).get("mode"),
            "attente": [{"nom": k, "demande": v.get("demande"), "mode": v.get("mode")} for k, v in
                        sorted(att.items(), key=lambda x: x[1].get("demande", 0)) if k != d.get("en_cours")],
            "resultats": [dict(v, nom=k) for k, v in sorted(d.get("resultats", {}).items())
                          if time.time() - v.get("fin", 0) < 12 * 3600]}


def demander_refaire(nom, video, validation=False):
    """`validation` : le script « apres_validation.py » de l'utilisateur est
    lancé quand la copie est finie (scripts_usager.py)."""
    mode = (copie_auto(nom) or {}).get("mode")

    def f(d):
        d["attente"][nom] = {"video": video, "demande": time.time(), "mode": mode,
                              "validation": validation or d["attente"].get(nom, {}).get("validation", False)}
        d["resultats"].pop(nom, None)
    _modifier(f)
    lancer_file()
    return {"etat": "en file", "mode": mode}


def lancer_file():
    """Lance au besoin le processus qui vide la file (indépendant de l'outil)."""
    import subprocess
    if not etat_file()["attente"]:
        return
    with reglages.verrou(os.path.join(_dossier(), ".traitement")) as libre:
        if not libre:
            return
    options = {"start_new_session": True} if os.name != "nt" else \
        {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
    with open(os.path.join(_dossier(), "journal.txt"), "a", encoding="utf-8") as f:
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "file"],
                         stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                         env=dict(os.environ, PYTHONIOENCODING="utf-8"), close_fds=True, **options)


def traiter_file():
    with reglages.verrou(os.path.join(_dossier(), ".traitement")) as libre:
        if not libre:
            return
        try:
            import measure
            measure.priorite_basse()
        except Exception:
            pass
        while True:
            def prendre(d):
                if not d["attente"]:
                    d["en_cours"] = None
                    return None
                nom = min(d["attente"], key=lambda k: d["attente"][k].get("demande", 0))
                d["en_cours"] = nom
                return nom, d["attente"][nom]["video"]
            suivant = _modifier(prendre)
            if not suivant:
                return
            nom, video = suivant
            mode = (copie_auto(nom) or {}).get("mode")
            debut = time.time()
            print(f"--- {time.strftime('%Y-%m-%d %H:%M')} {nom}", flush=True)
            try:
                r = refaire_copie(video)
            except Exception as ex:
                r = {"etat": "erreur", "raison": f"{type(ex).__name__} : {ex}"}
                _journal(f"erreur : {r['raison']} -> ancienne copie gardée")

            def finir(d):
                fini = False
                # redemandée pendant le traitement : elle reste dans la file
                if d["attente"].get(nom, {}).get("demande", 0) <= debut:
                    fini = d["attente"].pop(nom, {}).get("validation", False)
                d["en_cours"] = None
                d["resultats"][nom] = dict(r, debut=debut, fin=time.time(), mode=mode)
                return fini
            if _modifier(finir):
                import scripts_usager
                scripts_usager.declencher("validation", video)


def main():
    try:                     # le post-traitement lit la sortie en UTF-8
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    if sys.argv[1:] == ["file"]:
        traiter_file()
        return 0
    if len(sys.argv) == 3 and sys.argv[1] == "refaire":
        print(json.dumps(refaire_copie(sys.argv[2]), ensure_ascii=False))
        return 0
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    try:
        r = couper(sys.argv[1])
    except Exception as ex:
        _journal(f"erreur : {type(ex).__name__} : {ex} -> original intact")
        return 1
    print(json.dumps({"etat": r.get("etat")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
