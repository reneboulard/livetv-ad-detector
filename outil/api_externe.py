"""API pour les applications externes (plugin Emby, scripts…), décrite dans API.md.

Routes (préfixe /api/v1 ; jeton « Authorization: Bearer … » ou session de l'outil) :
  GET  /api/version                       version de l'API, fonctions (tout jeton valide)
  POST /api/v1/analyser {video, chaine, canal, forcer}   portée « analyser »
  GET  /api/v1/enregistrements?etat=&chaine=&limite=     portée « lecture »
  GET  /api/v1/resume?nom=… | ?video=…    portée « lecture »
  GET  /api/v1/file                       portée « lecture »
  GET  /api/v1/chaines                    portée « lecture »

Ces routes ne modifient jamais une validation, un repère ou une vidéo. Elles lisent
ce que le post-traitement a déjà écrit (fiches, mesures, profils) : aucune
détection n'est refaite, chaque appel reste rapide.
"""
import glob
import json
import os
import re
import sys
import urllib.parse

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(ICI))

import donnees          # noqa: E402
import exporter         # noqa: E402
import matin            # noqa: E402
import postprocess      # noqa: E402
import reglages         # noqa: E402

VERSION = 1             # changer seulement si un champ est retiré ou change de sens
FONCTIONS = ["analyser", "enregistrements", "resume", "file", "chaines", "doublons"]
PORTEES_GET = {"/api/v1/enregistrements", "/api/v1/resume", "/api/v1/file", "/api/v1/chaines"}
LIMITE_DEFAUT, LIMITE_MAX = 50, 500


def portee_requise(post, chemin):
    """Portée de jeton qui ouvre cette route ; None : session de l'outil exigée."""
    if post and chemin in ("/api/analyser", "/api/v1/analyser"):
        return "analyser"
    if not post and chemin == "/api/version":
        return "*"
    if not post and chemin in PORTEES_GET:
        return "lecture"
    return None


# ---------------------------------------------------------------- routes
def version(portees=None):
    r = {"api": VERSION, "application": "detecteur", "fonctions": FONCTIONS}
    if portees is not None:
        r["portees"] = portees
    return r


def analyser(q):
    """Ajoute une demande à la file puis lance son traitement (en arrière-plan)."""
    video = os.path.abspath(reglages.vers_local(str(q.get("video") or "")))
    racines = [reglages.get(k) for k in ("enregistrements", "archive")]
    if not any(r and exporter._dans(video, r) for r in racines):
        raise ValueError("vidéo hors des dossiers d'enregistrement")
    if not video.lower().endswith(exporter.VIDEOS) or not os.path.isfile(video):
        raise ValueError(f"vidéo introuvable : {video}")
    c = postprocess.deposer(video, str(q.get("chaine") or ""), str(q.get("canal") or ""),
                            forcer=bool(q.get("forcer")), source=str(q.get("source") or "api"))
    if c is None:
        d = postprocess.doublon(video) or {}
        return {"ok": True, "doublon": True, "etat": d.get("etat", "terminée"), "demande": d.get("id")}
    postprocess.lancer_traitement()
    return {"ok": True, "doublon": False, "etat": "en attente",
            "demande": os.path.splitext(os.path.basename(c))[0]}


def enregistrements(q):
    etat, chaine = q.get("etat", ""), q.get("chaine", "").upper()
    try:
        limite = max(1, min(LIMITE_MAX, int(q.get("limite", LIMITE_DEFAUT))))
    except ValueError:
        limite = LIMITE_DEFAUT
    out = []
    for r in donnees.liste():
        if etat and r["etat"] != etat:
            continue
        if chaine and not r["chaine"].upper().startswith(chaine):
            continue
        out.append({k: r[k] for k in ("nom", "chaine", "groupe", "etat", "date")}
                   | {"video_presente": bool(r["video"])})
        if len(out) >= limite:
            break
    return {"enregistrements": out}


def _nom_par_video(video):
    cle = postprocess._cle(video)
    for jp in glob.glob(os.path.join(donnees.MES, "*.json")):
        v = (donnees._json(jp) or {}).get("video")
        if v and postprocess._cle(v) == cle:
            return os.path.basename(jp)[:-5]
    return None


def _etat(nom, video):
    vprj = matin.projet_valide(nom, video)
    pv = os.path.join(donnees.VER, nom + ".VPrj")
    if os.path.exists(pv) and vprj and os.path.getmtime(vprj) > os.path.getmtime(pv) + 1:
        return "modifié depuis l'intégration", vprj
    if os.path.exists(pv):
        return "intégré", pv if not vprj else vprj
    if vprj:
        return "validé, à intégrer", vprj
    return ("à valider" if video else "vidéo absente"), None


def resume(q, base_url=""):
    nom = q.get("nom") or (_nom_par_video(q["video"]) if q.get("video") else None)
    if not nom or not re.fullmatch(r"[^/\\:\x00]+", nom):
        raise LookupError("enregistrement inconnu")
    meta = donnees._json(os.path.join(donnees.MES, nom + ".json"))
    if not meta:
        raise LookupError("enregistrement inconnu")
    video = donnees.trouver_video(nom, meta)
    etat, projet = _etat(nom, video)
    fiche = donnees._json(reglages.donnees("fiches", nom + ".pauses.json")) or {}
    pauses = []
    for p in fiche.get("pauses", []):
        lim = p.get("limites") or [{}, {}]
        pauses.append({"debut": p["debut"], "fin": p["fin"], "duree": round(p["fin"] - p["debut"], 2),
                       "dans_edl": p.get("dans_edl", True), "edl": p.get("edl"),
                       "suspecte": bool(p.get("suspecte")), "raisons": p.get("raisons") or [],
                       "confiance": [(lim[0] or {}).get("niveau"), (lim[-1] or {}).get("niveau")]})
    valides = None
    if projet:
        import detect
        valides = [{"debut": round(s, 3), "fin": round(e, 3), "duree": round(e - s, 2)}
                   for s, e in detect.read_vprj(projet)]
    r = {"nom": nom, "chaine": meta.get("channel", ""), "canal": meta.get("channel_number", ""),
         "video": video or meta.get("video", ""), "video_presente": bool(video),
         "duree": fiche.get("duree"), "detecte_le": fiche.get("date"), "profil": fiche.get("profil"),
         "etat": etat, "pauses_detectees": pauses, "pauses_validees": valides,
         "minuterie": meta.get("emby"), "coupure": meta.get("coupure")}
    if base_url:
        r["lien"] = f"{base_url}/#nom={urllib.parse.quote(nom)}"
    return r


def file():
    d = postprocess.dossier_demandes()

    def lire(chemins):
        out = []
        for c in chemins:
            try:
                x = postprocess.lire_demande(c)
            except (OSError, ValueError):
                continue
            out.append({"id": os.path.splitext(os.path.basename(c))[0], "video": x.get("video"),
                        "chaine": x.get("chaine", ""), "source": x.get("source", "")})
        return out

    en_cours = [os.path.join(d, "en_cours", n) for n in postprocess._lister(os.path.join(d, "en_cours"))]
    termines = {}
    for h in postprocess.historique(400):
        if h.get("evenement") in ("recue", "debut", "fin", "doublon"):
            e = termines.setdefault(h.get("id") or h.get("date"), {"id": h.get("id"), "video": h.get("video")})
            e[h["evenement"]] = h.get("date")
            if h.get("resultat"):
                e["resultat"] = h["resultat"]
    recents = [e for e in termines.values() if e.get("fin")][-20:]
    return {"en_attente": lire(postprocess.en_attente()), "en_cours": lire(en_cours),
            "echecs": len(postprocess._lister(os.path.join(d, "echecs"))),
            "recents": list(reversed(recents))}


def chaines():
    out = []
    for p in sorted(glob.glob(os.path.join(matin.PROF, "*.json"))):
        nom = os.path.basename(p)[:-5]
        if not re.fullmatch(r"[A-Z0-9_]+", nom):          # profils d'émission, fichiers communs
            continue
        x = donnees._json(p) or {}
        out.append({"chaine": nom, "profil": x.get("choix"), "revisions": x.get("n_fichiers"),
                    "limites_exactes": x.get("eff_exactes", x.get("perf_exactes")),
                    "limites": x.get("eff_limites", x.get("perf_limites")),
                    "pauses_manquees": x.get("eff_manquees", x.get("perf_manquees")),
                    "pauses_en_trop": x.get("eff_en_trop", x.get("perf_en_trop")),
                    "mis_a_jour": x.get("date")})
    return {"chaines": out}
