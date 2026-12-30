"""Données de l'outil de validation : liste des enregistrements, coupures
du détecteur et coupures validées, signaux résumés, bandes d'images.

Ce module ne fait que lire (les écritures sont dans edition.py et
gestion.py). Les images extraites vont dans outil\\cache\\ (effaçable).
"""
import glob
import json
import os
import shutil
import sys
import threading
import time

ICI = os.path.dirname(os.path.abspath(__file__))
RACINE = os.path.dirname(ICI)
sys.path.insert(0, RACINE)
sys.path.insert(0, os.path.join(RACINE, "lib"))
import numpy as np        # noqa: E402
import detect             # noqa: E402
import matin              # noqa: E402
import images             # noqa: E402

MES = matin.MES
VER = matin.VER
ARCHIVE = images.reglages.get("archive")
CACHE = images.reglages.donnees_outil("cache")
# Mode d'essai : variable OUTIL_ESSAI = dossier de COPIES de vidéos. Les
# vidéos ne sont cherchées que là (jamais dans les dossiers d'enregistrement), et les marques et
# candidats y sont écrits aussi.
ESSAI = os.environ.get("OUTIL_ESSAI", "")
# Racine de données d'essai (variable OUTIL_RACINE) : une COPIE des dossiers
# mesures, verites, profils, reperes, bilan.csv et bilan_state.json. Toute
# la gestion (intégration, révisions, repères, ménage) travaille alors sur
# cette copie, jamais sur le détecteur de production.
RACINE_ESSAI = os.environ.get("OUTIL_RACINE", "")
if RACINE_ESSAI:
    MES = matin.MES = os.path.join(RACINE_ESSAI, "mesures")
    VER = matin.VER = os.path.join(RACINE_ESSAI, "verites")
    matin.PROF = os.path.join(RACINE_ESSAI, "profils")
    matin.STATE = os.path.join(RACINE_ESSAI, "bilan_state.json")
    matin.BILAN = os.path.join(RACINE_ESSAI, "bilan.csv")
    detect.REPERES_DIR = os.path.join(RACINE_ESSAI, "reperes")
if RACINE_ESSAI or ESSAI:          # jamais dans les données de production
    matin.VALID = os.path.join(RACINE_ESSAI or ESSAI, "validations")
CACHE_JOURS = 2

_verrou = threading.Lock()
_charges = {}             # nom -> données d'un enregistrement (en mémoire)
_MAX_CHARGES = 3
_ffmpeg = threading.Semaphore(2)   # extractions simultanées au maximum


def _json(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _index_archive():
    """Nom de fichier -> chemin, pour les .ts déplacés dans le dossier « archive »."""
    out = {}
    for p in (glob.glob(os.path.join(ARCHIVE, "**", "*.ts"), recursive=True) if ARCHIVE else []):
        out[os.path.basename(p).lower()] = p
    return out


def trouver_video(nom, meta, archive=None):
    v = meta.get("video", "")
    if ESSAI:
        b = os.path.basename(v) or nom + ".ts"
        p = os.path.join(ESSAI, b)
        if os.path.exists(p):
            return p
        # aussi dans des sous-dossiers, rangés comme ceux d'Emby (essais de l'export)
        for racine, _, fichiers in os.walk(ESSAI):
            if b in fichiers:
                return os.path.join(racine, b)
        return None
    if v and os.path.exists(v):
        return v
    if archive is None:
        archive = _index_archive()
    base = (os.path.basename(v) or nom + ".ts").lower()
    return archive.get(base)


def _vprj_a_cote(video):
    if not video:
        return None
    p = os.path.splitext(video)[0] + ".VPrj"
    return p if os.path.exists(p) else None


def liste():
    """Tous les enregistrements mesurés, du plus récent au plus ancien."""
    archive = _index_archive()
    out = []
    for jp in glob.glob(os.path.join(MES, "*.json")):
        nom = os.path.basename(jp)[:-5]
        npz = os.path.join(MES, nom + ".npz")
        if not os.path.exists(npz):
            continue
        meta = _json(jp)
        video = trouver_video(nom, meta, archive)
        vprj = matin.projet_valide(nom, video)
        pv = os.path.join(VER, nom + ".VPrj")
        if os.path.exists(pv) and vprj and \
                os.path.getmtime(vprj) > os.path.getmtime(pv) + 1:
            etat = "modifié depuis l'intégration"
        elif os.path.exists(pv):
            etat = "intégré"
        elif vprj:
            etat = "validé, à intégrer"
        elif video:
            etat = "à valider"
        else:
            etat = "vidéo absente"
        out.append({
            "nom": nom,
            "chaine": meta.get("channel", ""),
            "groupe": detect.group_of(meta.get("video", "")) or "",
            "etat": etat,
            "video": video or "",
            "archive": bool(video and ARCHIVE and video.lower().startswith(
                ARCHIVE.lower())),
            "date": time.strftime("%Y-%m-%d %H:%M",
                                  time.localtime(os.path.getmtime(npz))),
        })
    out.sort(key=lambda r: r["date"], reverse=True)
    return out


def _par_seconde(x, n_par_s, n_sec, f=np.mean):
    """Résume un signal (n_par_s valeurs par seconde) à 1 valeur/s."""
    x = np.asarray(x, np.float32)
    k = max(1, int(round(n_par_s)))
    m = min(len(x) // k, n_sec)
    v = f(x[:m * k].reshape(m, k), axis=1) if m else np.zeros(0)
    return [round(float(a), 3) for a in v]


_recalcul_vu = None


def charger(nom):
    """Mesures, détection (comme en production) et coupures validées."""
    global _recalcul_vu
    try:                       # un recalcul des profils s'est terminé depuis ?
        marque = os.path.getmtime(os.path.join(os.path.dirname(matin.PROF),
                                               "recalcul", "resultats.json"))
    except OSError:
        marque = None
    with _verrou:
        if marque != _recalcul_vu:
            _charges.clear()
            detect._REP_CACHE.clear()
            _recalcul_vu = marque
        if nom in _charges:
            _charges[nom]["vu"] = time.time()
            return _charges[nom]
    meta = _json(os.path.join(MES, nom + ".json"))
    d = dict(np.load(os.path.join(MES, nom + ".npz")))
    fps = detect.fps_of(d)
    tag = meta.get("channel", "")
    vorig = meta.get("video", "")
    video = trouver_video(nom, meta)
    pre, post = matin.marges(meta)     # marges de la minuterie d'Emby, sinon par défaut
    prof = next((p for p in (matin.load_profile(n) for n in
                             detect.profile_names(tag, vorig)) if p), None) \
        or detect.profil_defaut()       # chaîne sans profil : délai par défaut
    reperes = detect.load_reperes(tag, detect.group_of(vorig)) if tag else []
    t0 = time.time()
    infos = {}
    br, _, cuts, total = matin.quiet(
        detect.run_detection, d, fps, prof, None, None, pre, post,
        reperes=reperes, grille=tag in detect.GRI_CHAINES, infos=infos,
        bumper=matin._bumper_en_service(None, tag, detect.group_of(vorig), meta))
    try:                    # limites déplacées par Claude à la détection (aide_claude.py)
        import aide_claude
        br = aide_claude.appliquer_fiche(nom, br, infos.get("limites"))
    except Exception:
        pass
    t_det = time.time() - t0
    # Confiance de chaque limite : origine (règle qui l'a posée) et niveau,
    # d'après l'exactitude mesurée sur les révisions (profils\confiance.json)
    stats = matin.load_json(matin._conf_path(), {})
    confiance = []
    for paire in infos.get("limites", []):
        ligne = []
        for i in paire:
            niv, ex, n = matin.niveau_limite(tag, i["origine"], stats)
            ligne.append({"origine": i["origine"], "niveau": niv,
                          "exactes": ex, "total": n})
        confiance.append(ligne)
    # Pubs déjà entendues (ephemeres.py) : passages reconnus dans le son des
    # pauses validées des 30 derniers jours, toutes chaînes. `pubs_hors` :
    # passages d'au moins 5 s hors de toute pause du détecteur (pause
    # manquée possible).
    pubs, pubs_info = [], {"n": 0, "heures": 0.0}
    try:
        import ephemeres
        pubs, pubs_info = ephemeres.intervalles(d, sauf=nom)
    except Exception as ex:                    # jamais bloquant
        pubs_info = {"n": 0, "heures": 0.0, "erreur": str(ex)}
    pubs_hors = [[float(s), float(e)] for s, e in pubs if e - s >= 5.0
                 and not any(min(e, b) > max(s, a) for a, b in br)]
    # Pauses suspectes : celles que le détecteur laisse hors du .edl avant la
    # validation (detect.pauses_suspectes ; bornes de profils\bornes.json).
    suspectes = [{"suspecte": False, "raisons": []} for _ in br]
    # Format de l'émission (régulière ou unique) et son gabarit (emissions.py)
    groupe = detect.group_of(vorig) or ""
    emission = {"groupe": groupe, "format": "unique", "origine": "auto",
                "special": bool(meta.get("special")), "gabarit": None, "episodes": 0}
    gabarit = None
    try:
        import emissions
        fmt, orig = emissions.format_de(tag, groupe, meta)
        gabarit = emissions.gabarit_pour(tag, groupe, meta)
        emission.update(format=fmt, origine=orig, gabarit=gabarit,
                        episodes=(gabarit or {}).get("episodes", 0),
                        regle=emissions.regle_de(tag, groupe))
    except Exception:                          # jamais bloquant
        pass
    try:
        bornes = matin.load_json(os.path.join(matin.PROF, "bornes.json"),
                                 {}).get(tag)
        sus = detect.pauses_suspectes(
            br, d, fps, total, cuts, bornes, pubs,
            pubs_info.get("n", 0), tag in detect.GRI_CHAINES,
            pre, post, gabarit)
        detect.confirmees_claude(sus, infos.get("limites"), bornes)
        suspectes = [{"suspecte": x["suspecte"], "raisons": x["raisons"],
                      "grille": x.get("grille"), "gabarit": bool(x.get("gabarit"))}
                     for x in sus]
    except Exception:                          # jamais bloquant
        pass
    detect.suspectes_claude(suspectes, infos.get("limites"))

    # Coupures validées : le .VPrj validé à côté du .ts (le plus récent :
    # peut avoir été corrigé après l'intégration), sinon la copie intégrée.
    valides, source = [], ""
    p = matin.projet_valide(nom, video)
    pv = os.path.join(VER, nom + ".VPrj")
    if p:
        valides = detect.read_vprj(p)
        source = "outil" if _par_outil(p) else "VideoReDo"
    elif os.path.exists(pv):
        valides, source = detect.read_vprj(pv), "copie intégrée"

    # Signaux résumés à 1 valeur par seconde
    n_sec = int(total)
    logo = next((r for r in reperes or []
                 if str(r.get("type", "")) == "logo"), None)
    pres = detect.logo_presence(d, logo)
    st = int(d["logo_step"])
    mean = d["mean"]
    signaux = {
        "logo": _par_seconde(pres, fps / st, n_sec),
        "lum_min": _par_seconde(mean, fps, n_sec, np.min),
        "son": _par_seconde(d["audio_db"], 1 / float(d["audio_block_s"]),
                            n_sec),
        "noirs": [round(float(c[0]), 3) for c in cuts],
    }
    r = {
        "nom": nom, "chaine": tag, "video": video or "",
        "fps": fps, "n_images": int(len(mean)), "duree": float(total),
        "profil": (prof or {}).get("choix", "aucun"),
        "logo": str(logo["_nom"]) if logo is not None else "logo de chaîne",
        "detecteur": [[float(a), float(b)] for a, b in br],
        "confiance": confiance,
        "pubs": [[round(float(s), 2), round(float(e), 2)] for s, e in pubs],
        "pubs_info": pubs_info, "pubs_hors": pubs_hors,
        "suspectes": suspectes, "emission": emission,
        "valides": [[float(a), float(b)] for a, b in valides],
        "source_valides": source, "marges": _marges_emby(meta),
        "signaux": signaux, "t_detection": round(t_det, 1),
        "_mean": mean, "vu": time.time(),
    }
    with _verrou:
        _charges[nom] = r
        while len(_charges) > _MAX_CHARGES:
            del _charges[min(_charges, key=lambda k: _charges[k]["vu"])]
    return r


def _marges_emby(meta):
    """Marges de la minuterie d'Emby et horaire prévu dans le fichier (s), pour la
    ligne de temps ; None sans minuterie (jamais de valeur supposée)."""
    e = meta.get("emby") or {}
    try:
        pre, post = float(e["pre"]), float(e["post"])
    except (KeyError, TypeError, ValueError):
        return None
    return {"pre": pre, "post": post, "debut": pre,
            "fin": pre + float(e["duree"]) if e.get("duree") else None}


def public(r):
    return {k: v for k, v in r.items() if not k.startswith("_")}


def oublier(nom):
    """Force le rechargement (après un enregistrement)."""
    with _verrou:
        _charges.pop(nom, None)


def _par_outil(vprj):
    try:
        with open(vprj, encoding="utf-8", errors="replace") as f:
            return "ValidationOutil" in f.read(400)
    except OSError:
        return False


def nom_dossier(nom):
    return "".join(c if c.isalnum() else "_" for c in nom)


def ffmpeg_limite():
    return _ffmpeg


def dossier_cache(nom):
    p = os.path.join(CACHE, nom_dossier(nom))
    os.makedirs(p, exist_ok=True)
    return p


def bande(nom, debut, fin):
    """Images n° debut..fin : [(n°, chemin du JPEG)], depuis le cache ou
    extraites (images.extraire, numéros vérifiés par concordance)."""
    r = charger(nom)
    if not r["video"]:
        raise images.Introuvable("vidéo introuvable (ni à son emplacement "
                                 "d'origine, ni dans l'archive)")
    debut, fin = max(0, debut), min(r["n_images"] - 1, fin)
    dc = dossier_cache(nom)
    chemin = lambda k: os.path.join(dc, f"{k:07d}.jpg")
    manque = [k for k in range(debut, fin + 1) if not os.path.exists(chemin(k))]
    if manque:
        with _ffmpeg:
            manque = [k for k in manque if not os.path.exists(chemin(k))]
            if manque:
                images.extraire(r["video"], r["_mean"], r["fps"],
                                manque[0], manque[-1], dc)
    return [(k, chemin(k)) for k in range(debut, fin + 1)
            if os.path.exists(chemin(k))]


def nettoyer_cache():
    """Efface les images de plus de CACHE_JOURS jours."""
    if not os.path.isdir(CACHE):
        return
    lim = time.time() - CACHE_JOURS * 86400
    for d in os.listdir(CACHE):
        p = os.path.join(CACHE, d)
        if os.path.isdir(p) and os.path.getmtime(p) < lim:
            shutil.rmtree(p, ignore_errors=True)
