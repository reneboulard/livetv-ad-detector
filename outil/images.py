"""Moteur d'images de l'outil de validation.

Extrait des images EXACTES d'un enregistrement, numérotées comme le
détecteur : l'image n° k est la k-ième image décodée par ffmpeg
(measure.py, « -vsync passthrough »), au temps k / fps.

Principe : ffmpeg se positionne près de l'image voulue (-ss), puis sort
deux flux de la même image décodée :
  - une version grise 320x180, calculée exactement comme measure.py ;
  - une version JPEG pour l'affichage.
La luminosité moyenne des images grises est comparée à celle mesurée par
le détecteur (« mean » du .npz) : la position de concordance donne le
numéro exact de chaque image. Aucune approximation : si la concordance
n'est pas parfaite et unique, l'extraction échoue au lieu de deviner.

Le positionnement de ffmpeg (-ss, au temps) peut tomber à plusieurs
dizaines d'images de l'image visée dans un .ts. Le décalage trouvé par
concordance sert à corriger la position (nouvel essai si la bande n'est
pas couverte) et est retenu par vidéo pour viser juste la fois suivante.
"""
import bisect
import glob
import os
import shutil
import subprocess
import tempfile
import time

import numpy as np

W, H = 320, 180            # identique à measure.py
MARGE = 30                 # images décodées en plus de chaque côté
RECHERCHE = 1200           # décalage maximal cherché (images, ~20 s)
TOL = 0.01                 # écart de luminosité toléré (identique en pratique)
ESSAIS = 6
AFF_L = 480                # largeur des images affichées

import sys as _s
_s.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import grille  # noqa: E402
import reglages  # noqa: E402
FFMPEG = reglages.ffmpeg()

_appris = {}               # vidéo -> liste triée de (n° visé, décalage)


class Introuvable(Exception):
    """La concordance avec les mesures du détecteur n'a pas été trouvée."""


def _prevu(video, k):
    """Décalage attendu près de l'image k (le plus proche déjà observé)."""
    obs = _appris.get(video)
    if not obs:
        return 0
    i = bisect.bisect_left(obs, (k, -10 ** 9))
    cands = obs[max(0, i - 1):i + 1]
    return min(cands, key=lambda x: abs(x[0] - k))[1]


def _apprendre(video, k, o):
    obs = _appris.setdefault(video, [])
    bisect.insort(obs, (k, o))
    if len(obs) > 500:
        del obs[::2]


def _decoder(video, a, nb, fps, tmp, largeur):
    """Décode nb images à partir du temps a/fps. Renvoie (lum., jpegs)."""
    for f in glob.glob(os.path.join(tmp, "*.jpg")):
        os.remove(f)
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error",
           "-ss", f"{max(0.0, a / fps):.6f}", *grille.entree(fps), "-i", video,
           "-filter_complex",
           f"[0:v:0]{grille.filtre(fps)}split=2[g][c];"
           f"[g]scale={W}:{H}:flags=fast_bilinear,format=gray[go];"
           f"[c]scale={largeur}:-2[co]",
           "-map", "[go]", "-frames:v", str(nb), "-vsync", "passthrough",
           "-f", "rawvideo", "pipe:1",
           "-map", "[co]", "-frames:v", str(nb), "-vsync", "passthrough",
           "-q:v", "3", os.path.join(tmp, "%05d.jpg")]
    r = subprocess.run(cmd, capture_output=True, timeout=180)
    g = np.frombuffer(r.stdout, np.uint8)
    jpg = sorted(glob.glob(os.path.join(tmp, "*.jpg")))
    n = min(len(g) // (W * H), len(jpg))
    if n == 0:
        raise Introuvable("ffmpeg n'a sorti aucune image : "
                          + r.stderr.decode("utf-8", "replace")[-300:])
    m = g[:n * W * H].reshape(n, -1).mean(1).astype(np.float32)
    return m, jpg[:n]


def _concorder(mean, m, centre, partout=False):
    """Positions s (n° de la 1re image décodée) où m concorde exactement
    avec mean[s:s+len(m)], cherchées autour de `centre`, ou `partout`."""
    n, n_tot = len(m), len(mean)
    lo = 0 if partout else max(0, centre - RECHERCHE)
    hi = n_tot - n if partout else min(n_tot - n, centre + RECHERCHE)
    if hi < lo:
        return []
    # Premier filtre vectorisé sur la 1re image, puis vérification complète
    seg = np.asarray(mean[lo:hi + n], np.float32)
    cand = np.nonzero(np.abs(seg[:hi - lo + 1] - m[0]) <= TOL)[0] + lo
    return [int(s) for s in cand
            if np.abs(np.asarray(mean[s:s + n], np.float32) - m).max()
            <= TOL]


def _decalage_lointain(video, mean, m, a, debut):
    """Images perdues (mauvaise réception) : le n° et le temps s'écartent de plus que
    RECHERCHE. Cherche m dans tout l'enregistrement ; concordance unique : décalage
    retenu, True. Il reste à décoder de nouveau, au bon endroit."""
    loin = _concorder(mean, m, 0, partout=True)
    if len(loin) != 1:
        return False
    _apprendre(video, debut, loin[0] - a)
    return True


def extraire(video, mean, fps, debut, fin, dossier, largeur=AFF_L):
    """Images n° debut..fin (incluses) de `video` en JPEG dans `dossier`.

    `mean` : luminosité par image du .npz du détecteur.
    Renvoie {"images": [(n°, chemin), ...], "decalage": o, "essais": e,
             "duree": s}. `decalage` = n° réel - n° estimé par le temps."""
    t0 = time.time()
    n_tot = len(mean)
    debut, fin = max(0, int(debut)), min(n_tot - 1, int(fin))
    if fin < debut:
        raise ValueError("intervalle vide")
    # ffmpeg tombe à ±40 images environ de la position visée (mesuré sur
    # un .ts à 59,94 i/s) : marge d'environ 1,2 s de chaque côté.
    # Après un -ss, ffmpeg peut aussi ne sortir les images qu'à partir de
    # l'image clé SUIVANTE : si la bande commence trop tard, on recule le
    # point de départ d'autant (et on décode plus d'images).
    marge = max(MARGE, int(1.2 * fps))
    o = _prevu(video, debut)
    a = max(0, debut - marge - o)                  # n° « au temps » visé
    nb = (fin - debut + 1) + 2 * marge
    tmp = tempfile.mkdtemp(prefix="img_", dir=dossier)
    pas = marge                 # recul supplémentaire, doublé à chaque essai
    try:
        for essai in range(1, ESSAIS + 1):
            try:
                m, jpg = _decoder(video, a, nb, fps, tmp, largeur)
            except Introuvable:
                # Rien en sortie (fin du fichier) : on part de plus loin.
                if essai == ESSAIS or a == 0:
                    raise
                a = max(0, a - pas)
                nb += pas
                pas *= 2
                continue
            sols = _concorder(mean, m, a + o)
            if len(sols) > 1:                      # images identiques
                a = max(0, a - marge)
                nb += 2 * marge
                continue
            if not sols:
                if essai < ESSAIS and _decalage_lointain(video, mean, m, a, debut):
                    o = _prevu(video, debut)
                    a = max(0, debut - marge - o)
                    nb = (fin - debut + 1) + 2 * marge
                    continue
                raise Introuvable(
                    f"aucune concordance exacte près de l'image {debut}")
            premier = sols[0]
            o = premier - a
            _apprendre(video, debut, o)
            if premier > debut:
                recul = premier - debut + pas
                a = max(0, a - recul)
                nb += recul
                pas *= 2
                continue
            if premier + len(m) - 1 < fin:
                nb += fin - (premier + len(m) - 1) + marge
                continue
            out = []
            for j, src in enumerate(jpg):
                k = premier + j
                if debut <= k <= fin:
                    dst = os.path.join(dossier, f"{k:07d}.jpg")
                    shutil.move(src, dst)
                    out.append((k, dst))
            return {"images": out, "decalage": o, "essais": essai,
                    "duree": time.time() - t0}
        raise Introuvable(f"bande non couverte après {ESSAIS} essais "
                          f"(image {debut})")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def extraire_clip(video, mean, fps, debut, fin, sortie):
    """Clip des images n° debut..fin (incluses), son compris, en .mp4.

    Même garantie que extraire() : les n° sont établis par concordance avec
    les mesures du détecteur. Une 1re passe décode à partir d'un point
    sûr (marge, recul) vers un fichier intermédiaire sans perte d'image
    (une image décodée = une image du fichier) ; la 2e passe garde
    exactement les images voulues et le son correspondant.
    Renvoie {"images": nb, "duree_s": s, "verif": écart de luminosité}."""
    n_tot = len(mean)
    debut, fin = max(0, int(debut)), min(n_tot - 1, int(fin))
    if fin < debut:
        raise ValueError("intervalle vide")
    marge = max(MARGE, int(1.2 * fps))
    a = max(0, debut - marge - _prevu(video, debut))
    nb = (fin - debut + 1) + 2 * marge
    pas = marge
    tmp = tempfile.mkdtemp(prefix="clip_", dir=os.path.dirname(sortie))
    inter = os.path.join(tmp, "inter.mkv")
    try:
        for _ in range(ESSAIS):
            if os.path.exists(inter):
                os.remove(inter)
            cmd = [FFMPEG, "-hide_banner", "-loglevel", "error",
                   "-ss", f"{max(0.0, a / fps):.6f}", *grille.entree(fps), "-i", video,
                   "-filter_complex",
                   f"[0:v:0]{grille.filtre(fps)}split=2[g][c];"
                   f"[g]scale={W}:{H}:flags=fast_bilinear,format=gray[go]",
                   "-map", "[go]", "-frames:v", str(nb), "-vsync", "passthrough",
                   "-f", "rawvideo", "pipe:1",
                   "-map", "[c]", "-map", "0:a:0?", "-frames:v", str(nb),
                   "-vsync", "passthrough", "-c:v", "libx264", "-preset",
                   "veryfast", "-crf", "12", "-c:a", "pcm_s16le", inter]
            r = subprocess.run(cmd, capture_output=True, timeout=600)
            g = np.frombuffer(r.stdout, np.uint8)
            n = len(g) // (W * H)
            if n == 0:
                a, nb, pas = max(0, a - pas), nb + pas, pas * 2
                continue
            m = g[:n * W * H].reshape(n, -1).mean(1).astype(np.float32)
            sols = _concorder(mean, m, a + _prevu(video, debut))
            if not sols and _decalage_lointain(video, mean, m, a, debut):
                a = max(0, debut - marge - _prevu(video, debut))
                nb = (fin - debut + 1) + 2 * marge
                continue
            if len(sols) != 1:
                a, nb = max(0, a - marge), nb + 2 * marge
                continue
            premier = sols[0]
            _apprendre(video, debut, premier - a)
            if premier > debut:
                recul = premier - debut + pas
                a, nb, pas = max(0, a - recul), nb + recul, pas * 2
                continue
            if premier + n - 1 < fin:
                nb += fin - (premier + n - 1) + marge
                continue
            break
        else:
            raise Introuvable(f"clip : concordance impossible (image {debut})")

        # Temps (dans le fichier intermédiaire) de chaque image décodée
        pr = subprocess.run([reglages.ffprobe(),
                             "-v", "error", "-select_streams", "v:0",
                             "-show_entries", "frame=best_effort_timestamp_time",
                             "-of", "csv=p=0", inter],
                            capture_output=True, text=True, timeout=300)
        pts = [float(x.split(",")[0]) for x in pr.stdout.split()
               if x.split(",")[0].strip()]
        j0, j1 = debut - premier, fin - premier
        if len(pts) <= j1:
            raise Introuvable("clip : fichier intermédiaire incomplet")
        t0 = pts[j0]
        t1 = pts[j1 + 1] if j1 + 1 < len(pts) else pts[j1] + 1.0 / fps
        a_ok = subprocess.run([reglages.ffprobe(),
                               "-v", "error", "-select_streams", "a",
                               "-show_entries", "stream=index", "-of",
                               "csv=p=0", inter], capture_output=True,
                              text=True).stdout.strip() != ""
        fc = (f"[0:v]trim=start_frame={j0}:end_frame={j1 + 1},"
              f"setpts=PTS-STARTPTS[v]")
        maps = ["-map", "[v]"]
        if a_ok:
            fc += (f";[0:a]atrim=start={t0:.6f}:end={t1:.6f},"
                   f"asetpts=PTS-STARTPTS[a]")
            maps += ["-map", "[a]"]
        subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
                        "-i", inter, "-filter_complex", fc, *maps,
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "14",
                        "-c:a", "aac", "-b:a", "192k", sortie],
                       check=True, capture_output=True, timeout=600)

        # Vérification : nombre d'images et luminosité des extrémités
        rv = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error",
                             "-i", sortie, "-vf",
                             f"scale={W}:{H}:flags=fast_bilinear,format=gray",
                             "-vsync", "passthrough", "-f", "rawvideo",
                             "pipe:1"], capture_output=True, timeout=600)
        gv = np.frombuffer(rv.stdout, np.uint8)
        nv = len(gv) // (W * H)
        mv = gv[:nv * W * H].reshape(nv, -1).mean(1) if nv else np.zeros(0)
        attendu = np.asarray(mean[debut:fin + 1], np.float32)
        ecart = float(np.abs(mv - attendu).mean()) if nv == len(attendu) \
            else float("nan")
        return {"images": nv, "attendu": fin - debut + 1,
                "duree_s": round((fin - debut + 1) / fps, 3),
                "son": a_ok, "ecart_lum": round(ecart, 2)}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def temps(k, fps):
    """Temps (s) de l'image n° k, comme le détecteur et le .VPrj."""
    return k / fps


def image(t, fps):
    """N° de l'image au temps t (s)."""
    return int(round(t * fps))
