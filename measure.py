"""Passe 1 : mesures image par image -> fichier .npz.

Usage : python measure.py <video.ts> <sortie.npz> [ffmpeg.exe]

Décode la vidéo en niveaux de gris réduite (320x180) et l'audio en mono 8 kHz,
via deux processus FFmpeg en parallèle, et enregistre pour chaque image :
  - luminance moyenne et proportion de pixels « clairs » (images noires)
  - différence avec l'image précédente (changements de plan)
  - carte des contours stables dans les coins (logo), 1 image sur 3
et le niveau audio RMS par tranches de 0,1 s.
"""
import os
import subprocess
import sys
import threading
import time

# Copie locale de numpy (lib\) : le détecteur ne dépend pas de
# l'installation Python du profil, invisible quand Emby le lance.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "lib"))
import numpy as np  # noqa: E402
import grille  # noqa: E402
from langues import j as _j, jr as _jr  # noqa: E402

W, H = 320, 180
CW, CH = 96, 54          # taille d'un coin analysé pour le logo
LOGO_STEP = 3            # on mesure le logo 1 image sur 3
EDGE_TH = 24             # seuil de gradient pour un « contour »
AUDIO_RATE = 8000
AUDIO_BLOCK = 800        # 0,1 s
# Empreinte audio : énergie (dB) dans FP_BANDS bandes de fréquences
# logarithmiques, toutes les FP_HOP échantillons (0,05 s), fenêtre de
# FP_WIN échantillons (128 ms). Sert à reconnaître génériques, thèmes de
# transition et pubs déjà vues. Index i <-> temps audio (i*FP_HOP + FP_WIN/2)
# / AUDIO_RATE (même convention de temps que audio_db).
FP_HOP = 400
FP_WIN = 1024
FP_BANDS = 16
FP_FMIN, FP_FMAX = 150.0, 3800.0


def fingerprint(a):
    """a : signal mono float32 à AUDIO_RATE -> tableau (n, FP_BANDS) float16."""
    n = (len(a) - FP_WIN) // FP_HOP + 1
    if n <= 0:
        return np.zeros((0, FP_BANDS), np.float16)
    freqs = np.fft.rfftfreq(FP_WIN, 1.0 / AUDIO_RATE)
    edges = np.geomspace(FP_FMIN, FP_FMAX, FP_BANDS + 1)
    band = np.digitize(freqs, edges) - 1          # -1 / FP_BANDS = hors bandes
    keep = (band >= 0) & (band < FP_BANDS)
    M = np.zeros((keep.sum(), FP_BANDS), np.float32)
    M[np.arange(keep.sum()), band[keep]] = 1.0
    win = np.hanning(FP_WIN).astype(np.float32)
    out = np.empty((n, FP_BANDS), np.float16)
    frames = np.lib.stride_tricks.as_strided(
        a, shape=(n, FP_WIN), strides=(a.strides[0] * FP_HOP, a.strides[0]))
    for i in range(0, n, 8192):
        f = frames[i:i + 8192] * win
        p = np.abs(np.fft.rfft(f, axis=1)) ** 2
        e = p[:, keep] @ M
        out[i:i + 8192] = 10 * np.log10(e + 1.0)
    return out


def corners(img):
    return [img[:CH, :CW], img[:CH, -CW:], img[-CH:, :CW], img[-CH:, -CW:]]


def edges(c):
    c = c.astype(np.int16)
    gx = np.abs(c[:, 1:] - c[:, :-1])[:-1, :]
    gy = np.abs(c[1:, :] - c[:-1, :])[:, :-1]
    return (gx + gy) > EDGE_TH


def probe_audio_offset(ffmpeg, src):
    """(écart, cadence, retard) via ffprobe à côté de ffmpeg.

    écart = temps de la 1re image DÉCODÉE - début audio (s) : l'image n° 0 des
    mesures est la 1re image décodée. Un enregistrement commencé au milieu d'un
    groupe d'images n'en sort aucune avant l'image clé suivante, jusqu'à 1,4 s
    après le début annoncé du flux ; ce « retard » est renvoyé à part."""
    import json
    import os
    ffprobe = os.path.join(os.path.dirname(ffmpeg), "ffprobe" + os.path.splitext(ffmpeg)[1])
    if not os.path.exists(ffprobe):
        ffprobe = "ffprobe"

    def start(sel):
        try:
            r = subprocess.run(
                [ffprobe, "-v", "fatal", "-select_streams", sel,
                 "-show_entries", "stream=start_time", "-of", "csv=p=0", src],
                capture_output=True, text=True, timeout=60)
            return float(r.stdout.strip().splitlines()[-1].strip().split(",")[0])
        except Exception:
            return None

    def premiere_image():
        try:
            r = subprocess.run(
                [ffprobe, "-v", "fatal", "-select_streams", "v:0", "-read_intervals", "%+10",
                 "-show_entries", "frame=best_effort_timestamp_time", "-of", "json", src],
                capture_output=True, text=True, timeout=120)
            for f in json.loads(r.stdout)["frames"]:
                if "best_effort_timestamp_time" in f:
                    return float(f["best_effort_timestamp_time"])
        except Exception:
            pass
        return None

    v, a = start("v:0"), start("a:0")
    retard = 0.0
    if v is None or a is None:
        print(_jr("j.mesure.ecart_audio_video_introuvable"))
        off = 0.0
    else:
        d = premiere_image()
        if d is None:
            print(_j("j.mesure.1re_image_decodee_introuvable"))
        elif 0.0 <= d - v < 10.0:
            retard = d - v
        off = v + retard - a
        print(_jr("j.mesure.ecart_audio_video", a=f"{off:.3f}")
              + (_j("j.mesure.ecart_retard", a=f"{retard:.3f}") if retard > 0.001 else ""))
    fps = 30000 / 1001
    try:
        r = subprocess.run(
            [ffprobe, "-v", "fatal", "-select_streams", "v:0",
             "-show_entries", "stream=avg_frame_rate", "-of", "csv=p=0",
             src], capture_output=True, text=True, timeout=60)
        # (MPEG-2 : ffprobe ajoute une virgule finale, « 60000/1001, »)
        n, dd = r.stdout.strip().splitlines()[0].split(",")[0].split("/")
        if float(dd) > 0 and 10 < float(n) / float(dd) < 121:
            fps = float(n) / float(dd)
    except Exception:
        pass
    print(_jr("j.mesure.cadence_images", a=f"{fps:.3f}"))
    return off, fps, retard


def read_audio(ffmpeg, src, out):
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "fatal", "-i", src,
           "-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(AUDIO_RATE),
           "-f", "s16le", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    data = p.stdout.read()
    p.wait()
    a = np.frombuffer(data, dtype=np.int16).astype(np.float32)
    try:
        out["fp"] = fingerprint(a)
    except Exception as ex:          # l'empreinte ne doit jamais bloquer
        print(_j("j.mesure.empreinte_audio_impossible", a=ex))
    n = len(a) // AUDIO_BLOCK
    a = a[: n * AUDIO_BLOCK].reshape(n, AUDIO_BLOCK)
    rms = np.sqrt((a * a).mean(axis=1)) + 1e-3
    out["db"] = 20 * np.log10(rms / 32768.0)


def read_pts(ffmpeg, src, fps, out):
    """Faut-il lire cette vidéo sur la grille (émission à 24 images/s, grille.py) ?
    Ne doit jamais bloquer la mesure."""
    try:
        ffprobe = os.path.join(os.path.dirname(ffmpeg), "ffprobe" + os.path.splitext(ffmpeg)[1])
        if not os.path.exists(ffprobe):
            ffprobe = "ffprobe"
        t = grille.horodatages(ffprobe, src)
        out["fps"] = grille.cadence_grille(t, fps)
    except Exception as ex:
        print(_j("j.mesure.horodatages_impossible", a=ex))


def read_video(ffmpeg, src, fps, hw):
    """Mesures image par image. Renvoie (mean, bright, diff, logo, code)."""
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "fatal"]
    if hw:
        cmd += ["-hwaccel", "auto"]
    cmd += grille.entree(fps) + ["-i", src, "-map", "0:v:0", "-an",
            "-vf", grille.filtre(fps) + f"scale={W}:{H}:flags=fast_bilinear,format=gray",
            "-vsync", "passthrough", "-f", "rawvideo", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, bufsize=W * H * 64)

    mean, bright, diff, logo_bits = [], [], [], []
    prev = None
    fs = W * H
    t0 = time.time()
    i = 0
    while True:
        buf = p.stdout.read(fs)
        if len(buf) < fs:
            break
        img = np.frombuffer(buf, dtype=np.uint8).reshape(H, W)
        small = img[::4, ::4].astype(np.int16)
        mean.append(img.mean())
        bright.append((small > 60).mean())
        diff.append(0.0 if prev is None else np.abs(small - prev).mean())
        prev = small
        if i % LOGO_STEP == 0:
            e = np.concatenate([edges(c).ravel() for c in corners(img)])
            logo_bits.append(np.packbits(e))
        i += 1
        if i % 9000 == 0:
            el = time.time() - t0
            print(_j("j.mesure.images_min_video_img", a=i, b=f"{i / fps / 60:.1f}", c=f"{el:.0f}", d=f"{i / el:.0f}"), flush=True)
    rc = p.wait()
    return mean, bright, diff, logo_bits, rc


def priorite_basse():
    """Passe ce processus en priorité « inférieure à la normale ».

    Les processus enfants (ffprobe, ffmpeg) en héritent : la mesure garde
    toute sa vitesse quand l'ordinateur est libre, mais cède le processeur
    à Emby (lecture, enregistrement) et au reste. Sans effet sur les mesures.
    """
    if os.name != "nt":
        try:
            os.nice(5)              # Linux : même effet, les enfants héritent
        except (AttributeError, OSError) as ex:
            print(_j("j.mesure.priorite_basse_impossible", a=ex))
        return
    try:
        import ctypes
        k = ctypes.windll.kernel32
        # handle en 64 bits : sans ces types, ctypes le tronque (erreur 6)
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        if not k.SetPriorityClass(k.GetCurrentProcess(), 0x00004000):  # BELOW_NORMAL_PRIORITY_CLASS
            print(_j("j.mesure.priorite_basse_impossible_erreur", a=k.GetLastError()))
    except Exception as ex:          # ne doit jamais bloquer la mesure
        print(_j("j.mesure.priorite_basse_impossible", a=ex))


def main():
    src, dst = sys.argv[1], sys.argv[2]
    ffmpeg = sys.argv[3] if len(sys.argv) > 3 else "ffmpeg"
    priorite_basse()

    audio_offset, fps, retard = probe_audio_offset(ffmpeg, src)
    audio = {}
    ta = threading.Thread(target=read_audio, args=(ffmpeg, src, audio))
    ta.start()
    # XDS des sous-titres (noms des éléments diffusés, TVA) : lecture directe
    # du .ts, sans décodage. Ne doit jamais bloquer la mesure.
    xd = {}

    def read_xds():
        try:
            import xds
            xd.update(xds.measure(src))
        except Exception as ex:
            print(_j("j.mesure.xds_impossible", a=ex))
    tx = threading.Thread(target=read_xds)
    tx.start()

    gr = {}
    tp = threading.Thread(target=read_pts, args=(ffmpeg, src, fps, gr))
    tp.start()

    t0 = time.time()
    # Décodage logiciel : ~4x plus rapide que -hwaccel auto (la recopie des
    # images depuis la carte graphique coûte plus qu'elle ne rapporte), et
    # -hwaccel fait planter ffmpeg quand Direct3D est indisponible.
    # Le décodage matériel ne sert plus que de repli.
    mean, bright, diff, logo_bits, rc = read_video(ffmpeg, src, fps, False)
    if rc != 0:
        print(_j("j.mesure.decodage_logiciel_echec_code", a=rc, b=len(mean)), flush=True)
        mean, bright, diff, logo_bits, rc = read_video(ffmpeg, src, fps,
                                                       True)
    tp.join()
    if gr.get("fps") and mean:
        # Émission à 24 images/s : relue sur la grille, où n° / cadence = temps réel
        fps = gr["fps"]
        print(_jr("j.mesure.grille", a=len(mean), b=f"{fps:.2f}"), flush=True)
        mean, bright, diff, logo_bits, rc = read_video(ffmpeg, src, fps, False)
    ta.join()
    tx.join()
    # Les temps XDS partent du début du flux : même repère que les images
    if retard and len(xd.get("xds_t", ())):
        xd["xds_t"] = xd["xds_t"] - retard
    if len(xd.get("xds_t", ())):
        print(_j("j.mesure.xds_changements_nom", a=len(xd['xds_t'])))
    i = len(mean)
    if i == 0 or "db" not in audio:
        print(_j("j.mesure.echec_mesure_images_decodees", a=i, b=rc))
        sys.exit(1)

    extra = {}
    if "fp" in audio:
        extra = {"audio_fp": audio["fp"],
                 "audio_fp_hop_s": FP_HOP / AUDIO_RATE,
                 "audio_fp_win_s": FP_WIN / AUDIO_RATE,
                 "audio_fp_bands": np.geomspace(FP_FMIN, FP_FMAX,
                                                FP_BANDS + 1)}
    np.savez_compressed(
        dst,
        **extra,
        **xd,
        mean=np.array(mean, np.float32),
        bright=np.array(bright, np.float32),
        diff=np.array(diff, np.float32),
        logo=np.array(logo_bits),
        logo_shape=np.array([4, CH - 1, CW - 1]),
        logo_step=LOGO_STEP,
        audio_db=audio["db"].astype(np.float32),
        audio_block_s=AUDIO_BLOCK / AUDIO_RATE,
        audio_offset=audio_offset,
        video_retard=retard,
        fps=float(fps),
        **({"grille": True} if isinstance(fps, grille.Cadence) else {}),
    )
    print(_jr("j.mesure.termine_images", a=i, b=f"{time.time() - t0:.0f}", c=dst))


if __name__ == "__main__":
    main()
