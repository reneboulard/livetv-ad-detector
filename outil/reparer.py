"""Réparation d'un enregistrement abîmé avec VideoReDo QSF.

Quand le signal est faible, le flux d'un enregistrement a des trous
d'horodatage (pertes de signal) ou un horodatage qui recule ; la
numérotation des images devient alors incertaine (ex. un film,
impossible à valider avant réparation).

Deux usages, une seule façon de réparer (qsf_et_echange) :

- dans l'outil, bouton « 🔧 Réparer » : diagnostic, réparation, puis nouvelle
  mesure et nouvelle détection ; « Revenir à l'original » ensuite possible ;
- dans le post-traitement d'Emby (comskip.ps1), AVANT Comskip et la mesure :
      python outil\\reparer.py auto <video>
  ne fait rien si le flux est sain ; sinon répare, et le post-traitement
  mesure directement le fichier réparé ;
      python outil\\reparer.py menage
  ménage de <disque>\\_originaux (voir menage()).

Étapes communes : VideoReDo sans fenêtre en mode QSF (copie réparée, même
format, sans réencodage, écrite dans <disque>\\_originaux) ; contrôle de la
copie ; l'original va dans <disque>\\_originaux, la copie prend sa place ;
.VPrj, .edl et mesure sauvegardés ; fiche <nom>.reparation.json.
"""
import glob
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time

import donnees
import exporter
import images
from langues import j as _j, jr as _jr  # noqa: E402

ICI = os.path.dirname(os.path.abspath(__file__))
VBS = os.path.join(ICI, "videoredo_qsf.vbs")
FFPROBE = images.reglages.ffprobe()
PY = sys.executable
DUREE_TOL = 15.0       # s : la copie ne peut pas être plus longue que l'original
# La copie garde au moins 90 % des images et de la durée (contre une copie
# tronquée). QSF retire les images abîmées et referme les trous : 0,2 % des
# images pour un film entier, 3,3 % pour un extrait de 5 min pris en pleine
# zone abîmée.
GARDE_MIN = 0.90
# Flux abîmé : horodatage qui recule, ou au moins PERDU_MAX s de trous (pertes
# de signal). Mesuré sur 10 enregistrements : les sains ont 0 à 0,3 s de trous
# (et souvent 15 à 150 images décodées de moins que de paquets : normal) ;
# Un film impossible à valider en avait 52 s.
PERDU_MAX = 5.0
SAUTS_MAX = 0          # sauts d'horodatage tolérés dans la copie réparée
SUFFIXE = "avant-qsf"
GARDE_JOURS = 2        # originaux gardés au plus 2 jours
DISQUES = [d for d in [images.reglages.get("enregistrements")] if d]   # <disque>\_originaux (rien si non réglé)
ATTENTE_VRD = 600      # s : attente de la fermeture de VideoReDo (mode auto)
# VideoReDo gelé (6 déc. 2026 : QSF bloqué, fermé à la main) : le script VBS
# donne le pourcentage chaque seconde ; s'il n'avance pas pendant BLOCAGE_S
# (ou si plus rien n'arrive), VideoReDo est arrêté et la réparation échoue
# proprement. DUREE_MAX : limite absolue d'une réparation.
BLOCAGE_S = 300
DUREE_MAX = 7200

_travaux = {}
_verrou = threading.Lock()


# ---------------------------------------------------------------- chemins
def _dossier_originaux(video, creer=False):
    """<racine du disque>\\_originaux (hors des dossiers de bibliothèque) ;
    en mode essai, dans le dossier d'essai. Créé seulement pour réparer."""
    if donnees.ESSAI:
        d = os.path.join(donnees.ESSAI, "_originaux")
    else:
        d = os.path.join(os.path.splitdrive(os.path.abspath(video))[0] + "\\", "_originaux")
    if creer:
        os.makedirs(d, exist_ok=True)
    return d


def _fiche(video):
    """Fiche de la réparation (permet de revenir à l'original)."""
    base = os.path.splitext(os.path.basename(video))[0]
    return os.path.join(_dossier_originaux(video), base + ".reparation.json")


def _lire_fiche(video):
    p = _fiche(video)
    return donnees._json(p) if os.path.exists(p) else None


def _ecrire_fiche(video, fiche):
    with open(_fiche(video), "w", encoding="utf-8") as fp:
        json.dump(fiche, fp, ensure_ascii=False, indent=1)


def fiche_courte(video):
    """Résumé pour l'en-tête de l'outil (None si la vidéo n'a pas été réparée)."""
    f = _lire_fiche(video) if video else None
    if not f:
        return None
    return {"date": f.get("date"), "auto": bool(f.get("auto")), "original": f.get("original")}


def _valide(video):
    import matin
    nom = os.path.splitext(os.path.basename(video))[0]
    return bool(matin.projet_valide(nom, video))


def _deplacer(src, dst):
    if os.path.exists(dst):
        raise ValueError(f"existe déjà : {dst}")
    if os.path.splitdrive(src)[0].lower() == os.path.splitdrive(dst)[0].lower():
        os.replace(src, dst)
    else:
        shutil.move(src, dst)


# ---------------------------------------------------------------- diagnostic
def _flux(fichier):
    """Horodatage de décodage du flux vidéo (lecture des paquets seulement,
    quelques secondes) : nombre de paquets, durée, reculs, et sauts (images
    manquantes : écart de plus d'une image et demie, ex. perte de signal)."""
    p = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "packet=dts_time", "-of", "csv=p=0", fichier],
                       capture_output=True, text=True, timeout=1800)
    dts = []
    for l in p.stdout.splitlines():
        try:
            dts.append(float(l.split(",")[0]))
        except ValueError:
            pass
    d = sorted(b - a for a, b in zip(dts, dts[1:]))
    # Émission à 24 images/s dans un flux à 29,97 : rythme régulier, pas une perte (grille.py)
    film = images.grille.intervalles_film(dts)
    per = d[len(d) // 2] if d else 0.0          # durée d'une image (médiane)
    reculs = sauts = 0
    perdu = 0.0
    for a, b, f in zip(dts, dts[1:], film):
        e = b - a
        if e < -0.001:
            reculs += 1
        elif not f and per and e > 1.5 * per:
            sauts += 1
            perdu += e - per
    return {"paquets": len(dts), "reculs": reculs, "sauts": sauts, "perdu_s": round(perdu, 2),
            "duree": round(dts[-1] - dts[0], 2) if len(dts) > 1 else 0.0}


def _abime(f):
    return f["reculs"] > 0 or f["perdu_s"] >= PERDU_MAX


def proposition(nom):
    """État de l'enregistrement pour la réparation, avec diagnostic du flux."""
    r = donnees.charger(nom)
    video = r["video"]
    if not video:
        raise ValueError("vidéo introuvable")
    fiche = _lire_fiche(video)
    f = _flux(video)
    n = int(r["n_images"])
    return {"video": video, "valide": _valide(video),
            "videoredo_ouvert": exporter.videoredo_ouvert(),
            "en_cours": etat(nom).get("etat") == "en cours",
            "images_mesurees": n, "flux": f,
            "ecart": n - f["paquets"],
            "abime": _abime(f),
            "deja_repare": fiche,
            "originaux": _dossier_originaux(video)}


# ---------------------------------------------------------------- étapes communes
def _qsf(video, sortie, maj):
    """VideoReDo en mode QSF : rapport (dict) ; exception en cas d'échec."""
    avant = exporter._pids_videoredo()
    pr = subprocess.Popen([exporter.CSCRIPT, "//nologo", VBS, video, sortie],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                          encoding=exporter.OEM, errors="replace")
    lignes = queue.Queue()

    def lire():                     # lecture dans un fil : la boucle ne bloque jamais
        for l in pr.stdout:
            lignes.put(l)
        lignes.put(None)
    threading.Thread(target=lire, daemon=True).start()

    derniere, info, bloque = "", {}, ""
    debut = progres = time.time()
    meilleur = -1
    while True:
        try:
            ligne = lignes.get(timeout=5)
        except queue.Empty:
            ligne = ""
        if ligne is None:
            break
        ligne = ligne.strip()
        if ligne.startswith("P "):
            p = int(ligne[2:] or 0)
            if p > meilleur:
                meilleur, progres = p, time.time()
            maj(pourcent=p)
        elif ligne.startswith("INFO "):
            info = exporter._rapport_videoredo(ligne[5:])
            progres = time.time()
        elif ligne:
            derniere, progres = ligne, time.time()
        if time.time() - progres > BLOCAGE_S:
            bloque = (f"VideoReDo bloqué : aucun progrès depuis {BLOCAGE_S // 60} min"
                      + (f" (à {meilleur} %)" if meilleur >= 0 else " (ouverture)"))
        elif time.time() - debut > DUREE_MAX:
            bloque = f"VideoReDo trop long : plus de {DUREE_MAX // 3600} h"
        if bloque:
            pr.kill()
            break
    try:
        pr.wait(timeout=30)
    except subprocess.TimeoutExpired:
        pr.kill()
    for pid in exporter._pids_videoredo() - avant:      # instance restée ouverte : la nôtre
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
    if bloque:
        raise RuntimeError(bloque)
    if pr.returncode != 0 or not os.path.exists(sortie):
        raise RuntimeError(derniere or f"VideoReDo a échoué (code {pr.returncode})")
    return info


def _controler(f_orig, f_rep):
    """Copie acceptable ? (QSF referme les trous laissés par les pertes de
    signal : la copie peut être un peu plus courte que l'original.)"""
    if f_rep["paquets"] < GARDE_MIN * f_orig["paquets"]:
        raise RuntimeError(f"copie incomplète : {f_rep['paquets']} images contre "
                           f"{f_orig['paquets']} dans l'original")
    utile = f_orig["duree"] - f_orig.get("perdu_s", 0.0)     # durée de l'original sans ses trous
    if not (GARDE_MIN * utile <= f_rep["duree"] <= f_orig["duree"] + DUREE_TOL):
        raise RuntimeError(f"durée inattendue : {f_rep['duree']:.0f} s contre "
                           f"{f_orig['duree']:.0f} s dans l'original")
    if f_rep["reculs"] or f_rep["sauts"] > SAUTS_MAX:
        raise RuntimeError(f"la copie a encore des sauts d'horodatage "
                           f"({f_rep['reculs']} reculs, {f_rep['sauts']} sauts)")


def _refus(video):
    """Raison de ne pas réparer, ou None."""
    if not video or not os.path.exists(video):
        return "vidéo introuvable"
    if _valide(video):
        return ("les pauses de cette vidéo sont déjà validées : la réparation retire des "
                "images, les coupes validées tomberaient au mauvais endroit")
    if _lire_fiche(video):
        return "cette vidéo a déjà été réparée (revenez d'abord à l'original pour recommencer)"
    orig = os.path.join(_dossier_originaux(video), os.path.basename(video))
    if os.path.exists(orig):
        return f"un original du même nom est déjà mis de côté : {orig}"
    return None


def qsf_et_echange(video, nom, maj=lambda **kw: None, auto=False, f_orig=None):
    """QSF, contrôle, sauvegardes, échange des fichiers, fiche. Renvoie la
    fiche. En cas d'erreur, rien n'est changé (copie effacée, original en
    place) ; RuntimeError."""
    dossier = _dossier_originaux(video, creer=True)
    base, ext = os.path.splitext(os.path.basename(video))
    tmp = os.path.join(dossier, base + ".qsf-en-cours" + ext)
    orig = os.path.join(dossier, base + ext)
    npz = os.path.join(donnees.MES, nom + ".npz")
    try:
        if os.path.exists(tmp):
            os.remove(tmp)
        t0 = time.time()
        maj(etape="réparation VideoReDo (QSF)", pourcent=0)
        info = _qsf(video, tmp, maj)
        maj(etape="contrôle de la copie réparée", pourcent=100, videoredo=info,
            duree_qsf_s=round(time.time() - t0))
        f_orig = f_orig or _flux(video)
        f_rep = _flux(tmp)
        maj(flux_original=f_orig, flux_repare=f_rep)
        _controler(f_orig, f_rep)

        maj(etape="échange des fichiers")
        sauvegardes = {}
        for p in (donnees._vprj_a_cote(video), os.path.splitext(video)[0] + ".edl"):
            if p and os.path.exists(p):
                d = os.path.join(dossier, os.path.basename(p))
                shutil.copy2(p, d)
                sauvegardes[p] = d
        if os.path.exists(npz):
            d = npz + ".bak-" + time.strftime("%Y-%m-%d-") + SUFFIXE
            shutil.copy2(npz, d)
            sauvegardes[npz] = d
        _deplacer(video, orig)              # échoue si le fichier est occupé : rien n'est changé
        try:
            os.replace(tmp, video)
        except OSError:
            _deplacer(orig, video)          # l'original reprend sa place
            raise
    except Exception as ex:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise RuntimeError(str(ex)) from ex
    fiche = {"nom": nom, "video": video, "original": orig, "date": time.strftime("%Y-%m-%d %H:%M"),
             "auto": auto, "sauvegardes": sauvegardes,
             "videoredo": {k: v for k, v in info.items() if k != "brut"},
             "flux_original": f_orig, "flux_repare": f_rep}
    _ecrire_fiche(video, fiche)
    return fiche


# ---------------------------------------------------------------- dans l'outil
def etat(nom):
    with _verrou:
        return dict(_travaux.get(nom, {"etat": "aucun"}))


def _maj(nom, **kw):
    with _verrou:
        _travaux[nom].update(kw)


def _occupe():
    with _verrou:
        return any(t.get("etat") == "en cours" for t in _travaux.values())


def _reserver(nom, **kw):
    with _verrou:
        if any(t.get("etat") == "en cours" for t in _travaux.values()):
            raise ValueError("une réparation est déjà en cours")
        _travaux[nom] = dict({"etat": "en cours", "etape": "préparation", "pourcent": 0,
                              "debut": time.time()}, **kw)


def lancer(nom):
    r = donnees.charger(nom)
    video = r["video"]
    refus = _refus(video)
    if refus:
        raise ValueError(refus)
    if exporter.videoredo_ouvert():
        raise ValueError("VideoReDo est ouvert : fermez-le avant de réparer "
                         "(l'automatisation pourrait le fermer sans sauvegarder)")
    if any(t.get("etat") == "en cours" for t in exporter._travaux.values()):
        raise ValueError("un export est en cours : attendez qu'il soit terminé")
    _reserver(nom)
    threading.Thread(target=_reparer, args=(nom, video), daemon=True).start()
    return etat(nom)


def _reparer(nom, video):
    t0 = time.time()
    echange = False
    try:
        n_avant = int(donnees.charger(nom)["n_images"])
        fiche = qsf_et_echange(video, nom, maj=lambda **kw: _maj(nom, **kw))
        echange = True
        fiche["images_avant"] = n_avant
        meta = donnees._json(os.path.join(donnees.MES, nom + ".json"))
        _analyser(nom, video, meta, fiche["flux_repare"]["paquets"])
        n_apres = int(donnees.charger(nom)["n_images"])
        fiche["images_apres"] = n_apres
        _ecrire_fiche(video, fiche)
        _maj(nom, etat="terminé", etape="terminé", images_avant=n_avant, images_apres=n_apres,
             original=fiche["original"], duree_s=round(time.time() - t0))
    except Exception as ex:
        f = _lire_fiche(video) if echange else None
        _maj(nom, etat="erreur", erreur=str(ex), echange=echange,
             original=f["original"] if f else None)


def _executer(nom, etape, args, total=None):
    """Lance un script du détecteur ; progression lue dans sa sortie."""
    _maj(nom, etape=etape, pourcent=0)
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    pr = subprocess.Popen([PY] + args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, encoding="utf-8", errors="replace", env=env,
                          cwd=donnees.RACINE)
    lignes = []
    for ligne in pr.stdout:
        ligne = ligne.rstrip()
        lignes.append(ligne)
        # progression de measure.py : « 1234 images (…) » ou « 1234 frames (…) »
        # selon la langue du journal ; seul le nombre en tête compte
        m = re.match(r"(\d+) \S+ \(", ligne)
        if m and total:
            _maj(nom, pourcent=min(99, int(100 * int(m.group(1)) / total)))
    pr.wait()
    if pr.returncode != 0:
        raise RuntimeError(f"{os.path.basename(args[0])} a échoué (code {pr.returncode}) : "
                           + " / ".join(lignes[-3:]))
    return lignes


def _analyser(nom, video, meta, total):
    """measure.py puis detect.py (mêmes arguments que le post-traitement),
    puis oubli de l'ancienne version (cache d'images, données en mémoire)."""
    npz = os.path.join(donnees.MES, nom + ".npz")
    provisoire = os.path.join(donnees.MES, nom + ".qsf-en-cours.npz")
    if os.path.exists(provisoire):
        os.remove(provisoire)
    _executer(nom, "nouvelle mesure (measure.py)",
              [os.path.join(donnees.RACINE, "measure.py"), video, provisoire, images.FFMPEG], total)
    if not os.path.exists(provisoire):
        raise RuntimeError("la nouvelle mesure n'a rien produit")
    os.replace(provisoire, npz)
    _oublier(nom)
    base = os.path.splitext(video)[0]
    args = [os.path.join(donnees.RACINE, "detect.py"), npz, base + ".edl", "--video", video]
    if meta.get("channel"):
        args += ["--profile", meta["channel"]]
    if not _valide(video):
        args += ["--vprj", base + ".VPrj"]
    _executer(nom, "nouvelle détection (detect.py)", args)


def _oublier(nom):
    donnees.oublier(nom)
    shutil.rmtree(os.path.join(donnees.CACHE, donnees.nom_dossier(nom)), ignore_errors=True)


# ---------------------------------------------------------------- retour
def revenir(nom):
    """Remet l'original, et l'ancienne mesure, l'ancien .VPrj et l'ancien .edl
    s'ils existaient. Après une réparation automatique (faite avant la toute
    première mesure), l'original est remesuré : réponse {"en_cours": True},
    progression avec etat(nom). La copie réparée est gardée dans _originaux
    (<nom>.repare-<date>.<ext>, ménage après GARDE_JOURS jours)."""
    r = donnees.charger(nom)
    video = r["video"]
    fiche = _lire_fiche(video) if video else None
    if not fiche:
        raise ValueError("aucune réparation à annuler pour cette vidéo")
    if _occupe():
        raise ValueError("une réparation est en cours")
    if _valide(video):
        raise ValueError("les pauses ont été validées sur la vidéo réparée : revenir à l'original "
                         "les rendrait fausses")
    orig = fiche["original"]
    if not os.path.exists(orig):
        raise ValueError(f"l'original n'est plus là : {orig}")
    npz = os.path.join(donnees.MES, nom + ".npz")
    remesurer = npz not in fiche.get("sauvegardes", {})
    base, ext = os.path.splitext(os.path.basename(video))
    garde = os.path.join(os.path.dirname(orig), base + time.strftime(".repare-%Y%m%d-%H%M%S") + ext)
    if remesurer:
        _reserver(nom, etape="retour à l'original", retour=True)
    try:
        _deplacer(video, garde)
        try:
            _deplacer(orig, video)
        except Exception:
            _deplacer(garde, video)
            raise
    except Exception:
        with _verrou:
            _travaux.pop(nom, None)
        raise
    for dst, src in fiche.get("sauvegardes", {}).items():
        if os.path.exists(src):
            shutil.copy2(src, dst)
            try:
                os.remove(src)              # remise en place : la copie de sauvegarde ne sert plus
            except OSError:
                pass
    _oublier(nom)
    os.replace(_fiche(video), os.path.join(os.path.dirname(orig), base + ".reparation-annulee.json"))
    if not remesurer:
        with _verrou:
            _travaux.pop(nom, None)
        return {"ok": True, "video": video, "repare_garde": garde, "en_cours": False}

    def _remesurer():
        t0 = time.time()
        try:
            meta = donnees._json(os.path.join(donnees.MES, nom + ".json"))
            _analyser(nom, video, meta, fiche.get("flux_original", {}).get("paquets"))
            _maj(nom, etat="terminé", etape="terminé", duree_s=round(time.time() - t0))
        except Exception as ex:
            _maj(nom, etat="erreur", erreur=f"original remis en place, mais nouvelle mesure en échec : {ex}")
    threading.Thread(target=_remesurer, daemon=True).start()
    return {"ok": True, "video": video, "repare_garde": garde, "en_cours": True}


# ---------------------------------------------------------------- ménage
def _dossiers_originaux():
    if donnees.ESSAI:
        return [os.path.join(donnees.ESSAI, "_originaux")]
    return [os.path.join(d, "_originaux") for d in DISQUES]


def menage(jours=GARDE_JOURS, journal=print):
    """Ménage de <disque>\\_originaux : un
    original mis de côté part à la corbeille dès que l'enregistrement réparé
    a été effacé, ou au plus tard après `jours` jours. Avec lui partent ses
    sauvegardes (.VPrj, .edl, mesure .bak-…-avant-qsf) et sa fiche. Les
    restes (copie réparée gardée après un retour, fiche annulée, copie
    interrompue) partent après `jours` jours. Renvoie les fichiers envoyés à
    la corbeille."""
    lim = time.time() - jours * 86400
    jetes = []

    def jeter(chemins, raison):
        chemins = [p for p in chemins if p and os.path.exists(p)]
        if not chemins:
            return
        try:
            exporter._corbeille(chemins)
        except Exception as ex:
            journal(_j("j.reparer.menage_originaux_corbeille_impossible", a=ex, b=', '.join(chemins)))
            return
        jetes.extend(chemins)
        journal(_j("j.reparer.menage_originaux", a=raison, b=', '.join((os.path.basename(p) for p in chemins))))

    for d in _dossiers_originaux():
        if not os.path.isdir(d):
            continue
        for fp in glob.glob(os.path.join(glob.escape(d), "*.reparation.json")):
            f = donnees._json(fp)
            video = f.get("video", "")
            if video and os.path.exists(video) and os.path.getmtime(fp) >= lim:
                continue
            raison = (f"plus de {jours} jours" if video and os.path.exists(video)
                      else "enregistrement effacé")
            sauv = [s for s in f.get("sauvegardes", {}).values()
                    if os.path.dirname(s).lower() == d.lower() or s.endswith(SUFFIXE)]
            jeter([f.get("original")] + sauv + [fp], raison)
        restes = [p for motif in ("*.repare-*.*", "*.reparation-annulee.json", "*.qsf-en-cours.*")
                  for p in glob.glob(os.path.join(glob.escape(d), motif))]
        jeter([p for p in restes if os.path.getmtime(p) < lim], f"restes de plus de {jours} jours")
    return jetes


# ---------------------------------------------------------------- post-traitement
def auto(video, attente=ATTENTE_VRD):
    """Mode automatique (post-traitement d'Emby, avant Comskip et la mesure).
    Lignes « REPARER : … » pour le journal. Code 0 : sain, réparé, ou
    réparation sautée (le post-traitement continue sur l'original) ;
    code 1 : réparation en échec (l'original est intact)."""
    video = os.path.abspath(video)
    if not os.path.exists(video):
        print("REPARER : " + _j("j.reparer.video_introuvable", a=video))
        return 0
    t0 = time.time()
    f = _flux(video)
    diag = (f"{f['paquets']} images, {f['sauts']} trou(s) d'horodatage ({f['perdu_s']} s), "
            f"{f['reculs']} recul(s) [{time.time() - t0:.0f} s]")
    if not _abime(f):
        print("REPARER : " + _j("j.reparer.flux_sain", a=diag))
        return 0
    print("REPARER : " + _j("j.reparer.flux_abime", a=diag))
    refus = _refus(video)
    if refus:
        print("REPARER : " + _j("j.reparer.reparation_sautee", a=refus))
        return 0
    fin = time.time() + attente
    if exporter.videoredo_ouvert():
        print("REPARER : " + _j("j.reparer.videoredo_est_ouvert_attente", a=attente // 60))
        while exporter.videoredo_ouvert() and time.time() < fin:
            time.sleep(15)
        if exporter.videoredo_ouvert():
            print("REPARER : " + _j("j.reparer.reparation_sautee_videoredo_toujours"))
            return 0
    nom = os.path.splitext(os.path.basename(video))[0]
    try:
        fiche = qsf_et_echange(video, nom, auto=True, f_orig=f)
    except Exception as ex:
        print("REPARER : " + _j("j.reparer.reparation_echec_original_est", a=ex))
        return 1
    v = fiche["videoredo"]
    corr = "; ".join(f"{e['desc']} {e['valeur']}" for e in v.get("inhabituels", [])
                     if e.get("valeur") and not e.get("cache"))
    print("REPARER : " + _j("j.reparer.repare_images_original_garde", a=f"{time.time() - t0:.0f}", b=f['paquets'], c=fiche['flux_repare']['paquets'], d=f"{f['duree']:.0f}", e=f"{fiche['flux_repare']['duree']:.0f}", f=fiche['original']))
    if corr:
        print("REPARER : " + _j("j.reparer.videoredo", a=corr))
    return 0


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "auto":
        sys.exit(auto(sys.argv[2]))
    if len(sys.argv) >= 2 and sys.argv[1] == "menage":
        menage(journal=lambda m: print("REPARER : " + m))
        sys.exit(0)
    print("usage : reparer.py auto <video> | reparer.py menage")
    sys.exit(2)
