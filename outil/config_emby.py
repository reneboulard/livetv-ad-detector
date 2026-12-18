"""Assistant de configuration par l'API d'Emby (⚙ Gestion -> « Configurer avec Emby »).

Une clé API temporaire, créée par l'utilisateur dans Emby (Tableau de bord ->
Clés API), sert le temps de la configuration : elle n'est jamais écrite sur
le disque ni dans le journal ; elle passe d'une requête à l'autre par la page.

1. lire()       : version d'Emby, bibliothèques (nom, type, dossiers), dossiers
                  d'enregistrement des séries et des films, marges par défaut,
                  post-traitement en place ; pour chaque dossier : vu d'ici ?
                  écriture permise ?
2. appliquer()  : écrit dans config.json (sauvegarde datée avant) les
                  bibliothèques choisies, les dossiers d'enregistrement et
                  l'adresse d'Emby ; et, seulement si demandé, règle le
                  post-traitement dans Emby.
3. revoquer()   : détruit la clé dans Emby.
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

import bibliotheques
from bibliotheques import reglages

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DELAI = 15
TYPES = {"movies": "films", "tvshows": "series", "": "tous", "mixed": "tous", "homevideos": "tous"}
CONNUS = ("comskip.ps1", "postprocess.py", "demande.sh", "analyser.sh", "demande.ps1")


class ErreurEmby(ValueError):
    pass


def _url(base):
    base = (base or "").strip().rstrip("/")
    if not base:
        raise ErreurEmby("adresse d'Emby vide")
    if not base.startswith(("http://", "https://")):
        base = "http://" + base
    u = urllib.parse.urlparse(base)
    if not u.hostname:
        raise ErreurEmby("adresse d'Emby invalide")
    return base if base.endswith("/emby") else base + "/emby"


def _appel(base, cle, chemin, methode="GET", corps=None):
    """Appel à l'API ; la clé va dans l'en-tête, jamais dans l'adresse ni
    dans un message d'erreur."""
    if not (cle or "").strip():
        raise ErreurEmby("clé API vide")
    donnees = json.dumps(corps).encode("utf-8") if corps is not None else None
    req = urllib.request.Request(_url(base) + chemin, data=donnees, method=methode,
                                 headers={"X-Emby-Token": cle.strip(), "Accept": "application/json",
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=DELAI) as r:
            brut = r.read()
    except urllib.error.HTTPError as ex:
        if ex.code in (401, 403):
            raise ErreurEmby("Emby refuse la clé (clé inconnue, révoquée ou sans droits)") from None
        raise ErreurEmby(f"Emby a répondu {ex.code} à {chemin.split('?')[0]}") from None
    except (urllib.error.URLError, OSError) as ex:
        raison = getattr(ex, "reason", ex)
        raise ErreurEmby(f"Emby injoignable à {_url(base)} ({raison})") from None
    return json.loads(brut.decode("utf-8")) if brut.strip() else None


def _etat_dossier(local):
    """Vu d'ici ? écriture permise ? (essai d'écriture effacé aussitôt)"""
    e = {"local": local, "existe": os.path.isdir(local), "ecriture": False}
    if e["existe"]:
        f = os.path.join(local, ".detecteur-essai-ecriture")
        try:
            with open(f, "w"):
                pass
            os.remove(f)
            e["ecriture"] = True
        except OSError as ex:
            e["erreur"] = ex.strerror or str(ex)
    return e


def _proposition_post_traitement():
    """Programme et arguments à mettre dans Emby pour cette installation, ou
    None quand Emby ne peut pas lancer le détecteur directement (conteneur)."""
    if os.path.exists("/.dockerenv"):
        return None
    return {"programme": sys.executable,
            "arguments": f'"{os.path.join(RACINE, "postprocess.py")}" "{{path}}" "{{channelname}}" "{{channelnumber}}"'}


def lire(base, cle):
    info = _appel(base, cle, "/System/Info")
    dossiers_v = _appel(base, cle, "/Library/VirtualFolders") or []
    tv = _appel(base, cle, "/System/Configuration/livetv") or {}
    # Dossiers d'enregistrement : identifiants de dossiers d'Emby -> chemins
    ids = [str(tv[k]) for k in ("SeriesRecordingFolderId", "MovieRecordingFolderId") if tv.get(k)]
    chemins_enr = {}
    if ids:
        r = _appel(base, cle, "/Items?Fields=Path&Ids=" + ",".join(ids)) or {}
        chemins_enr = {str(i.get("Id")): i.get("Path") for i in r.get("Items", [])}
    enregistrements = []
    for k, genre in (("SeriesRecordingFolderId", "séries"), ("MovieRecordingFolderId", "films")):
        p = chemins_enr.get(str(tv.get(k) or ""))
        if p:
            loc = reglages.vers_local(p)
            enregistrements.append({"genre": genre, "emby": p, **_etat_dossier(loc)})
    enr_locaux = [e["local"] for e in enregistrements]
    autres_enr = [reglages.get("enregistrements"), reglages.get("archive")]
    libs = []
    for v in dossiers_v:
        ct = (v.get("CollectionType") or "").lower()
        if ct not in TYPES:
            continue                    # collections, listes de lecture, musique…
        dossiers = []
        for p in v.get("Locations") or []:
            loc = reglages.vers_local(p)
            d = {"emby": p, **_etat_dossier(loc)}
            d["enregistrement"] = any(bibliotheques._dans(e, loc) or bibliotheques._dans(loc, e)
                                      for e in enr_locaux + [x for x in autres_enr if x])
            dossiers.append(d)
        libs.append({"nom": v.get("Name"), "type": TYPES[ct], "type_emby": ct or "mixte",
                     "dossiers": dossiers,
                     # proposée d'office : au moins un dossier vu, permis, hors enregistrements
                     "proposee": any(d["existe"] and d["ecriture"] and not d["enregistrement"] for d in dossiers)})
    prog, args = tv.get("RecordingPostProcessor") or "", tv.get("RecordingPostProcessorArguments") or ""
    return {"serveur": info.get("ServerName"), "version": info.get("Version"), "url": base,
            "bibliotheques": libs, "enregistrements": enregistrements,
            "marges": {"pre": tv.get("PrePaddingSeconds"), "post": tv.get("PostPaddingSeconds")},
            "post_traitement": {"programme": prog, "arguments": args,
                                "reconnu": next((c for c in CONNUS if c in args or c in prog), None)},
            "post_traitement_propose": _proposition_post_traitement(),
            "config_actuelle": {"bibliotheques": reglages.get("bibliotheques"),
                                "enregistrements_emby": reglages.get("enregistrements_emby")},
            "docker": os.path.exists("/.dockerenv")}


def appliquer(base, cle, choix, post_traitement=False):
    """choix : noms des bibliothèques à garder (dans l'ordre). Relit tout par
    l'API (rien ne vient de la page sauf les noms et la case du post-traitement)."""
    lu = lire(base, cle)
    garder = [b for b in lu["bibliotheques"] if b["nom"] in set(choix or [])]
    biblios = [{"nom": b["nom"], "type": b["type"],
                "dossiers": [d["local"] for d in b["dossiers"] if not d["enregistrement"]]} for b in garder]
    biblios = [b for b in biblios if b["dossiers"]]
    changements = {"bibliotheques": biblios,
                   "enregistrements_emby": [e["local"] for e in lu["enregistrements"]],
                   "emby_url": _url(base)[:-len("/emby")]}
    fichier = reglages.modifier_config(changements, "assistant-emby")
    res = {"ecrit": changements, "fichier": fichier, "post_traitement": None}
    if post_traitement:
        p = lu["post_traitement_propose"]
        if not p:
            raise ErreurEmby("dans un conteneur, Emby ne peut pas lancer le détecteur directement : "
                             "voir le guide (bouton « ? Guide »), section 4 « Brancher Emby » (demande.sh, analyser.sh)")
        tv = _appel(base, cle, "/System/Configuration/livetv")
        avant = {"programme": tv.get("RecordingPostProcessor"), "arguments": tv.get("RecordingPostProcessorArguments")}
        tv["RecordingPostProcessor"], tv["RecordingPostProcessorArguments"] = p["programme"], p["arguments"]
        _appel(base, cle, "/System/Configuration/livetv", "POST", tv)
        relu = _appel(base, cle, "/System/Configuration/livetv")
        res["post_traitement"] = {"avant": avant, "apres": p,
                                  "verifie": relu.get("RecordingPostProcessorArguments") == p["arguments"]}
    return res


def revoquer(base, cle):
    """Détruit la clé dans Emby (fin de la configuration)."""
    _appel(base, cle, "/Auth/Keys/" + urllib.parse.quote(cle.strip(), safe=""), "DELETE")
    try:
        _appel(base, cle, "/System/Info")
    except ErreurEmby:
        return {"revoquee": True}
    return {"revoquee": False}
