"""Émissions à 24 images/s diffusées dans un flux à 29,97 ou 59,94 (« soft telecine »).

La norme permet au diffuseur d'envoyer 24 images/s avec la consigne d'en répéter
certaines ; le téléviseur refait la cadence annoncée, pas ffmpeg. « Image n° k = temps
k / cadence » est alors faux (environ 1 min d'écart sur 5), et chaque image non répétée
ressemble à une perte de signal. Une même chaîne passe d'une façon à l'autre selon
l'émission, même dans un enregistrement.

Remède : ces vidéos, et elles seules, sont lues sur une grille de temps régulière, à la
cadence annoncée (filtre fps de ffmpeg : l'image précédente est répétée). La mesure
garde `grille=True` ; `detect.fps_of` rend alors une `Cadence`, un nombre comme un autre
que seules les fonctions qui décodent la vidéo reconnaissent. La grille est calée sur les
horodatages du fichier (-copyts) : elle est la même d'où que parte la lecture.
"""
import subprocess

import numpy as np

T = 1001 / 30000          # durée d'une image à 29,97 i/s
FILM_MIN_S = 0.5          # retard total à partir duquel la grille sert (~2,5 s de film)
CYCLES = 10               # groupes de 4 images de suite (1,7 s) : le hasard des pertes n'en fait pas autant
SAUT_MAX = 120.0          # s : au-delà, horodatage cassé, pas de grille


class Cadence(float):
    """Cadence d'une vidéo lue sur la grille."""


def intervalles_film(t):
    """Pour chaque intervalle de `t` (horodatages croissants) : fait-il partie d'un
    passage à 24 images/s ? 4 images y durent 5 images de la télévision, CYCLES fois de
    suite au moins ; des pertes de signal ne donnent pas ce rythme."""
    t = np.asarray(t, float)
    n = len(t) - 1
    r = np.zeros(max(n, 0), bool)
    if n < 4 * CYCLES:
        return r
    w = np.abs(t[4:] - t[:-4] - 5 * T) < 0.25 * T
    m = len(w) - 4 * (CYCLES - 1)
    i = np.nonzero(np.all([w[4 * c:4 * c + m] for c in range(CYCLES)], axis=0))[0]
    for j in range(4 * CYCLES):
        r[i + j] = True
    return r


def horodatages(ffprobe, video, champ="pts_time"):
    """Horodatages des images (lecture des paquets seulement), dans l'ordre du fichier."""
    p = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "packet=" + champ, "-of", "csv=p=0", video],
                       capture_output=True, text=True, timeout=1800)
    t = []
    for l in p.stdout.splitlines():
        try:
            t.append(float(l.split(",")[0]))
        except ValueError:
            pass
    return t


def cadence_grille(t, fps):
    """Cadence de la grille s'il en faut une pour ces horodatages, sinon None."""
    t = np.sort(np.asarray(t, float))
    if len(t) <= 4 * CYCLES:
        return None
    e = np.diff(t)
    film = intervalles_film(t)
    if e.max() > SAUT_MAX:
        return None
    cible = 60000 / 1001 if fps > 40 else 30000 / 1001
    if fps < 28 and abs(np.median(e) - 0.040) < 0.0007:
        return None         # 25 images/s (Europe), même avec des pertes de signal
    if fps < 28:
        # annoncée à 24 : juste si toute la vidéo l'est, sinon le reste (pubs à 29,97) dérive
        reste = e[~film]
        retard = float((np.abs(reste - T) < 0.2 * T).sum()) * (1 / fps - T)
        if np.median(e) > 1.15 * T and retard < FILM_MIN_S:
            return None
        return Cadence(cible)
    retard = float((e[film] - 1 / fps).sum())
    return Cadence(cible) if retard >= FILM_MIN_S else None


def filtre(fps, suite=","):
    """Filtre à placer juste après le décodage (vide hors grille)."""
    if not isinstance(fps, Cadence):
        return ""
    return f"fps={int(round(fps * 1001 / 1000)) * 1000}/1001" + suite


def entree(fps):
    """Options d'entrée de ffmpeg : horodatages du fichier gardés, pour caler la grille."""
    return ["-copyts"] if isinstance(fps, Cadence) else []
