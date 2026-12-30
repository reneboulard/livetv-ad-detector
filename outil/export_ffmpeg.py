"""Export sans pubs par ffmpeg seul (étape 5 du plan Docker) : conversion en
H.264 / AAC par une seule commande trim / atrim / concat.

- la vidéo est coupée par numéros d'image (ceux du détecteur) ;
- le son est coupé aux temps réels de ces images, lus par une première passe ;
- désentrelacement des seules images entrelacées (bwdif) ;
- toutes les pistes audio sont gardées, avec leur langue ; les sous-titres
  codés dans l'image suivent la vidéo ;
- vérification : le fichier produit est décodé EN ENTIER et comparé image par
  image à la luminosité mesurée sur l'original.

Profils d'encodage (2026-12-10) : un profil ne donne que l'encodeur vidéo et
ses options (x264 sur le processeur, NVENC, QSV…). Entrée, découpe,
désentrelacement et son restent fixés ici : c'est ce qui garde l'export exact
à l'image près. Un profil modifié n'est enregistré qu'après un test réussi
(`essai`, puis `enregistrer`).
"""
import hashlib
import json
import os
import re
import shlex
import subprocess
import tempfile
import threading
import time

import numpy as np

import images
from images import grille

reglages = images.reglages
W, H = images.W, images.H

# Options qui changeraient les images, le son ou la commande elle-même : refusées
# dans un profil (le filtre fps=… d'un profil de diffusion retire des images).
INTERDITES = {"-i", "-vf", "-af", "-filter", "-filter_complex", "-lavfi", "-filter_script",
              "-filter_complex_script", "-r", "-s", "-aspect", "-map", "-vsync", "-fps_mode", "-t",
              "-ss", "-to", "-sseof", "-frames", "-vframes", "-c", "-codec", "-vcodec", "-acodec",
              "-an", "-vn", "-sn", "-dn", "-f", "-y", "-n", "-pix_fmt", "-copyts", "-itsoffset",
              "-hwaccel", "-hwaccel_output_format", "-init_hw_device", "-filter_hw_device",
              "-progress", "-metadata", "-map_metadata", "-map_chapters", "-disposition",
              "-ac", "-ar", "-enc_time_base", "-max_muxing_queue_size", "-movflags", "-stats",
              "-loglevel", "-v", "-report", "-dump_attachment", "-attach"}
NOM_PROFIL = re.compile(r"^[A-Za-z0-9_-]{1,30}$")
AUTO = ("nvenc",)                 # « auto » : le premier qui démarre, sinon x264
TEST_VALIDE_S = 24 * 3600          # un test réussi permet d'enregistrer pendant 24 h
_tests_ok = {}                     # empreinte du profil -> heure du test réussi
_sondes = {}
_verrou_sonde = threading.Lock()


def _lancement():
    """Priorité basse : l'export cède le processeur à Emby."""
    if os.name == "nt":
        return {"creationflags": subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW}
    return {"preexec_fn": lambda: os.nice(5)}


# ---------------------------------------------------------------- profils
def profils_base():
    return {
        "x264": {"encodeur": "libx264",
                 "options": ["-preset", str(reglages.get("export_preset")), "-crf", str(reglages.get("export_crf"))],
                 "description": "processeur (x264) : partout, fichiers les plus compacts"},
        # réglage courant pour NVENC ; essai du 2026-12-09 : qualité
        # égale à x264 CRF 21, 25 à 40 % plus rapide, 4 à 5 fois moins de processeur
        "nvenc": {"encodeur": "h264_nvenc",
                  "options": ["-preset", "p4", "-rc", "constqp", "-qp", "22", "-rc-lookahead", "0"],
                  "description": "carte NVIDIA (NVENC) : rapide, soulage le processeur"},
        "qsv": {"encodeur": "h264_qsv",
                "options": ["-preset", "medium", "-global_quality", "21", "-look_ahead", "0"],
                "description": "Intel Quick Sync (QSV) : soulage le processeur, fichiers plus gros"},
        # Linux, cartes AMD (et Intel) : réglage courant pour VA-API, mais
        # en qualité constante (pour un fichier gardé) plutôt qu'en débit fixe de 6 Mb/s.
        # PAS ESSAYÉ (aucune carte VA-API ici) : l'essai de 30 s le dira sur la machine.
        "vaapi": {"encodeur": "h264_vaapi",
                  "options": ["-rc_mode", "CQP", "-qp", "22"],
                  "description": "Linux, carte AMD ou Intel (VA-API) : pas encore essayé"},
    }


def normaliser(p):
    """Profil vérifié : {encodeur, options (liste), description}. ValueError sinon."""
    if not isinstance(p, dict):
        raise ValueError("profil illisible")
    enc = str(p.get("encodeur") or "").strip()
    if not re.fullmatch(r"[a-z0-9_]{2,40}", enc):
        raise ValueError(f"encodeur invalide : « {enc} » (ex. libx264, h264_nvenc, h264_qsv)")
    opts = p.get("options") or []
    if isinstance(opts, str):
        try:
            opts = shlex.split(opts)
        except ValueError as ex:
            raise ValueError(f"options illisibles : {ex}")
    if not isinstance(opts, list) or not all(isinstance(x, (str, int, float)) for x in opts):
        raise ValueError("options : une liste de mots")
    opts = [str(x) for x in opts]
    for x in opts:
        if re.match(r"^-[A-Za-z]", x):
            base, _, flux_ = x.partition(":")
            if base in INTERDITES or flux_.startswith(("a", "s", "d")):
                raise ValueError(f"option refusée dans un profil : {x} (découpe, filtres, son et "
                                 "fichier sont fixés par l'outil pour garder l'export exact)")
    if len(opts) > 60:
        raise ValueError("trop d'options")
    return {"encodeur": enc, "options": opts, "description": str(p.get("description") or "")[:200]}


def profils():
    """{nom: profil} : ceux du code, puis ceux de config.json (qui les remplacent)."""
    out = {k: dict(v, origine="code") for k, v in profils_base().items()}
    for k, v in (reglages.get("export_profils") or {}).items():
        try:
            out[k] = dict(normaliser(v), origine="config")
        except ValueError as ex:
            print(f"Réglages : profil d'export « {k} » ignoré ({ex})")
    return out


def _qsv(p):
    return p["encodeur"].endswith("_qsv")


def _vaapi(p):
    return p["encodeur"].endswith("_vaapi")


def prefixe(p):
    """Options globales. QSV avec deux cartes doit viser la carte Intel, sinon
    ffmpeg prend l'autre et l'encodeur échoue au hasard (« device failed -17 »).
    VA-API : le périphérique du réglage « vaapi_peripherique »."""
    if _vaapi(p):
        return ["-init_hw_device", "vaapi=va:" + reglages.get("vaapi_peripherique"),
                "-filter_hw_device", "va"]
    if not _qsv(p):
        return []
    if os.name == "nt":
        return ["-init_hw_device", "d3d11va=dx:,vendor=0x8086", "-init_hw_device", "qsv=hw@dx",
                "-filter_hw_device", "hw"]
    return ["-init_hw_device", "qsv=hw", "-filter_hw_device", "hw"]


def fin_graphe(p):
    """Filtre ajouté en sortie du graphe : les images, découpées et désentrelacées
    par le processeur, sont envoyées sur la carte (QSV, VA-API)."""
    if _qsv(p):
        return "format=nv12,hwupload=extra_hw_frames=64"
    if _vaapi(p):
        # h264_vaapi (ffmpeg 5.1 d'Emby, carte AMD Radeon Vega) tourne sans fin, sans
        # rien écrire, quand il doit inscrire l'espace de couleurs (bt709) dans le
        # flux (enregistrement réencodé par x264, 2026-12-11). On l'efface donc avant l'encodeur ;
        # la plage (tv) reste. Les lecteurs supposent bt709 pour la haute définition.
        return ("setparams=color_primaries=unknown:color_trc=unknown:colorspace=unknown,"
                "format=nv12,hwupload")
    return ""


def options_video(p):
    o = ["-c:v", p["encodeur"]] + list(p["options"])
    if "-profile:v" not in o:
        o += ["-profile:v", "high"]
    if not (_qsv(p) or _vaapi(p)):
        o += ["-pix_fmt", "yuv420p"]
    return o


def empreinte(p):
    p = normaliser(p)
    return hashlib.sha256(json.dumps([p["encodeur"], p["options"]]).encode()).hexdigest()[:16]


def sonder(p, frais=False):
    """L'encodeur démarre-t-il sur cette machine ? (1 s d'image de test) -> (ok, message)."""
    p = normaliser(p)
    cle = empreinte(p)
    with _verrou_sonde:
        if not frais and cle in _sondes:
            return _sondes[cle]
        # Image de test marquée bt709 comme les enregistrements : un encodeur qui
        # bloque sur ces informations (VA-API, voir fin_graphe) est ainsi pris en défaut.
        vf = ",".join(x for x in ("setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709",
                                  "format=yuv420p", fin_graphe(p)) if x)
        c = [images.FFMPEG, "-hide_banner", "-loglevel", "error"] + prefixe(p) + \
            ["-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30", "-t", "1", "-vf", vf] + \
            options_video(p) + ["-f", "null", "-"]
        try:
            r = subprocess.run(c, capture_output=True, timeout=60, **_lancement())
            msg = " | ".join(r.stderr.decode("utf-8", "replace").strip().splitlines()[-2:])
            res = (r.returncode == 0, "" if r.returncode == 0 else (msg or f"code {r.returncode}"))
        except (OSError, subprocess.TimeoutExpired) as ex:
            res = (False, str(ex))
        _sondes[cle] = res
        return res


def resoudre(nom=None):
    """(nom, profil, repli) du profil à utiliser. « auto » : NVENC s'il démarre,
    sinon x264. Un profil dont l'encodeur ne démarre plus (pilote, conteneur
    sans carte) est remplacé par x264, et `repli` le dit."""
    tous = profils()
    nom = nom or reglages.get("export_profil") or "auto"
    if nom == "auto":
        for k in AUTO:
            if k in tous and sonder(tous[k])[0]:
                return k, tous[k], None
        return "x264", tous["x264"], None
    if nom not in tous:
        raise ValueError(f"profil d'export inconnu : « {nom} »")
    ok, msg = sonder(tous[nom])
    if not ok and nom != "x264":
        return "x264", tous["x264"], f"l'encodeur du profil « {nom} » ne démarre pas ({msg}) : x264 utilisé"
    return nom, tous[nom], None


# ---------------------------------------------------------------- conversion
def flux(video):
    """Pistes audio : [{canaux, langue}]."""
    r = subprocess.run([reglages.ffprobe(), "-v", "error", "-select_streams", "a",
                        "-show_entries", "stream=channels:stream_tags=language", "-of", "json", video],
                       capture_output=True, timeout=300)
    pistes = json.loads(r.stdout.decode("utf-8", "replace") or "{}").get("streams", [])
    return [{"canaux": int(p.get("channels") or 2), "langue": (p.get("tags") or {}).get("language", "")}
            for p in pistes if int(p.get("channels") or 0) > 0]


def temps_images(video, attendu, progres=lambda p: None, images_max=None, fps=0.0):
    """Temps (horodatage du fichier) de chaque image décodée, dans l'ordre."""
    p = subprocess.Popen([images.FFMPEG, "-hide_banner", "-nostats", "-loglevel", "info", "-copyts",
                          "-i", video, "-map", "0:v:0", "-vf", grille.filtre(fps) + "scale=32:18,showinfo",
                          "-vsync", "passthrough"] + (["-frames:v", str(images_max)] if images_max else []) +
                         ["-f", "null", "-"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **_lancement())
    # « pts_time » n'a que 6 chiffres : sur un enregistrement dont l'horodatage
    # est grand (88306 s), il est arrondi à 0,1 s. On lit donc le compteur entier
    # « pts » et sa base de temps.
    temps, base = [], None
    for ligne in p.stderr:
        if b"Parsed_showinfo" not in ligne:
            continue
        if base is None:
            m = re.search(rb"config in time_base:\s*(\d+)/(\d+)", ligne)
            if m:
                base = int(m.group(1)) / int(m.group(2))
        if b" n:" not in ligne or b"pts:" not in ligne:
            continue
        m = re.search(rb" pts:\s*(-?\d+)", ligne)
        if m and base:
            temps.append(int(m.group(1)) * base)
        else:                                       # image sans horodatage
            temps.append(temps[-1] if temps else 0.0)
        if len(temps) % 500 == 0:
            progres(min(99, 100 * len(temps) // max(1, attendu)))
    if p.wait() != 0 or not temps or base is None:
        raise RuntimeError("lecture des temps des images impossible")
    return temps


def graphe(garde, temps, fps, n_audio, fin=""):
    """Filtre complet : découpe des segments gardés puis mise bout à bout."""
    n = len(garde)
    g = ["[0:v:0]bwdif=mode=0:parity=auto:deint=interlaced,%ssplit=%d%s"
         % (grille.filtre(fps), n, "".join(f"[v{i}]" for i in range(n)))]
    for j in range(n_audio):
        g.append(f"[0:a:{j}]asplit={n}" + "".join(f"[a{j}_{i}]" for i in range(n)))
    entrees = ""
    for i, (a, b) in enumerate(garde):
        g.append(f"[v{i}]trim=start_frame={a}:end_frame={b + 1},setpts=PTS-STARTPTS[V{i}]")
        entrees += f"[V{i}]"
        debut, fin_s = temps[a], temps[b] + 1.0 / fps
        for j in range(n_audio):
            # compté depuis la 1re image du segment, pas depuis le 1er son : si le son du fichier
            # commence après l'image, « first_pts=0 » met le silence qui manque (sinon son en avance)
            g.append(f"[a{j}_{i}]atrim=start={debut:.6f}:end={fin_s:.6f},asetpts=PTS-{debut:.6f}/TB,"
                     f"aresample=async=1:first_pts=0[A{j}_{i}]")
            entrees += f"[A{j}_{i}]"
    sortie_v = "[vc]" if fin else "[v]"
    g.append(f"{entrees}concat=n={n}:v=1:a={n_audio}{sortie_v}" + "".join(f"[a{j}]" for j in range(n_audio)))
    if fin:
        g.append(f"[vc]{fin}[v]")
    return ";".join(g)


def commande(video, garde, temps, fps, pistes, sortie, profil=None):
    p = normaliser(profil or profils_base()["x264"])
    c = [images.FFMPEG, "-hide_banner", "-nostats", "-loglevel", "error", "-y"] + prefixe(p) + \
        ["-copyts", "-i", video,
         "-filter_complex", graphe(garde, temps, fps, len(pistes), fin_graphe(p)), "-map", "[v]"]
    for j in range(len(pistes)):
        c += ["-map", f"[a{j}]"]
    c += options_video(p) + [
        # sans cette base de temps, le fichier annonce 90000 images/s et les lecteurs le refusent
        "-enc_time_base:v", f"1001:{int(round(fps * 1001))}", "-vsync", "passthrough"]
    for j, q in enumerate(pistes):
        c += [f"-c:a:{j}", "aac", f"-b:a:{j}", "384k" if q["canaux"] > 2 else "128k",
              f"-disposition:a:{j}", "default" if j == 0 else "0"]
        if q["langue"]:
            c += [f"-metadata:s:a:{j}", f"language={q['langue']}"]
    if sortie.lower().endswith(".mp4"):
        c += ["-movflags", "+faststart"]
    return c + ["-max_muxing_queue_size", "4096", "-progress", "pipe:1", sortie]


def convertir(video, garde, fps, n_images, sortie, progres=lambda etape, p: None, profil=None):
    """Exporte les images `garde` [(1re, dernière)] dans `sortie` avec le profil
    nommé (None : celui des réglages)."""
    nom, prof, repli = resoudre(profil)
    pistes = flux(video)
    temps = temps_images(video, n_images, lambda p: progres("lecture des temps des images", p), fps=fps)
    if abs(len(temps) - n_images) > 2:
        raise RuntimeError(f"{len(temps)} images lues au lieu de {n_images} mesurées : "
                           "la numérotation ne concorde pas, rien n'est exporté")
    garde = [(a, min(b, len(temps) - 1)) for a, b in garde if a < len(temps)]
    total = sum(b - a + 1 for a, b in garde)
    try:
        _encoder(video, garde, temps, fps, pistes, sortie, nom, prof, total, progres)
    except Bloque as ex:
        if nom == "x264":
            raise RuntimeError(str(ex))
        # Encodeur matériel qui ne produit plus rien : une seule reprise en x264.
        repli = f"{ex} : refait avec x264"
        nom, prof = "x264", profils()["x264"]
        _encoder(video, garde, temps, fps, pistes, sortie, nom, prof, total, progres)
    return {"pistes_audio": len(pistes), "profil": nom, "encodeur": prof["encodeur"], "repli": repli}


class Bloque(RuntimeError):
    """ffmpeg tourne sans produire d'image."""


# Aucune image sortie pendant ce délai -> ffmpeg arrêté. Large : avant la 1re image
# gardée, ffmpeg décode (et jette) la pause du début, quelques minutes au plus.
BLOCAGE_S = 600


def _encoder(video, garde, temps, fps, pistes, sortie, nom, prof, total, progres):
    with tempfile.TemporaryFile() as erreurs:
        p = subprocess.Popen(commande(video, garde, temps, fps, pistes, sortie, prof),
                             stdout=subprocess.PIPE, stderr=erreurs, **_lancement())
        etat = {"images": -1, "vu": time.time()}

        def lire():
            for ligne in p.stdout:
                if ligne.startswith(b"frame="):
                    n = int(ligne[6:].strip() or 0)
                    if n != etat["images"]:
                        etat["images"], etat["vu"] = n, time.time()
                    progres(f"conversion ({nom})", min(99, 100 * n // max(1, total)))

        lecteur = threading.Thread(target=lire, daemon=True)
        lecteur.start()
        while p.poll() is None:
            if time.time() - etat["vu"] > BLOCAGE_S:
                p.kill()
                p.wait()
                if os.path.exists(sortie):
                    os.remove(sortie)
                raise Bloque(f"ffmpeg bloqué (profil « {nom} ») : aucune image depuis "
                             f"{BLOCAGE_S // 60} min, à {max(0, etat['images'])}/{total} images")
            time.sleep(1)
        lecteur.join(5)
        erreurs.seek(0)
        queue = erreurs.read().decode("utf-8", "replace").strip().splitlines()[-4:]
    if p.returncode != 0 or not os.path.exists(sortie):
        raise RuntimeError(f"ffmpeg a échoué (profil « {nom} ») : " + " | ".join(queue))


# ---------------------------------------------------------------- vérification
def _luminosites(fichier, attendu, progres):
    p = subprocess.Popen([images.FFMPEG, "-hide_banner", "-loglevel", "error", "-i", fichier,
                          "-map", "0:v:0", "-vf", f"scale={W}:{H}:flags=fast_bilinear,format=gray",
                          "-vsync", "passthrough", "-f", "rawvideo", "pipe:1"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **_lancement())
    out, taille = [], W * H
    while True:
        bloc = p.stdout.read(taille * 64)
        if not bloc:
            break
        k = len(bloc) // taille
        out.extend(np.frombuffer(bloc[:k * taille], np.uint8).reshape(k, -1).mean(1))
        progres(min(99, 100 * len(out) // max(1, attendu)))
    p.wait()
    return np.asarray(out, np.float32)


# Après réencodage, une image décalée n'est « décalée » que si elle concorde
# nettement mieux, en valeur absolue : sur une scène presque immobile, le bruit
# du réencodage (0,05 à 0,15 de luminosité) suffisait à préférer l'image voisine
# (fausse alerte sur une coupe pourtant exacte).
DECALAGE_NET = 0.1
# Limite connue : dans un fondu régulier, un encodeur qui « traîne » (x264
# veryfast, sur un petit processeur) ressemble à un décalage de 2 images ;
# la luminosité ne peut pas les distinguer. L'export est alors « à vérifier ».


def _juger(cote, vu, mean, src0, sens, tolerance):
    e0, d, v = cote(vu, mean, src0, sens)
    if v == "décalé" and d and e0 <= tolerance:
        L, N = len(vu), len(mean)
        a = src0 + d if sens > 0 else src0 + d - L + 1
        if 0 <= a and a + L <= N:
            ed = float(np.abs(vu - np.asarray(mean[a:a + L], np.float32)).mean())
            if e0 - ed < DECALAGE_NET:
                return e0, 0, "indécidable"
    return e0, d, v


def verifier(fichier, mean, garde, cote, tolerance, progres=lambda p: None):
    """Compare toutes les images de l'export à celles attendues.

    `cote` est la fonction de jugement d'un côté de jonction (exporter._cote).
    Même forme de résultat que la vérification d'un export VideoReDo. Après un
    réencodage, une jonction entre deux passages immobiles est « indécidable » :
    elle est acceptée, le nombre d'images et la comparaison complète faisant foi.
    """
    src = np.concatenate([np.arange(a, b + 1) for a, b in garde])
    vu = _luminosites(fichier, len(src), progres)
    n, attendu = len(vu), len(src)
    m = min(n, attendu)
    # Le réencodage peut éclaircir ou assombrir légèrement TOUTE la vidéo (0,3
    # niveau sur un MPEG-2) ; sur un fondu lent, ce biais ressemble à un décalage
    # d'images. Il est retiré avant de juger, s'il reste petit.
    biais = float(np.median(vu[:m] - np.asarray(mean, np.float32)[src[:m]])) if m else 0.0
    if abs(biais) <= 1.0:
        vu = vu - biais
    ecarts = np.abs(vu[:m] - np.asarray(mean, np.float32)[src[:m]])
    differentes = int((ecarts > tolerance).sum())
    res = {"images_attendues": attendu, "images_exportees": n, "jonctions": [],
           "images_differentes": differentes, "biais_luminosite": round(biais, 3),
           "ecart_moyen": round(float(ecarts.mean()), 3) if m else None}
    positions = np.cumsum([0] + [b - a + 1 for a, b in garde])
    points = [("début", 0)] + [(f"coupe {j}", int(positions[j])) for j in range(1, len(garde))] \
        + [("fin", int(positions[-1]))]
    for nom, pos in points:
        j = int(np.searchsorted(positions, pos))        # segment qui commence à pos
        e, verdicts, decal = [], [], 0
        if pos > 0:                                      # images avant la jonction
            a, b = garde[j - 1]
            k = min(30, b - a + 1)
            if pos <= n:
                x, d, v = _juger(cote, vu[pos - k:pos], mean, b, -1, tolerance)
            else:
                x, d, v = float("inf"), None, "décalé"
            e.append(x); verdicts.append(v); decal = decal or d
        if pos < attendu:                                # images après
            a, b = garde[j]
            k = min(30, b - a + 1, n - pos)
            if k > 0:
                x, d, v = _juger(cote, vu[pos:pos + k], mean, a, +1, tolerance)
            else:
                x, d, v = float("inf"), None, "décalé"
            e.append(x); verdicts.append(v); decal = decal or d
        ok = "décalé" not in verdicts
        res["jonctions"].append({"point": nom, "position": pos, "ecart": round(float(max(e)), 3),
                                 "decalage_trouve": 0 if ok else decal,
                                 "indecidable": "indécidable" in verdicts, "ok": bool(ok)})
    # Quelques images peuvent différer (désentrelacement, scènes agitées) : au plus 2 %
    res["ok"] = bool(n == attendu and differentes <= 0.02 * attendu
                     and all(j["ok"] for j in res["jonctions"]))
    return res


# ---------------------------------------------------------------- test et enregistrement
def _pistes_sortie(fichier):
    r = subprocess.run([reglages.ffprobe(), "-v", "error", "-show_entries",
                        "stream=codec_type,closed_captions", "-of", "json", fichier],
                       capture_output=True, timeout=120)
    s = json.loads(r.stdout.decode("utf-8", "replace") or "{}").get("streams", [])
    return {"audio": sum(1 for x in s if x.get("codec_type") == "audio"),
            "sous_titres": any(x.get("codec_type") == "video" and int(x.get("closed_captions") or 0) for x in s)}


def _coupes_essai(mean, fps):
    """Deux segments de 15 s dans les 5 premières minutes, bornés là où l'image
    change franchement : dans un fondu ou une scène fixe, la luminosité ne peut
    pas confirmer une jonction, et l'essai échouerait sans raison."""
    m = np.asarray(mean, np.float32)
    n, f = len(m), int(round(fps))
    seg, ecart = 15 * f, 10 * f
    if n < 2 * seg + ecart + 2 * f:
        raise ValueError("enregistrement trop court pour l'essai")
    # Mouvement MODÉRÉ autour de chaque borne : assez pour qu'un décalage d'une
    # image se voie (pas un fondu ni une scène fixe), pas assez pour que le
    # désentrelacement fasse différer les images (scène agitée en 1080i), et pas
    # de changement de plan collé à la borne (image mêlant deux trames).
    k = 15                                               # images de chaque côté
    d = np.abs(np.diff(m))
    c = np.concatenate([[0], np.cumsum(d)])
    act = np.full(n, -1e9, np.float32)
    i = np.arange(k, n - k)
    moy = (c[i + k - 1] - c[i - k]) / (2 * k - 1)        # changement moyen autour de l'image i
    CIBLE = 1.0
    act[i] = np.where(moy <= CIBLE, moy, CIBLE - 2 * (moy - CIBLE))
    for s in range(-3, 3):                               # saut > 4 à moins de 3 images : écarté
        j = np.clip(i + s, 0, len(d) - 1)
        act[i[d[j] > 4]] = -1e9
    fin_zone = min(n - 1, 300 * f)
    debut_zone = min(30 * f, max(0, fin_zone - (2 * seg + ecart) * 3))

    def meilleur(lo, hi):
        lo, hi = max(lo, k), min(hi, n - k - 1)
        return lo if hi <= lo else lo + int(np.argmax(act[lo:hi]))

    # ±3 s de liberté autour de chaque borne d'un gabarit qu'on fait glisser
    best, choix = -1.0, None
    for a0 in range(debut_zone, max(debut_zone + 1, fin_zone - 2 * seg - ecart), 5 * f):
        b = [meilleur(a0 - 3 * f, a0 + 3 * f)]
        b.append(meilleur(b[0] + seg - 3 * f, b[0] + seg + 3 * f))
        b.append(meilleur(b[1] + ecart - 3 * f, b[1] + ecart + 3 * f))
        b.append(meilleur(b[2] + seg - 3 * f, b[2] + seg + 3 * f))
        if not (b[0] < b[1] < b[2] < b[3] < n) or b[1] - b[0] < 5 * f or b[3] - b[2] < 5 * f:
            continue
        s = float(min(act[x] for x in b))                # la borne la plus faible décide
        if s > best:
            best, choix = s, b
    if choix is None:
        a = min(60 * f, max(0, n - 60 * f))
        return [(a, a + seg - 1), (a + seg + ecart, a + 2 * seg + ecart - 1)]
    return [(choix[0], choix[1] - 1), (choix[2], choix[3] - 1)]


def essai(video, mean, fps, profil, cote, tolerance, progres=lambda etape: None):
    """Exporte 30 s d'un enregistrement (2 segments, 1 coupe) avec ce profil et
    vérifie tout : encodeur, images, jonctions, pistes audio, sous-titres codés.
    Un essai réussi permet d'enregistrer ce profil (`enregistrer`)."""
    p = normaliser(profil)
    res = {"profil": p, "ok": False}
    progres("démarrage de l'encodeur")
    ok, msg = sonder(p, frais=True)
    res["encodeur_ok"] = ok
    if not ok:
        res["erreur"] = "l'encodeur ne démarre pas : " + msg
        return res
    garde = _coupes_essai(mean, fps)
    pistes = flux(video)
    progres("lecture des temps des images")
    temps = temps_images(video, garde[-1][1] + 1, images_max=garde[-1][1] + 1, fps=fps)
    if len(temps) <= garde[-1][1]:
        raise RuntimeError("lecture des temps des images incomplète")
    with tempfile.TemporaryDirectory() as d:
        sortie = os.path.join(d, "essai.mp4")
        progres("conversion de 30 s")
        t0 = time.time()
        r = subprocess.run(commande(video, garde, temps, fps, pistes, sortie, p)[:-3] + [sortie],
                           capture_output=True, timeout=900, **_lancement())
        duree = time.time() - t0
        if r.returncode or not os.path.exists(sortie):
            res["erreur"] = "ffmpeg a échoué : " + " | ".join(
                r.stderr.decode("utf-8", "replace").strip().splitlines()[-3:])
            return res
        progres("vérification image par image")
        v = verifier(sortie, mean, garde, cote, tolerance)
        sortie_p = _pistes_sortie(sortie)
        source_p = _pistes_sortie(video)
        total = sum(b - a + 1 for a, b in garde)
        taille = os.path.getsize(sortie)
    res.update(verification=v, duree_s=round(duree, 1), images=total,
               images_par_s=round(total / max(duree, 0.01)),
               mo_par_heure=round(taille / 2**20 / (total / fps) * 3600),
               pistes_audio=sortie_p["audio"], pistes_audio_attendues=len(pistes),
               sous_titres_source=source_p["sous_titres"], sous_titres=sortie_p["sous_titres"])
    # La place des coupes vient du graphe de découpe, le même pour tous les profils
    # (vérifié sur des exports complets : erreurs d'une image toutes détectées) ;
    # un encodeur ne peut pas la déplacer. L'essai juge donc ce qu'un encodeur peut
    # abîmer : nombre d'images, images différentes, jonction franchement
    # différente, pistes. Une jonction seulement ambiguë (scène presque fixe, fondu
    # où l'encodeur « traîne ») est signalée sans faire échouer l'essai.
    problemes, remarques = [], []
    if v["images_exportees"] != v["images_attendues"]:
        problemes.append(f"{v['images_exportees']} images au lieu de {v['images_attendues']}")
    if v["images_differentes"] > 0.02 * v["images_attendues"]:
        problemes.append(f"{v['images_differentes']} images différentes de l'original")
    for j in v["jonctions"]:
        if j["ecart"] > tolerance:
            problemes.append(f"jonction « {j['point']} » différente (écart {j['ecart']})")
        elif not j["ok"]:
            remarques.append(f"jonction « {j['point']} » ambiguë (écart {j['ecart']}) : l'image voisine "
                             "ressemble presque autant ; sans effet sur l'essai")
    res["remarques"] = remarques
    if sortie_p["audio"] != len(pistes):
        problemes.append(f"{sortie_p['audio']} piste(s) audio au lieu de {len(pistes)}")
    if source_p["sous_titres"] and not sortie_p["sous_titres"]:
        problemes.append("sous-titres codés perdus")
    res["problemes"] = problemes
    res["ok"] = not problemes
    if res["ok"]:
        _tests_ok[empreinte(p)] = time.time()
    res["jeton"] = empreinte(p) if res["ok"] else None
    return res


def teste(p):
    t = _tests_ok.get(empreinte(p))
    return bool(t and time.time() - t < TEST_VALIDE_S)


def enregistrer(nom, profil, defaut=False):
    """Ajoute ou remplace un profil dans config.json, seulement s'il a réussi
    son essai tel quel (mêmes encodeur et options)."""
    if not NOM_PROFIL.match(nom or "") or nom == "auto":
        raise ValueError("nom de profil : lettres, chiffres, - et _ (30 au plus), pas « auto »")
    p = normaliser(profil)
    if not teste(p):
        raise ValueError("testez d'abord ce profil tel quel : seul un profil qui a réussi son essai est enregistré")
    actuels = reglages.get("export_profils") or {}
    actuels[nom] = p
    ch = {"export_profils": actuels}
    if defaut:
        ch["export_profil"] = nom
    reglages.modifier_config(ch, "profil-export")
    return etat_profils()


def choisir(nom):
    """Profil par défaut. Hors « auto » et « x264 », il doit avoir réussi un essai."""
    tous = profils()
    if nom != "auto" and nom not in tous:
        raise ValueError(f"profil inconnu : « {nom} »")
    if nom not in ("auto", "x264") and not teste(tous[nom]):
        raise ValueError(f"testez d'abord le profil « {nom} » sur cette machine")
    reglages.modifier_config({"export_profil": nom}, "profil-export")
    return etat_profils()


def supprimer(nom):
    """Retire un profil de config.json (un profil du code réapparaît tel quel)."""
    actuels = reglages.get("export_profils") or {}
    if nom not in actuels:
        raise ValueError(f"« {nom} » n'est pas dans config.json")
    del actuels[nom]
    ch = {"export_profils": actuels}
    if reglages.get("export_profil") == nom:
        ch["export_profil"] = "auto"
    reglages.modifier_config(ch, "profil-export")
    return etat_profils()


def etat_profils():
    """Pour la page : profils, défaut, profil retenu par « auto », encodeurs qui démarrent."""
    tous = profils()
    nom, _, repli = resoudre()
    out = []
    for k, p in tous.items():
        ok, msg = sonder(p)
        out.append({"nom": k, "encodeur": p["encodeur"], "options": p["options"],
                    "texte_options": " ".join(shlex.quote(x) for x in p["options"]),
                    "description": p["description"], "origine": p["origine"],
                    "disponible": ok, "message": msg, "teste": teste(p),
                    "modifiable": True, "supprimable": p["origine"] == "config"})
    return {"profils": out, "defaut": reglages.get("export_profil") or "auto",
            "retenu": nom, "repli": repli, "fichier": reglages.fichier_modifiable()}
