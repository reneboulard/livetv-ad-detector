"""Exportation sans pubs depuis l'outil : VideoReDo (option) ou ffmpeg
(export_ffmpeg.py, conversion en H.264).

- destination proposée : même chemin que l'enregistrement, dans la bibliothèque, en .mp4
  (comme les dossiers que le post-traitement synchronise avec robocopy) ;
- export sans fenêtre par l'automatisation COM de VideoReDo (rendu
  intelligent), d'abord sous un nom provisoire ;
- vérification : nombre d'images, puis concordance image par image au début,
  à la fin et de part et d'autre de chaque coupe ; le fichier ne prend son nom
  final que si tout concorde ;
- l'original (vidéo et fichiers qui l'accompagnent) peut ensuite être envoyé
  à la corbeille de Windows (récupérable), ou dans un dossier « à effacer »
  (réglage « corbeille », toujours le cas hors de Windows).
VideoReDo est une option (réglage « videoredo »).
"""
import ctypes
import glob
import os
import re
import shutil
import subprocess
import threading
import time
import uuid

import numpy as np

import bibliotheques
import donnees
import export_ffmpeg
import images
import langues

ICI = os.path.dirname(os.path.abspath(__file__))
VBS = os.path.join(ICI, "videoredo_export.vbs")
CSCRIPT = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "SysWOW64", "cscript.exe")
# Page de codes de la sortie de cscript : celle d'OEM de Windows (cp850 en
# français), même sans console (outil lancé par la tâche planifiée).
try:
    import ctypes
    OEM = f"cp{ctypes.windll.kernel32.GetOEMCP()}"
except (AttributeError, OSError):
    OEM = "cp850"
SOURCE = images.reglages.get("enregistrements")
BIBLIO = images.reglages.get("bibliotheque")
# Émissions regardées puis effacées : non synchronisées par le post-traitement
EXCLUES = [e.lower() for e in images.reglages.get("synchro_exclusions")]
PROFIL_DEFAUT = "MP4"
FFMPEG = "ffmpeg"          # « profil » de la conversion par ffmpeg
EXT = {"MP4": ".mp4", "Matroska MKV": ".mkv", "Transport Stream": ".ts", "M2TS": ".m2ts"}
TOL = 1.5          # écart de luminosité moyen toléré sur une séquence (0-255)
W, H = images.W, images.H

_travaux = {}      # nom -> état de l'export en cours ou terminé
_verrou = threading.Lock()
_profils = []


# ---------------------------------------------------------------- utilitaires
def _meta(nom):
    return donnees._json(os.path.join(donnees.MES, nom + ".json"))


def videoredo_actif():
    return os.name == "nt" and images.reglages.get("videoredo")


def videoredo_ouvert():
    if not videoredo_actif():
        return False
    r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq VideoReDo6.exe", "/FO", "CSV", "/NH"],
                       capture_output=True, text=True)
    return "VideoReDo6.exe" in r.stdout


def _pids_videoredo():
    if not videoredo_actif():
        return set()
    r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq VideoReDo6.exe", "/FO", "CSV", "/NH"],
                       capture_output=True, text=True)
    return {int(m) for m in re.findall(r'"VideoReDo6\.exe","(\d+)"', r.stdout)}


def _est_ffmpeg(profil):
    return profil == FFMPEG or profil.startswith(FFMPEG + ":")


def _nom_ffmpeg(profil):
    """« ffmpeg:nvenc » -> « nvenc » ; « ffmpeg » -> None (profil par défaut)."""
    return profil.split(":", 1)[1] if ":" in profil else None


def profils_ffmpeg():
    return [FFMPEG + ":" + k for k in export_ffmpeg.profils()]


def profils():
    """Profils d'exportation de VideoReDo (lus une fois, sans fenêtre), puis ceux de ffmpeg."""
    global _profils
    if not videoredo_actif():
        return profils_ffmpeg()
    if not _profils:
        if videoredo_ouvert():
            return [PROFIL_DEFAUT] + profils_ffmpeg()
        r = subprocess.run([CSCRIPT, "//nologo", VBS], capture_output=True, text=True, encoding=OEM, errors="replace", timeout=120)
        _profils = [l[7:].strip() for l in r.stdout.splitlines() if l.startswith("PROFIL ")]
    return (_profils or [PROFIL_DEFAUT]) + profils_ffmpeg()


_verrou_essai = threading.Lock()


def tester_profil(profil, nom=None):
    """Essai d'un profil d'encodage sur 30 s d'un enregistrement (celui ouvert
    dans la page, sinon le premier dont la vidéo existe)."""
    if any(t.get("etat") == "en cours" for t in _travaux.values()):
        raise ValueError("un export est en cours : attendez qu'il soit terminé")
    if not _verrou_essai.acquire(blocking=False):
        raise ValueError("un essai de profil est déjà en cours")
    try:
        noms = [nom] if nom else []
        noms += [e["nom"] for e in donnees.liste() if e["nom"] != nom]
        for n in noms:
            try:
                r = donnees.charger(n)
            except Exception:
                continue
            if r.get("video") and os.path.exists(r["video"]):
                res = export_ffmpeg.essai(r["video"], r["_mean"], r["fps"], profil, _cote, TOL)
                res["enregistrement"] = n
                return res
        raise ValueError("aucun enregistrement mesuré dont la vidéo existe : impossible d'essayer")
    finally:
        _verrou_essai.release()


def proposition(nom):
    """Destination proposée et état de l'enregistrement pour l'export."""
    r = donnees.charger(nom)
    video = r["video"]
    if not video:
        raise ValueError("vidéo introuvable")
    import matin
    vprj = matin.projet_valide(nom, video)
    valide = bool(vprj)
    meta = _meta(nom)
    orig = meta.get("video", "") or video
    exclue = any(e in orig.lower() for e in EXCLUES)
    # Ancienne destination (enregistrements -> bibliotheque, même chemin) :
    # gardée comme choix proposé quand une bibliothèque y mène.
    ancienne = (BIBLIO + os.path.splitext(orig[len(SOURCE):])[0] + ".mp4"
                if not donnees.ESSAI and BIBLIO and SOURCE and orig.upper().startswith(SOURCE.upper()) else "")
    libs, i, rel, genre = bibliotheques.choix(video, orig, meta, ancienne)
    dest = libs[i]["destination"] if libs else (ancienne or os.path.splitext(video)[0] + ".mp4")
    estimation = os.path.getsize(video) if os.path.exists(video) else 0
    if vprj and estimation:
        try:
            garde = _images_gardees(vprj, r["fps"], len(r["_mean"]))
            estimation = int(estimation * sum(b - a + 1 for a, b in garde) / max(len(r["_mean"]), 1))
        except Exception:
            pass
    _cibles[nom] = {"proposees": [x["destination"] for x in libs], "estimation": estimation,
                    "rel": rel, "video": video}
    pv = os.path.join(donnees.VER, nom + ".VPrj")
    integre = os.path.exists(pv) and vprj and os.path.getmtime(vprj) <= os.path.getmtime(pv) + 1
    mc = _mis_de_cote(dest)
    return {"destination": dest, "exclue": exclue, "valide": valide,
            "bibliotheques": libs, "choix": i, "genre": genre, "relatif": rel,
            "estimation": estimation, "verification": verifier_destination(nom, dest),
            "a_verifier": mc if os.path.exists(mc) else None,
            "integre": bool(integre), "video": video,
            "dossier_existe": os.path.isdir(os.path.dirname(dest)),
            "grille": bool(images.grille.filtre(r["fps"])),
            "existe": os.path.exists(dest),
            "profil": PROFIL_DEFAUT if videoredo_actif() and not images.grille.filtre(r["fps"]) else FFMPEG + ":" + export_ffmpeg.resoudre()[0],
            "profil_ffmpeg": FFMPEG + ":" + export_ffmpeg.resoudre()[0],
            "videoredo_ouvert": videoredo_ouvert(),
            "fichiers_original": [os.path.basename(p) for p in fichiers_original(video)],
            "corbeille": options_corbeille(video, garder=[etat(nom).get("fichier")],
                                           copie=copie_sans_pub(nom))}


_cibles = {}       # nom -> destinations proposées, taille estimée, chemin d'Emby


def verifier_destination(nom, destination, langue="fr"):
    """Disque, dossier, écriture, espace : avant l'export (champ modifié)."""
    c = _cibles.get(nom)
    if c is None:
        proposition(nom)
        c = _cibles[nom]
    return bibliotheques.verifier(destination, c["proposees"], c["estimation"], langue)


def fichiers_original(video):
    """La vidéo et ce qui l'accompagne dans le dossier d'enregistrement."""
    base = os.path.splitext(video)[0]
    out = [p for p in glob.glob(glob.escape(base) + ".*") + glob.glob(glob.escape(base) + "-thumb.*")
           if os.path.isfile(p)]
    return sorted(set(out))


# ---------------------------------------------------------------- vérification
def _projet(nom, video):
    import matin
    return matin.projet_valide(nom, video)


def _images_gardees(vprj, fps, n):
    import detect
    pauses = sorted((int(round(s * fps)), min(int(round(e * fps)) - 1, n - 1))
                    for s, e in detect.read_vprj(vprj))
    garde, k = [], 0
    for a, b in pauses:
        if a > k:
            garde.append((k, a - 1))
        k = max(k, b + 1)
    if k < n:
        garde.append((k, n - 1))
    return garde


def _nb_images(fichier):
    ffprobe = images.reglages.ffprobe()
    r = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-count_packets",
                        "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", fichier],
                       capture_output=True, text=True, timeout=1800)
    return int(r.stdout.strip().split(",")[0])


def _fenetre(fichier, t, nb):
    """Décode `nb` images à partir de t (s) : (luminosités, temps des images).
    Aucune image (fenêtre vide ou au-delà de la fin) : tableaux vides."""
    if nb <= 0:
        return np.zeros(0, np.float32), []
    try:
        r = subprocess.run([images.FFMPEG, "-hide_banner", "-loglevel", "info",
                            "-ss", f"{max(0.0, t):.3f}", "-copyts", "-i", fichier, "-frames:v", str(nb),
                            "-vf", f"scale={W}:{H}:flags=fast_bilinear,format=gray,showinfo",
                            "-vsync", "passthrough", "-an", "-f", "rawvideo", "pipe:1"],
                           capture_output=True, timeout=300)
    except subprocess.TimeoutExpired:
        # jonction non vérifiable (elle sera « décalée ») : l'export est alors
        # mis « à vérifier », jamais perdu (cas d'un film de près de 3 h, 2026-12-13)
        return np.zeros(0, np.float32), []
    g = np.frombuffer(r.stdout, np.uint8)
    k = len(g) // (W * H)
    if k == 0:
        return np.zeros(0, np.float32), []
    m = g[:k * W * H].reshape(k, -1).mean(1).astype(np.float32)
    # « pts_time » n'a que 6 chiffres : au-delà de 10 000 s il est arrondi à
    # 0,1 s et les positions calculées n'existent plus (fausse alerte de la
    # jonction « fin » sur un export de 2:51:44, 2026-12-17 ; même piège
    # qu'export_ffmpeg.temps_images). On lit le compteur entier « pts » et sa
    # base de temps ; à défaut, l'ancienne lecture.
    base = re.search(rb"config in time_base:\s*(\d+)/(\d+)", r.stderr)
    ts = ([int(x) * int(base.group(1)) / int(base.group(2))
           for x in re.findall(rb" pts:\s*(-?\d+)", r.stderr)][:k]
          if base else
          [float(x) for x in re.findall(rb"pts_time:\s*([-\d.]+)", r.stderr)][:k])
    return m, ts


COTE = 30          # images comparées de chaque côté d'une jonction
IDENTIQUE = 0.02   # écart moyen sous lequel les images sont considérées identiques
DECALAGES = (-3, -2, -1, 1, 2, 3)


def _cote(vu, mean, src0, sens):
    """Compare les images vues à mean[src0...] (sens +1 : src0 est la 1re ;
    sens -1 : src0 est la dernière). Retourne (écart, décalage le plus probable).
    Accepté si identique, ou nettement meilleur que tout décalage de ±1 à ±3."""
    L, N = len(vu), len(mean)

    def e(s):
        a = src0 + s if sens > 0 else src0 + s - L + 1
        if a < 0 or a + L > N:
            return None
        return float(np.abs(vu - np.asarray(mean[a:a + L], np.float32)).mean())
    e0 = e(0)
    autres = {s: x for s in DECALAGES if (x := e(s)) is not None}
    meilleur = min(autres, key=autres.get) if autres else None
    # Verdicts : « exact », « décalé » (un décalage concorde nettement mieux)
    # ou « indécidable » (image presque fixe ou fondu lent : les images réencodées
    # près d'une coupe varient un peu, et les voisines se ressemblent trop).
    if e0 is None:
        return float("inf"), meilleur, "décalé"
    if e0 <= IDENTIQUE:
        return e0, 0, "exact"
    if L < 5:      # bout trop court pour départager les décalages (ex. dernière image)
        return e0, 0, "exact" if e0 <= TOL else "décalé"
    if e0 <= TOL and all(x > 2 * e0 for x in autres.values()):
        return e0, 0, "exact"
    if meilleur is not None and autres[meilleur] < 0.5 * e0 and autres[meilleur] <= TOL:
        return e0, meilleur, "décalé"
    if e0 > TOL:
        return e0, meilleur, "décalé"
    return e0, 0, "indécidable"


def _fenetre_couvrant(fichier, t_zero, fps, lo, hi, n, marge=10):
    """Images lo..hi de l'export (positions), avec leurs positions réelles.
    ffmpeg peut démarrer plus tard que demandé (image clé suivante) : la
    marge est agrandie jusqu'à ce que lo et hi soient décodées."""
    hi = min(hi, n - 1)
    if hi < lo:      # jonction au-delà de la fin de l'export (images manquantes)
        return np.zeros(0, np.float32), []
    # Marge plafonnée à MARGE_MAX_S : sans plafond, la relecture (60 s, puis ×4
    # à chaque essai) finissait par décoder tout le film depuis le début
    # (film de 288 876 images, plus de 300 s : export perdu).
    plafond = max(marge, int(MARGE_MAX_S * fps))
    for _ in range(6):
        debut = max(0, lo - marge)
        m, ts = _fenetre(fichier, t_zero + debut / fps, hi - debut + 6)
        idx = [int(round((t - t_zero) * fps)) for t in ts]
        if lo in idx and hi in idx:
            return m, idx
        if marge >= plafond:
            break
        marge = min(marge * 4, plafond)
    return m, idx


MARGE_MAX_S = 180   # au plus 3 min décodées avant une jonction


def verifier_export(fichier, mean, fps, garde):
    """Nombre d'images, puis concordance image par image de part et d'autre
    de chaque jonction (début, chaque coupe, fin) : la bonne image doit être
    exactement à sa place, un décalage d'une seule image est détecté."""
    attendu = sum(b - a + 1 for a, b in garde)
    n = _nb_images(fichier)
    res = {"images_attendues": attendu, "images_exportees": n, "jonctions": [], "ok": n == attendu}
    _, t0s = _fenetre(fichier, 0, 1)
    t_zero = t0s[0] if t0s else 0.0
    P = 0
    for j, (a, b) in enumerate(garde):
        L = b - a + 1
        if j == 0:
            points = [("début", 0, None, a, 0)]
        else:
            pa, pb = garde[j - 1]
            points = [(f"coupe {j}", P, pb, a, pb - pa + 1)]
        if j == len(garde) - 1:
            points.append(("fin", P + L, b, None, L))
        for nomp, pos, fin_av, deb_ap, long_av in points:
            def juger(marge):
                m, idx = _fenetre_couvrant(fichier, t_zero, fps, max(0, pos - COTE), pos + COTE - 1, n, marge)
                ecarts, decal, verdicts = [], 0, []
                if fin_av is not None:                    # images avant la jonction
                    k = min(COTE, long_av)
                    if pos - k in idx and pos - 1 in idx:
                        i = idx.index(pos - k)
                        e0, d, v = _cote(m[i:i + k], mean, fin_av, -1)
                    else:
                        e0, d, v = float("inf"), None, "décalé"
                    ecarts.append(e0); verdicts.append(v); decal = decal or d
                if deb_ap is not None:                    # images après la jonction
                    k = min(COTE, n - pos, garde[j][1] - deb_ap + 1)
                    if pos in idx:
                        i = idx.index(pos)
                        e0, d, v = _cote(m[i:i + k], mean, deb_ap, +1)
                    else:
                        e0, d, v = float("inf"), None, "décalé"
                    ecarts.append(e0); verdicts.append(v); decal = decal or d
                # Bonne jonction : aucun côté décalé, et au moins un côté exact
                # (un seul côté au début et à la fin du fichier).
                ok = "décalé" not in verdicts and ("exact" in verdicts or len(verdicts) == 1)
                return {"point": nomp, "position": pos,
                        "ecart": round(max(ecarts), 3),
                        "decalage_trouve": decal if not ok else 0,
                        "indecidable": "indécidable" in verdicts,
                        "ok": bool(ok)}
            jo = premier = juger(10)
            # Relecture avant de conclure : un saut direct (-ss) près de la jonction
            # peut donner des temps d'image faux de quelques images (cas observé, coupe 3 :
            # 2 images) alors que l'export est exact. On relit en partant de plus loin
            # (10 s, puis 60 s avant) et en décodant en continu jusqu'à la jonction.
            for marge in (int(10 * fps), int(60 * fps)):
                if jo["ok"]:
                    break
                jo = juger(marge)
                jo["relu"] = True
                jo["premiere_lecture"] = {"ecart": premier["ecart"], "decalage_trouve": premier["decalage_trouve"]}
            res["jonctions"].append(jo)
            res["ok"] = res["ok"] and jo["ok"]
        P += L
    return res


# ---------------------------------------------------------------- export
def etat(nom):
    with _verrou:
        return dict(_travaux.get(nom, {"etat": "aucun"}))


def lancer(nom, destination, profil, creer_dossier=False):
    """Démarre l'export en arrière-plan ; l'état se lit avec etat(nom).
    Un dossier manquant qui n'est pas celui d'une destination proposée (faute
    de frappe ?) n'est créé qu'avec creer_dossier."""
    p = proposition(nom)
    if not p["valide"]:
        raise ValueError("enregistrez d'abord les pauses : il n'y a pas de .VPrj validé")
    ff = _est_ffmpeg(profil)
    if ff:
        export_ffmpeg.resoudre(_nom_ffmpeg(profil))       # profil inconnu : refusé tout de suite
    if not ff and p["grille"]:
        raise ValueError("cette émission est à 24 images/s : VideoReDo ne la lit pas bien, "
                         "choisissez un profil ffmpeg")
    if not ff and not videoredo_actif():
        raise ValueError("VideoReDo est désactivé : choisissez un profil ffmpeg")
    if ff and not destination.strip().strip('"').lower().endswith((".mp4", ".mkv")):
        raise ValueError("avec ffmpeg, la destination doit finir par .mp4 ou .mkv")
    if not ff and p["videoredo_ouvert"]:
        raise ValueError("VideoReDo est ouvert : fermez-le avant d'exporter "
                         "(l'automatisation pourrait le fermer sans sauvegarder)")
    destination = os.path.abspath(destination.strip().strip('"'))
    if not destination.lower().endswith(tuple(set(EXT.values()))):
        raise ValueError("la destination doit finir par .mp4, .mkv, .ts ou .m2ts")
    if os.path.exists(destination):
        raise ValueError(f"le fichier existe déjà : {destination}")
    if os.path.abspath(destination).lower() == os.path.abspath(p["video"]).lower():
        raise ValueError("la destination est l'enregistrement lui-même")
    v = verifier_destination(nom, destination)
    if v["erreurs"]:
        raise ValueError(" ; ".join(v["erreurs"]))
    if not v["dossier_existe"] and not v.get("conforme") and not creer_dossier:
        raise ValueError(f"le dossier {v['manque']} n'existe pas : confirmez sa création "
                         "(ou corrigez la destination)")
    with _verrou:
        if any(t.get("etat") == "en cours" for t in _travaux.values()):
            raise ValueError("un export est déjà en cours")
        _travaux[nom] = {"etat": "en cours", "pourcent": 0, "etape": "préparation",
                         "destination": destination, "debut": time.time(),
                         "relatif": _cibles[nom]["rel"]}
    threading.Thread(target=_exporter, args=(nom, destination, profil), daemon=True).start()
    return etat(nom)


# Éléments du rapport de VideoReDo vus dans un export normal ; tout autre
# élément (ex. une correction du flux) est signalé comme inhabituel.
RAPPORT_CONNUS = {"OutputType", "OutputDurationSecs", "OutputDuration", "OutputSizeMB",
                  "OutputSceneCount", "VideoOutputFrameCount", "AudioOutputFrameCount",
                  "ProcessingTimeSecs", "ProcessedFramePerSec", "ActualVideoBitrate",
                  "lkfs_values", "audio_level_changes"}
RAPPORTS = os.path.join(donnees.ESSAI, "rapports_export") if donnees.ESSAI \
    else images.reglages.donnees_outil("rapports_export")


def _elements_rapport(xml):
    """Tous les éléments du rapport : [{tag, desc, valeur, cache}]."""
    import html
    out = []
    corps = re.sub(r"^\s*<VRDOutputInfo\b[^>]*>|</VRDOutputInfo>\s*$", "", xml.strip())
    for m in re.finditer(r"<(\w+)([^>]*?)(?:/>|>(.*?)</\1>)", corps, re.S):
        tag, attrs, val = m.group(1), m.group(2), m.group(3) or ""
        desc = re.search(r'desc="([^"]*)"', attrs)
        val = re.sub(r"<[^>]+>", " ", val)          # contenu imbriqué : texte seulement
        out.append({"tag": tag, "desc": html.unescape(desc.group(1)).rstrip(" :") if desc else tag,
                    "valeur": " ".join(html.unescape(val).split()),
                    "cache": 'hidden="1"' in attrs})
    return out


def _rapport_videoredo(xml):
    """Rapport de fin d'export de VideoReDo (OutputGetCompletedInfo)."""
    def val(tag, f=float):
        m = re.search(rf"<{tag}\b[^>]*>([^<]*)</{tag}>", xml)
        try:
            return f(m.group(1)) if m else None
        except ValueError:
            return None
    elements = _elements_rapport(xml)
    inhabituels = [e for e in elements if e["tag"] not in RAPPORT_CONNUS
                   or (e["tag"] in ("lkfs_values", "audio_level_changes") and e["valeur"])]
    return {"brut": xml, "elements": elements, "inhabituels": inhabituels,
            "images": val("VideoOutputFrameCount", int),
            "trames_audio": val("AudioOutputFrameCount", int),
            "scenes": val("OutputSceneCount", int),
            "duree_s": val("OutputDurationSecs", int),
            "taille_mo": val("OutputSizeMB", int),
            "traitement_s": val("ProcessingTimeSecs", int),
            "debit_mbps": val("ActualVideoBitrate")}


def _dossier_provisoire(destination):
    """<racine du disque>\\_export_outil (ex. D:\\_export_outil), hors des
    dossiers de bibliothèque ; en mode essai, dans le dossier d'essai."""
    if donnees.ESSAI:
        d = os.path.join(donnees.ESSAI, "_export_outil")
    elif os.name == "nt":
        d = os.path.join(os.path.splitdrive(os.path.abspath(destination))[0] + os.sep, "_export_outil")
    else:
        d = _provisoire_linux(destination)
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        d = os.path.dirname(destination)
    return d


def _provisoire_linux(destination):
    """Hors de Windows : <bibliotheque>/_export_outil s'il est sur le même
    système de fichiers que la destination (simple renommage à la fin) ;
    sinon _export_outil à la racine de la bibliothèque choisie, caché à Emby
    par un fichier .ignore."""
    def dev(p):
        p = bibliotheques._premier_existant(p)
        try:
            return os.stat(p).st_dev if p else None
        except OSError:
            return None
    cible = dev(os.path.dirname(os.path.abspath(destination)))
    b = images.reglages.get("bibliotheque")
    if b and dev(b) == cible:
        return os.path.join(b, "_export_outil")
    for lib in bibliotheques.liste():
        for racine in lib["dossiers"]:
            if bibliotheques._dans(racine, destination) and os.path.isdir(racine):
                d = os.path.join(racine, "_export_outil")
                try:
                    os.makedirs(d, exist_ok=True)
                    open(os.path.join(d, ".ignore"), "a").close()
                except OSError:
                    pass
                return d
    return os.path.join(b, "_export_outil")


def _vers(src, dest):
    """Renommage, ou déplacement si les deux ne sont pas sur le même disque."""
    try:
        os.replace(src, dest)
    except OSError:
        if os.path.exists(dest):
            raise
        shutil.move(src, dest)


def _accompagner(nom, video, dest, rel):
    """Fichiers d'accompagnement copiés après un export accepté ; une erreur
    ici ne change rien à l'export."""
    try:
        a = bibliotheques.accompagnement(video, dest, rel or bibliotheques.relatif(video))
    except Exception as ex:
        a = {"copies": [], "gardes": [], "ecartes": [], "erreur": f"{ex}"}
    _maj(nom, accompagnement=a)
    return a


def _maj(nom, **kw):
    with _verrou:
        _travaux[nom].update(kw)


def _mis_de_cote(destination):
    """Chemin du fichier « à vérifier » correspondant à une destination."""
    racine, ext = os.path.splitext(os.path.basename(destination))
    return os.path.join(_dossier_provisoire(destination), racine + ".a-verifier" + ext)


def a_verifier(nom, destination=None):
    """Export mis de côté (« à vérifier ») de cet enregistrement, s'il existe :
    {"fichier", "destination"}. Retrouvé aussi après un redémarrage de l'outil."""
    t = etat(nom)
    if t.get("etat") == "à vérifier" and os.path.exists(t.get("fichier", "")):
        return {"fichier": t["fichier"], "destination": destination or t.get("destination")}
    dest = destination or proposition(nom)["destination"]
    f = _mis_de_cote(dest)
    return {"fichier": f, "destination": dest} if os.path.exists(f) else None


def deplacer_vers_bibliotheque(nom, destination=None):
    """L'usager a regardé l'export « à vérifier » et l'accepte : il va à sa
    destination (jamais d'écrasement) et compte ensuite comme un export vérifié
    (le bouton « original à la corbeille » devient possible)."""
    with _verrou:
        if any(t.get("etat") == "en cours" for t in _travaux.values()):
            raise ValueError("un export est en cours : attendez la fin")
    av = a_verifier(nom, destination)
    if not av:
        raise ValueError("aucun export « à vérifier » trouvé pour cet enregistrement")
    src = av["fichier"]
    dest = os.path.abspath((av["destination"] or "").strip().strip('"'))
    if ".a-verifier" not in os.path.basename(src):
        raise ValueError(f"fichier inattendu : {src}")
    if os.path.splitext(src)[1].lower() != os.path.splitext(dest)[1].lower():
        raise ValueError("la destination doit garder l'extension de l'export "
                         f"({os.path.splitext(src)[1]})")
    if os.path.exists(dest):
        raise ValueError(f"le fichier existe déjà : {dest} (l'outil n'écrase jamais)")
    dossier = os.path.dirname(dest)
    cree = not os.path.isdir(dossier)
    os.makedirs(dossier, exist_ok=True)
    if os.path.splitdrive(src)[0].lower() == os.path.splitdrive(dest)[0].lower():
        os.replace(src, dest)                  # même disque : simple renommage
    else:
        shutil.move(src, dest)
    with _verrou:
        t = dict(_travaux.get(nom, {}))
        t.update(etat="terminé", fichier=dest, destination=dest, accepte_par_usager=True,
                 deplace_de=src)
        _travaux[nom] = t
    c = _cibles.get(nom)
    if c is None:
        proposition(nom)
        c = _cibles[nom]
    a = _accompagner(nom, c["video"], dest, c["rel"])
    _script_export(nom, c["video"], dest)
    return {"fichier": dest, "dossier_cree": cree, "accompagnement": a, "etat": etat(nom)}


# ---------------------------------------------------------------- regarder
_t_zero = {}       # fichier exporté -> temps de sa première image


def _export_a_regarder(nom):
    """Fichier exporté à regarder : l'export « à vérifier » (ou celui qu'on vient de faire)."""
    t = etat(nom)
    if t.get("etat") in ("à vérifier", "terminé") and os.path.exists(t.get("fichier", "")):
        return t["fichier"], t
    av = a_verifier(nom)
    if not av:
        raise ValueError("aucun export à regarder pour cet enregistrement")
    return av["fichier"], t


def points_export(nom):
    """Jonctions de l'export (début, coupes, fin) avec leur position et, si la
    vérification est connue, son verdict."""
    fichier, t = _export_a_regarder(nom)
    r = donnees.charger(nom)
    garde = _images_gardees(_projet(nom, r["video"]), r["fps"], len(r["_mean"]))
    verdicts = {j["point"]: j for j in (t.get("verification") or {}).get("jonctions", [])}
    pts, P = [], 0
    for j, (a, b) in enumerate(garde):
        if j:
            pts.append({"point": f"coupe {j}", "position": P})
        P += b - a + 1
    pts = [{"point": "début", "position": 0}] + pts + [{"point": "fin", "position": P}]
    for p in pts:
        v = verdicts.get(p["point"])
        p["ok"] = None if v is None else v["ok"]
        p["temps_export"] = round(p["position"] / r["fps"], 2)
    v = t.get("verification") or {}
    return {"fichier": fichier, "fps": r["fps"], "points": pts,
            "images_attendues": P, "images_exportees": v.get("images_exportees"),
            "videoredo_inhabituels": ((v.get("videoredo") or {}).get("inhabituels") or [])}


def images_export(nom, position, avant=6, apres=6):
    """Images de l'export autour d'une position (n° d'image dans l'export) et,
    pour chacune, l'image de l'original qui devrait s'y trouver.
    Les images de l'export sont repérées par leur temps, en décodant en continu
    depuis 20 s avant (un saut direct peut fausser les temps de quelques images) ;
    leur luminosité est comparée à celle mesurée sur l'original."""
    fichier, _ = _export_a_regarder(nom)
    r = donnees.charger(nom)
    fps, mean = r["fps"], r["_mean"]
    garde = _images_gardees(_projet(nom, r["video"]), fps, len(mean))
    src = []                                     # position dans l'export -> n° de l'original
    for a, b in garde:
        src.extend(range(a, b + 1))
    position = int(position)
    lo, hi = max(0, position - int(avant)), position + int(apres) - 1
    if fichier not in _t_zero:
        _, t0 = _fenetre(fichier, 0, 1)
        _t_zero[fichier] = t0[0] if t0 else 0.0
    tz = _t_zero[fichier]
    dc = os.path.join(donnees.CACHE, "export-" + donnees.nom_dossier(nom))
    os.makedirs(dc, exist_ok=True)
    cle = f"{int(os.path.getmtime(fichier))}-{lo}-{hi}"
    for f in glob.glob(os.path.join(dc, "*.jpg")):
        if not os.path.basename(f).startswith(cle):
            os.remove(f)
    t1, t2 = tz + (lo - 0.5) / fps, tz + (hi + 0.5) / fps
    depart = max(0.0, t1 - 20)
    with donnees.ffmpeg_limite():
        pr = subprocess.run(
            [images.FFMPEG, "-hide_banner", "-loglevel", "info",
             "-ss", f"{depart:.3f}", "-t", f"{t2 - depart + 2:.3f}",   # sans -t, ffmpeg lirait jusqu'à la fin
             "-copyts", "-i", fichier, "-an",
             "-filter_complex",
             f"[0:v:0]select='between(t,{t1:.6f},{t2:.6f})',showinfo,split=2[g][c];"
             f"[g]scale={W}:{H}:flags=fast_bilinear,format=gray[go];"
             f"[c]scale={images.AFF_L}:-2[co]",
             "-map", "[go]", "-vsync", "passthrough", "-f", "rawvideo", "pipe:1",
             "-map", "[co]", "-vsync", "passthrough", "-q:v", "3",
             os.path.join(dc, cle + "-%04d.jpg")],
            capture_output=True, timeout=300)
    g = np.frombuffer(pr.stdout, np.uint8)
    # temps exacts : « pts_time » est arrondi à 0,1 s au-delà de 10 000 s
    # (voir _fenetre) ; le comptateur entier « pts » garde la précision
    base = re.search(rb"config in time_base:\s*(\d+)/(\d+)", pr.stderr)
    ts = ([int(x) * int(base.group(1)) / int(base.group(2))
           for x in re.findall(rb" pts:\s*(-?\d+)", pr.stderr)]
          if base else
          [float(x) for x in re.findall(rb"pts_time:\s*([-\d.]+)", pr.stderr)])
    jpgs = sorted(glob.glob(os.path.join(dc, cle + "-*.jpg")))
    k = min(len(g) // (W * H), len(ts), len(jpgs))
    lum = g[:k * W * H].reshape(k, -1).mean(1) if k else []
    url = lambda p: "/img/" + os.path.basename(dc) + "/" + os.path.basename(p)
    vus = {}
    for i in range(k):
        vus[int(round((ts[i] - tz) * fps))] = (url(jpgs[i]), float(lum[i]))
    # Images de l'original attendues (deux morceaux non contigus autour d'une coupe)
    attendus = [src[p] for p in range(lo, hi + 1) if p < len(src)]
    orig = {}
    if attendus:
        morceaux, deb = [], attendus[0]
        for x, y in zip(attendus, attendus[1:] + [None]):
            if y != x + 1:
                morceaux.append((deb, x)); deb = y
        dco = os.path.basename(donnees.dossier_cache(nom))
        for a, b in morceaux:
            for n_, _ in donnees.bande(nom, a, b):
                orig[n_] = f"/img/{dco}/{n_:07d}.jpg"
    lignes = []
    for p in range(lo, hi + 1):
        s = src[p] if p < len(src) else None
        v = vus.get(p)
        e = None if (v is None or s is None) else abs(v[1] - float(mean[s]))
        lignes.append({"position": p, "temps": round(p / fps, 3),
                       "export": v[0] if v else None,
                       "original": orig.get(s) if s is not None else None, "n_original": s,
                       "ecart": None if e is None else round(e, 2),
                       "egal": None if e is None else bool(e <= TOL),
                       "coupe": p == position})
    return {"position": position, "lignes": lignes}


def _conclure(nom, v, provisoire, destination, tmp, nom_f, ext, fps, duree_export, video=None):
    """Fichier vérifié -> destination ; sinon mis de côté, hors bibliothèque."""
    taille = os.path.getsize(provisoire)
    if v["ok"]:
        _vers(provisoire, destination)
        final = destination
        if video:
            _accompagner(nom, video, destination, etat(nom).get("relatif"))
    else:
        final = os.path.join(tmp, nom_f + ".a-verifier" + ext)
        if os.path.exists(final):
            os.remove(final)
        os.replace(provisoire, final)
    _maj(nom, etat="terminé" if v["ok"] else "à vérifier", fichier=final,
         verification=v, duree_export_s=duree_export, taille=taille,
         duree_s=round(v["images_exportees"] / fps, 1))
    if v["ok"]:
        _script_export(nom, video, destination)


def _script_export(nom, video, fichier):
    """Script « apres_export.py » de l'utilisateur, s'il existe (scripts_usager.py)."""
    import scripts_usager
    scripts_usager.declencher("export", video or nom, export=fichier)


def _exporter(nom, destination, profil):
    provisoire = None
    verification = False     # l'export est fait : ne plus jamais l'effacer
    try:
        r = donnees.charger(nom)
        video, fps, mean = r["video"], r["fps"], r["_mean"]
        vprj = _projet(nom, video)
        garde = _images_gardees(vprj, fps, len(mean))
        dossier = os.path.dirname(destination)
        cree = not os.path.isdir(dossier)
        os.makedirs(dossier, exist_ok=True)
        racine, ext = os.path.splitext(destination)
        # Fichier provisoire hors des dossiers de la bibliothèque (sinon Emby
        # l'ajoute pendant l'export), sur le même disque pour un simple renommage
        tmp = _dossier_provisoire(destination)
        nom_f = os.path.splitext(os.path.basename(destination))[0]
        provisoire = os.path.join(tmp, nom_f + ".export-en-cours" + ext)
        if os.path.exists(provisoire):
            os.remove(provisoire)
        if _est_ffmpeg(profil):
            _maj(nom, dossier_cree=cree)
            t0 = time.time()
            infos = export_ffmpeg.convertir(
                video, garde, fps, len(mean), provisoire,
                lambda etape, pc: _maj(nom, etape=etape, pourcent=pc), profil=_nom_ffmpeg(profil))
            duree_export = round(time.time() - t0)
            verification = True
            v = export_ffmpeg.verifier(provisoire, mean, garde, _cote, TOL,
                                       lambda pc: _maj(nom, etape="vérification image par image",
                                                       pourcent=pc))
            v["ffmpeg"] = infos
            return _conclure(nom, v, provisoire, destination, tmp, nom_f, ext, fps, duree_export, video)
        avant = _pids_videoredo()
        _maj(nom, etape="export VideoReDo", dossier_cree=cree)
        t0 = time.time()
        pr = subprocess.Popen([CSCRIPT, "//nologo", VBS, vprj, provisoire, profil],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                              encoding=OEM, errors="replace")
        derniere, info = "", {}
        for ligne in pr.stdout:
            ligne = ligne.strip()
            if ligne.startswith("P "):
                _maj(nom, pourcent=int(ligne[2:] or 0))
            elif ligne.startswith("INFO "):
                info = _rapport_videoredo(ligne[5:])
            elif ligne:
                derniere = ligne
        pr.wait(timeout=7200)
        # instance invisible restée ouverte après une erreur : seulement la nôtre
        for pid in _pids_videoredo() - avant:
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
        if pr.returncode != 0 or not os.path.exists(provisoire):
            raise RuntimeError(derniere or f"VideoReDo a échoué (code {pr.returncode})")
        duree_export = round(time.time() - t0)
        verification = True
        _maj(nom, etape="vérification image par image", pourcent=100)
        v = verifier_export(provisoire, mean, fps, garde)
        v["videoredo"] = info
        if info.get("brut"):        # conservé pour examen (ex. corrections du flux)
            try:
                os.makedirs(RAPPORTS, exist_ok=True)
                with open(os.path.join(RAPPORTS, time.strftime("%Y%m%d-%H%M%S ") +
                                       donnees.nom_dossier(nom)[:80] + ".xml"),
                          "w", encoding="utf-8") as f:
                    f.write(info["brut"])
            except OSError:
                pass
        if info.get("images") is not None and info["images"] != v["images_attendues"]:
            v["ok"] = False
        _conclure(nom, v, provisoire, destination, tmp, nom_f, ext, fps, duree_export, video)
    except Exception as ex:
        if verification and provisoire and os.path.exists(provisoire):
            # Vérification impossible : l'export est gardé « à vérifier »
            # (👁 Regarder, puis 📂 Déplacer), hors de la bibliothèque.
            final = os.path.join(tmp, nom_f + ".a-verifier" + ext)
            try:
                if os.path.exists(final):
                    os.remove(final)
                os.replace(provisoire, final)
                attendu = sum(b - a + 1 for a, b in garde)
                _maj(nom, etat="à vérifier", fichier=final, taille=os.path.getsize(final),
                     duree_export_s=duree_export, duree_s=round(attendu / fps, 1),
                     erreur=f"vérification impossible : {ex}",
                     verification={"ok": False, "jonctions": [], "images_attendues": attendu,
                                   "images_exportees": None, "erreur": f"{ex}"})
                return
            except OSError:
                pass
        _maj(nom, etat="erreur", erreur=f"{ex}")
        if not verification and provisoire and os.path.exists(provisoire):
            try:
                os.remove(provisoire)
            except OSError:
                pass


# ---------------------------------------------------------------- corbeille
# Sans réglage « corbeille » sous Windows : la corbeille de Windows. Sinon un
# dossier « à effacer » : chaque envoi y a son sous-dossier daté, et seuls ces
# sous-dossiers sont vidés après `corbeille_jours`.
_LOT = re.compile(r"(\d{8}-\d{6})-[0-9a-f]{4}")


def dossier_a_effacer():
    """Dossier « à effacer », ou "" pour la corbeille de Windows."""
    d = images.reglages.get("corbeille")
    if d:
        return os.path.abspath(d)
    if os.name == "nt":
        return ""
    enr = images.reglages.get("enregistrements")
    return os.path.join(enr, "_a_effacer") if enr else images.reglages.donnees("_a_effacer")


def vider_a_effacer(journal=print):
    d = dossier_a_effacer()
    jours = images.reglages.get("corbeille_jours")
    if not d or jours <= 0 or not os.path.isdir(d):
        return []
    limite, vides = time.time() - jours * 86400, []
    for n in os.listdir(d):
        m, p = _LOT.fullmatch(n), os.path.join(d, n)
        if not m or os.path.islink(p) or not os.path.isdir(p):
            continue
        if time.mktime(time.strptime(m.group(1), "%Y%m%d-%H%M%S")) < limite:
            try:
                shutil.rmtree(p)
                vides.append(n)
                journal(f"À effacer : {p} supprimé (plus de {jours} jours)")
            except OSError as ex:
                journal(f"À effacer : {p} non supprimé ({ex})")
    return vides


def _mettre_de_cote(chemins, d):
    for c in chemins:
        if _dans(d, c) or _dans(c, d):
            raise RuntimeError(f"impossible : {c} contient le dossier « à effacer » ou s'y trouve")
    lot = os.path.join(d, time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4])
    os.makedirs(lot)
    open(os.path.join(d, ".ignore"), "a").close()      # pour qu'Emby n'y regarde pas
    for c in chemins:
        c = c.rstrip("\\/")
        shutil.move(c, os.path.join(lot, os.path.basename(c)))


def _corbeille(chemins):
    d = dossier_a_effacer()
    if d:
        _mettre_de_cote(chemins, d)
        vider_a_effacer()
        return
    from ctypes import wintypes

    class _SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT),
                    ("pFrom", wintypes.LPCWSTR), ("pTo", wintypes.LPCWSTR),
                    ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]

    FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 4, 16, 64, 1024
    op = _SHFILEOPSTRUCTW(None, FO_DELETE, "\0".join(chemins) + "\0\0", None,
                          FOF_SILENT | FOF_NOCONFIRMATION | FOF_ALLOWUNDO | FOF_NOERRORUI,
                          False, None, None)
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if rc != 0 or op.fAnyOperationsAborted:
        raise RuntimeError(f"envoi à la corbeille refusé (code {rc}) : un fichier est peut-être ouvert "
                           f"(lecture dans Emby, Explorateur) ; réessayez dans un moment")


# Que mettre à la corbeille après l'export (2026-12-06) :
# - film (…\Films\<titre>\…) : tout le dossier du film (poster.jpg compris),
#   pour ne pas laisser de dossier sans vidéo ;
# - série (…\Series\<série>\[Season N\]…) : au choix « cet épisode » (ses
#   fichiers ; le dossier de saison, puis celui de la série, partent aussi
#   s'ils ne contiennent plus aucune vidéo) ou « toute la série » (les autres
#   épisodes sont nommés dans la confirmation) ;
# - ailleurs : les fichiers de la vidéo seulement.
# Jamais un dossier qui contient l'export lui-même ; jamais la racine.
# La copie « - sans pub » de la coupure automatique (2026-12-15) n'est pas une
# autre vidéo : doublon de l'export vérifié, elle part avec l'original (sinon le
# dossier du film restait, avec la copie, son .nfo et poster.jpg).
VIDEOS = (".ts", ".mp4", ".mkv", ".m2ts", ".mpg", ".mpeg", ".avi", ".wtv")
_RACINE = re.compile(r"^(.*[\\/](?:films|movies|series|séries|tv))[\\/]([^\\/]+)[\\/]", re.I)


def _videos_dans(dossier, sauf=()):
    sauf = {os.path.normcase(os.path.abspath(p)) for p in sauf}
    out = []
    for racine, _, fichiers in os.walk(dossier):
        for f in fichiers:
            p = os.path.join(racine, f)
            if f.lower().endswith(VIDEOS) and os.path.normcase(os.path.abspath(p)) not in sauf:
                out.append(p)
    return sorted(out)


def _dans(p, dossier):
    p, d = os.path.normcase(os.path.abspath(p)), os.path.normcase(os.path.abspath(dossier))
    return p == d or p.startswith(d.rstrip(os.sep) + os.sep)


def copie_sans_pub(nom):
    """Copie faite par le détecteur à côté de l'original (« - sans pub », mode
    « a_cote », ou à chapitres, mode « chapitre »), ou None. Une fois l'export
    vérifié, c'est un doublon : elle part avec l'original."""
    try:
        import coupure
        c = coupure.copie_auto(nom)
        return os.path.abspath(c["fichier"]) if c else None
    except Exception:
        return None


def options_corbeille(video, garder=(), copie=None):
    """Choix offerts pour envoyer l'original à la corbeille :
    {"type": "film"|"serie"|"autre", "options": [{portee, libelle, cibles,
    autres_videos, avis, avis_cles}]}. `garder` : fichiers à ne jamais emporter
    (l'export). `copie` : copie sans pub du détecteur, emportée avec l'original
    (et son .nfo, sa vignette) ; elle ne compte pas comme une « autre vidéo » du
    dossier. `avis_cles` : clés de langues/*.json (traduites par la page) ;
    `avis` : les mêmes remarques en français, jointes par « ; »."""
    video = os.path.abspath(video)
    if copie and (any(g and _dans(copie, g) for g in garder) or not os.path.exists(copie)):
        copie = None
    # (un export rangé à côté de l'original, même nom en .mp4, n'en fait pas partie)
    fichiers = [f for f in fichiers_original(video) + (fichiers_original(copie) if copie else [])
                if not any(g and _dans(f, g) for g in garder)]
    fichiers = sorted(set(fichiers))
    sauf = [video] + ([copie] if copie else [])
    note_copie = ("corbeille.avis.copie_chapitres" if copie.lower().endswith(".mkv")
                  else "corbeille.avis.copie_sans_pub") if copie else ""

    def avec_copie(*cles):
        cles = [c for c in cles + (note_copie,) if c]
        return {"avis_cles": cles, "avis": "; ".join(langues.t(c, "fr") for c in cles)}

    m = _RACINE.match(video)
    genre = "autre"
    if m:
        genre = "film" if m.group(1).lower().endswith(("films", "movies")) else "serie"
    seul = dict({"portee": "fichiers", "libelle": "Les fichiers de la vidéo", "cibles": fichiers,
                 "autres_videos": []}, **avec_copie())

    def sur(cible):          # dossier emportable ?
        return not any(_dans(g, cible) for g in garder if g)

    if genre == "autre":
        return {"type": genre, "options": [seul]}
    titre = os.path.join(m.group(1), m.group(2))          # dossier du film ou de la série
    if genre == "film":
        autres = _videos_dans(titre, sauf=sauf)
        if autres or not sur(titre):
            seul.update(avec_copie("corbeille.avis.film_autres_videos" if autres
                                   else "corbeille.avis.film_contient_export"))
            seul["autres_videos"] = [os.path.relpath(a, titre) for a in autres]
            return {"type": genre, "options": [seul]}
        return {"type": genre, "options": [dict({"portee": "film", "libelle": "Le dossier du film",
                                                 "cibles": [titre], "autres_videos": []}, **avec_copie())]}
    # série : cet épisode, avec les dossiers vidés
    cibles, avis = fichiers, ""
    saison = os.path.dirname(video)
    if not _videos_dans(titre, sauf=sauf) and sur(titre):
        cibles, avis = [titre], "corbeille.avis.dernier_serie"
    elif (os.path.normcase(saison) != os.path.normcase(titre)
          and not _videos_dans(saison, sauf=sauf) and sur(saison)):
        cibles, avis = [saison], "corbeille.avis.dernier_saison"
    options = [dict({"portee": "episode", "libelle": "Cet épisode", "cibles": cibles,
                     "autres_videos": []}, **avec_copie(avis))]
    if cibles != [titre]:
        autres = _videos_dans(titre, sauf=sauf)
        options.append({"portee": "serie", "libelle": "Toute la série", "cibles": [titre],
                        "autres_videos": [os.path.relpath(a, titre) for a in autres],
                        "avis_cles": [] if sur(titre) else ["corbeille.avis.serie_contient_export"],
                        "avis": "" if sur(titre) else langues.t("corbeille.avis.serie_contient_export", "fr")})
    return {"type": genre, "options": options}


def original_a_la_corbeille(nom, portee=None):
    """Envoie l'original à la corbeille selon `portee` (voir
    options_corbeille ; par défaut la première option), seulement après un
    export vérifié de cet enregistrement."""
    t = etat(nom)
    if t.get("etat") != "terminé" or not os.path.exists(t.get("fichier", "")):
        raise ValueError("pas d'export vérifié pour cet enregistrement : l'original est conservé")
    r = donnees.charger(nom)
    oc = options_corbeille(r["video"], garder=[t.get("fichier")], copie=copie_sans_pub(nom))
    opt = next((o for o in oc["options"] if o["portee"] == portee), None) if portee else oc["options"][0]
    if not opt:
        raise ValueError(f"choix inconnu : {portee}")
    if "corbeille.avis.serie_contient_export" in opt["avis_cles"]:
        raise ValueError(opt["avis"])
    cibles = [c for c in opt["cibles"] if os.path.exists(c)]
    if not cibles:
        raise ValueError("aucun fichier à envoyer à la corbeille")
    nommer = {c: os.path.basename(c.rstrip("\\/")) + (os.sep if os.path.isdir(c) else "") for c in cibles}
    _corbeille(cibles)
    restants = [c for c in cibles if os.path.exists(c)]
    donnees.oublier(nom)
    return {"portee": opt["portee"],
            "corbeille": [nommer[c] for c in cibles if c not in restants],
            "restants": [nommer[c] for c in restants]}
