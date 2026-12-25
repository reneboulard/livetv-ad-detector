"""Écritures de l'outil de validation : .VPrj / .edl validés, marques
(bumpers, génériques, identifiants, logos, notes) et leurs fichiers.

Règles :
- le .VPrj est écrit à côté de la vidéo ; tout fichier existant est d'abord
  copié en <nom>.VPrj.bak-outil-AAAAMMJJ-HHMMSS (idem pour le .edl) ;
- le .VPrj porte la marque MARQUE_VALIDATION (commentaire XML, ignoré par
  VideoReDo) : matin.py et comskip.ps1 le reconnaissent comme validé ;
- les marques vont dans outil\\annotations\\<nom>.json et leurs fichiers
  (clips, images de logo) dans outil\\candidats\\<nom>\\ ; ce sont des
  candidats, jamais installés automatiquement comme repères.
"""
import datetime
import glob
import json
import math
import os
import shutil
import subprocess
import threading
import uuid
from xml.sax.saxutils import escape

import donnees
import images

MARQUE_VALIDATION = "ValidationOutil"
FIN_FICHIER = 0.5   # s ajoutées à une pause qui va jusqu'à la dernière image
ANNOT = os.path.join(donnees.ESSAI, "annotations") if donnees.ESSAI \
    else images.reglages.donnees_outil("annotations")
CAND = os.path.join(donnees.ESSAI, "candidats") if donnees.ESSAI \
    else images.reglages.donnees_outil("candidats")
_verrou = threading.Lock()
TYPES_PLAGE = {"bumper": "Bumper", "generique": "Générique",
               "identifiant": "Identifiant de chaîne"}


def _horodatage():
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S")


def _sauvegarder(path):
    if os.path.exists(path):
        dst = f"{path}.bak-outil-{_horodatage()}"
        shutil.copy2(path, dst)
        return dst
    return None


def _tc(t, fps):
    """HH:MM:SS;FF (n° d'image dans la seconde, comme VideoReDo)."""
    t = max(0.0, t)
    s = int(t)
    ff = min(int(round((t - s) * fps)), int(math.ceil(fps)) - 1)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d};{ff:02d}"


def verifier(pauses, n_images):
    """Erreurs bloquantes et avertissements sur des pauses en n° d'image."""
    err, avert = [], []
    p = sorted(pauses)
    for i, (a, b) in enumerate(p, 1):
        if a < 0 or b >= n_images or b < a:
            err.append(f"pause {i} : frontières invalides ({a} → {b})")
    for i in range(1, len(p)):
        if p[i][0] <= p[i - 1][1]:
            err.append(f"pauses {i} et {i + 1} se chevauchent")
    return err, avert


def enregistrer(nom, pauses):
    """Écrit le .VPrj validé et le .edl à côté de la vidéo.
    `pauses` : [[1re image, dernière image], ...] (incluses)."""
    r = donnees.charger(nom)
    if not r["video"]:
        raise ValueError("vidéo introuvable : rien n'est enregistré")
    fps, n_img = r["fps"], r["n_images"]
    # Fin juste au-delà de la dernière image décodée (VideoReDo compte
    # jusqu'à la fin du fichier) : ramenée à la dernière image.
    pauses = sorted([int(a), min(int(b), n_img - 1) if int(b) <= n_img + fps
                     else int(b)] for a, b in pauses)
    err, _ = verifier(pauses, n_img)
    if err:
        raise ValueError(" ; ".join(err))
    # Une pause qui finit sur la dernière image va jusqu'à la fin du
    # fichier : marge de 0,5 s (VideoReDo s'arrête à la fin du fichier).
    sec = [(a / fps, (b + 1) / fps + (FIN_FICHIER if b == n_img - 1 else 0.0))
           for a, b in pauses]
    base = os.path.splitext(r["video"])[0]
    import matin
    vprj, edl = matin.projet_a_ecrire(nom, r["video"]), base + ".edl"
    os.makedirs(os.path.dirname(vprj), exist_ok=True)
    precedent = None
    if os.path.exists(vprj):
        precedent = "VideoReDo / outil (validé)" if matin.vrd_validated(vprj) \
            else "détecteur"
    sauv = [x for x in (_sauvegarder(vprj), _sauvegarder(edl)) if x]

    lignes = ["<?xml version='1.0' encoding='utf-8'?>",
              f"<!-- {MARQUE_VALIDATION} {datetime.datetime.now().isoformat(timespec='seconds')} "
              f"{len(sec)} pauses -->",
              '<VideoReDoProject Version="3">',
              f"\t<Filename>{escape(images.reglages.vers_emby(r['video']))}</Filename>",
              "\t<CutList>"]
    ecoule = 0.0
    for i, (s, e) in enumerate(sec, 1):
        lignes += [
            f'\t\t<cut Sequence="{i}" CutStart="{_tc(s, fps)}" '
            f'CutEnd="{_tc(e, fps)}" Elapsed="{_tc(ecoule, fps)}">',
            f"\t\t\t<CutTimeStart>{int(round(s * 1e7))}</CutTimeStart>",
            f"\t\t\t<CutTimeEnd>{int(round(e * 1e7))}</CutTimeEnd>",
            "\t\t</cut>"]
        ecoule += e - s
    lignes += ["\t</CutList>", "\t<SceneList>"]
    for i, t in enumerate(r["signaux"]["noirs"]):
        tc = f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"
        lignes.append(f'\t\t<SceneMarker Sequence="{i}" Timecode="{tc}">'
                      f"{int(round(t * 1e7))}</SceneMarker>")
    lignes += ["\t</SceneList>", "</VideoReDoProject>", ""]
    with open(vprj, "w", encoding="utf-8") as f:
        f.write("\n".join(lignes))
    with open(edl, "w", encoding="utf-8") as f:
        f.writelines(f"{s:.2f}\t{e:.2f}\t3\n" for s, e in sec)
    import coupure
    coupure.aligner_edl(nom, r["video"])      # .edl de la copie à chapitres, s'il y en a une

    # Relecture : chaque frontière doit retomber sur la même image
    import detect
    relu = [[int(round(s * fps)), min(int(round(e * fps)) - 1, n_img - 1)]
            for s, e in detect.read_vprj(vprj)]
    if relu != pauses:
        raise RuntimeError("relecture du .VPrj différente de ce qui a été "
                           "demandé (sauvegardes : " + ", ".join(sauv) + ")")
    donnees.oublier(nom)
    return {"vprj": vprj, "edl": edl, "sauvegardes": sauv,
            "remplace": precedent, "pauses": len(pauses),
            "archive": bool(donnees.ARCHIVE) and r["video"].lower().startswith(donnees.ARCHIVE.lower())}


# ------------------------------------------------------------------ marques
def _fichier_annot(nom):
    os.makedirs(ANNOT, exist_ok=True)
    return os.path.join(ANNOT, donnees.nom_dossier(nom) + ".json")


def marques(nom):
    p = _fichier_annot(nom)
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8") as f:
        return json.load(f).get("marques", [])


def generique_identifie(tag, groupe):
    """Un générique a-t-il été marqué dans un épisode de cette émission ? (La
    fenêtre « ✓ Valider » ne demande la règle du générique que dans ce cas.)"""
    if not tag or not groupe or groupe == "films" or not os.path.isdir(ANNOT):
        return False
    import detect
    import matin
    for a in glob.glob(os.path.join(ANNOT, "*.json")):
        try:
            with open(a, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            continue
        if not any(m.get("type") == "generique" for m in d.get("marques", [])):
            continue
        meta = matin.load_json(os.path.join(matin.MES, d.get("nom", "") + ".json"), {})
        if meta.get("channel") == tag and detect.group_of(meta.get("video", "")) == groupe:
            return True
    return False


def _ecrire_marques(nom, liste):
    p = _fichier_annot(nom)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"nom": nom, "marques": liste}, f, ensure_ascii=False,
                  indent=1)
    os.replace(tmp, p)


def dossier_candidats(nom):
    p = os.path.join(CAND, donnees.nom_dossier(nom))
    os.makedirs(p, exist_ok=True)
    return p


def ajouter_marque(nom, m):
    """m : {"type": bumper|generique|identifiant|logo|note, "debut": n,
    "fin": n (plages), "rect": [x, y, l, h] en 0..1 (logo), "texte": …}."""
    r = donnees.charger(nom)
    fps = r["fps"]
    t = m.get("type")
    rec = {"id": uuid.uuid4().hex[:8], "type": t, "debut": int(m["debut"]),
           "date": datetime.datetime.now().isoformat(timespec="seconds")}
    rec["temps"] = round(rec["debut"] / fps, 3)
    dc = dossier_candidats(nom)
    if t in TYPES_PLAGE:
        rec["fin"] = int(m["fin"])
        if rec["fin"] < rec["debut"]:
            raise ValueError("la fin doit suivre le début")
        sortie = os.path.join(dc, f"{t}_{rec['debut']:07d}-{rec['fin']:07d}.mp4")
        with donnees.ffmpeg_limite():
            rec["clip"] = images.extraire_clip(r["video"], r["_mean"], fps,
                                               rec["debut"], rec["fin"], sortie)
        rec["fichier"] = sortie
    elif t == "logo":
        x, y, w, h = [float(v) for v in m["rect"]]
        if w <= 0.005 or h <= 0.005:
            raise ValueError("cadre trop petit")
        rec["rect"] = [round(v, 4) for v in (x, y, w, h)]
        tmpd = os.path.join(dc, "_tmp")
        os.makedirs(tmpd, exist_ok=True)
        try:
            with donnees.ffmpeg_limite():
                res = images.extraire(r["video"], r["_mean"], fps, rec["debut"],
                                      rec["debut"], tmpd, largeur=1280)
            src = res["images"][0][1]
            img = os.path.join(dc, f"logo_{rec['debut']:07d}.jpg")
            shutil.move(src, img)
        finally:
            shutil.rmtree(tmpd, ignore_errors=True)
        zone = os.path.join(dc, f"logo_{rec['debut']:07d}_zone.jpg")
        subprocess.run([images.FFMPEG, "-hide_banner", "-loglevel", "error",
                        "-y", "-i", img, "-vf",
                        f"crop=iw*{w:.4f}:ih*{h:.4f}:iw*{x:.4f}:ih*{y:.4f}",
                        "-q:v", "2", zone], check=True, capture_output=True)
        rec["fichier"], rec["zone"] = img, zone
    elif t == "note":
        rec["texte"] = str(m.get("texte", "")).strip()
        if not rec["texte"]:
            raise ValueError("note vide")
    else:
        raise ValueError(f"type de marque inconnu : {t}")
    with _verrou:
        liste = marques(nom)
        liste.append(rec)
        liste.sort(key=lambda x: x["debut"])
        _ecrire_marques(nom, liste)
    return rec


def supprimer_marque(nom, mid):
    with _verrou:
        liste = marques(nom)
        garde = [m for m in liste if m["id"] != mid]
        for m in liste:
            if m["id"] == mid:
                for k in ("fichier", "zone"):
                    p = m.get(k)
                    if p and os.path.exists(p) and \
                            os.path.abspath(p).startswith(os.path.abspath(CAND)):
                        os.remove(p)
        _ecrire_marques(nom, garde)
    return {"restantes": len(garde)}
