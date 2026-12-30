"""Copie à chapitres d'un enregistrement.

Réglage « coupe_auto » = « chapitre » : après l'analyse, l'enregistrement est
recopié tel quel (sans réencodage, toutes les pistes audio) dans
« <nom> - chapitres.mkv » (réglage « chapitre_suffixe »), à côté de l'original, avec un chapitre au DÉBUT DE CHAQUE
SEGMENT d'émission, c'est-à-dire à la fin de chaque pause :

    Marge | Segment 1 ……… pub | Segment 2 ……… pub | Segment 3 …

Dans Emby, « chapitre suivant » dépose toujours au début du segment suivant,
jamais dans une pub (aucun chapitre au début d'une pause : un seul appui).
Le nom suit la convention d'Emby pour une autre version de la même vidéo
(« <nom> - <étiquette> ») : l'étiquette dit laquelle on ouvre. La copie a son propre
.edl, le même que celui de l'original (mêmes temps) ; le saut de chapitre rattrape
le retard du saut automatique.

Placement : chaque chapitre est mis au temps réel de la 1re image du segment
(numérotation du détecteur, temps lus image par image dans l'original), puis
vérifié dans la copie : temps de sa 1re image, et luminosité des images autour
de chaque chapitre comparée à la mesure (une copie bit à bit doit concorder
exactement).

Appelé par coupure.py (post-traitement, puis copie refaite après la validation).
"""
import json
import os
import subprocess
import tempfile

import numpy as np

ICI = os.path.dirname(os.path.abspath(__file__))

import grille  # noqa: E402
import reglages  # noqa: E402
from langues import j as _j, jr as _jr  # noqa: E402

EXT = ".mkv"
VERIF_AVANT, VERIF_APRES = 10, 20     # images comparées autour de chaque chapitre
VERIF_EXACT = 0.05                    # écart de luminosité d'une image identique
VERIF_PART = 0.9                      # part des images qui doivent concorder


def _lancement():
    """Priorité basse, sans fenêtre (comme l'export)."""
    if os.name == "nt":
        return {"creationflags": subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW}
    return {"preexec_fn": lambda: os.nice(5)}


def _sonde(fichier, *args):
    r = subprocess.run([reglages.ffprobe(), "-v", "error", *args, "-of", "json", fichier],
                       capture_output=True, timeout=300, **_lancement())
    return json.loads(r.stdout.decode("utf-8", "replace") or "{}")


def _debut_format(fichier):
    """Début du conteneur (le plus petit horodatage) : ce que la copie ramène à 0."""
    return float(_sonde(fichier, "-show_entries", "format=start_time")
                 .get("format", {}).get("start_time") or 0.0)


def _premiere_image(fichier):
    """Temps de la 1re image décodée de la copie."""
    f = _sonde(fichier, "-select_streams", "v:0", "-show_entries", "frame=pts_time",
               "-read_intervals", "%+#1").get("frames", [])
    return float(f[0]["pts_time"]) if f and f[0].get("pts_time") not in (None, "N/A") else None


def _titres(n_segments, marge):
    import langues
    out = [langues.t("chapitre.marge")] if marge else []
    out += [langues.t("chapitre.segment", n=i + 1) for i in range(n_segments)]
    return out


def chapitres(garde, temps, decalage):
    """[(titre, début en ms, fin en ms)] : un chapitre par segment gardé, plus
    « Marge » avant le 1er segment s'il ne commence pas à la 1re image.
    Temps de la copie = temps de l'original − `decalage`, arrondi à la ms
    comme le fait Matroska pour les images."""
    def ms(k):
        return int(round((temps[k] - decalage) * 1000))
    debuts = [ms(a) for a, _ in garde]
    marge = garde[0][0] > 0
    if marge:
        debuts = [0] + debuts
    fin = int(round((temps[-1] - decalage) * 1000 + 1000 * (temps[-1] - temps[-2] if len(temps) > 1 else 0)))
    titres = _titres(len(garde), marge)
    return [(titres[i], debuts[i], debuts[i + 1] if i + 1 < len(debuts) else max(fin, debuts[i] + 1))
            for i in range(len(debuts))]


def _echapper(s):
    for c in "\\=;#\n":
        s = s.replace(c, "\\" + c)
    return s


def _ecrire_meta(chemin, chaps):
    with open(chemin, "w", encoding="utf-8") as f:
        f.write(";FFMETADATA1\n")
        for titre, a, b in chaps:
            f.write(f"[CHAPTER]\nTIMEBASE=1/1000\nSTART={a}\nEND={b}\ntitle={_echapper(titre)}\n")


def _remux(video, meta, sortie):
    if os.path.exists(sortie):
        os.remove(sortie)
    r = subprocess.run([reglages.ffmpeg(), "-hide_banner", "-loglevel", "error", "-nostdin",
                        "-i", video, "-i", meta,
                        "-map", "0:v:0", "-map", "0:a?", "-map_chapters", "1",
                        "-c", "copy", "-avoid_negative_ts", "make_zero",
                        "-f", "matroska", sortie],
                       capture_output=True, timeout=3600, **_lancement())
    if r.returncode != 0 or not os.path.exists(sortie):
        err = r.stderr.decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError("copie impossible : " + (err[-1] if err else f"code {r.returncode}"))


def _luminosites(fichier, debut, n, fps=0.0, decalage=0.0):
    """`n` images à partir du temps `debut` de la copie, réduites comme measure.py."""
    # « -ss » compte depuis le début du conteneur : quand l'image commence avant le son,
    # la copie commence à 0,033 s et non à 0, et la lecture partait 2 images trop loin
    debut -= _debut_format(fichier)
    from measure import W, H
    # Sur la grille (grille.py) : ramenée aux horodatages de l'original, où elle est calée
    g = f"setpts=PTS+{decalage:.6f}/TB," + grille.filtre(fps) if grille.filtre(fps) else ""
    r = subprocess.run([reglages.ffmpeg(), "-hide_banner", "-loglevel", "error", "-nostdin",
                        "-ss", f"{max(0.0, debut):.6f}", *grille.entree(fps), "-i", fichier, "-map", "0:v:0",
                        "-frames:v", str(n), *(["-vsync", "passthrough"] if g else []),
                        "-vf", g + f"scale={W}:{H}:flags=fast_bilinear,format=gray",
                        "-f", "rawvideo", "-"],
                       capture_output=True, timeout=300, **_lancement())
    img = np.frombuffer(r.stdout, np.uint8)
    k = len(img) // (W * H)
    return img[:k * W * H].reshape(k, -1).mean(1) if k else np.zeros(0)


def _verifier_point(fichier, mean, temps, chapitre, k, fps=0.0, decalage=0.0):
    """Le chapitre (temps lu dans la copie) tombe-t-il sur l'image k ? Décode
    les images autour de lui dans la copie et les compare à la mesure de
    l'original : la k-ième doit être celle qui commence au chapitre."""
    a = max(0, k - VERIF_AVANT)
    b = min(len(mean), k + VERIF_APRES)
    if b - a < 2:
        return {"image": k, "ok": True, "concordance": None}
    # VERIF_AVANT images avant le chapitre, moins un quart d'image : la 1re
    # image qui sort doit être la a-ième si le chapitre est bien sur la k-ième
    debut = chapitre - (temps[k] - temps[a]) - 0.25 * (temps[a + 1] - temps[a])
    vu = _luminosites(fichier, debut, b - a, fps, decalage)
    ref = np.asarray(mean[a:b], float)

    def part(o):
        x, y = (vu[o:], ref) if o >= 0 else (vu, ref[-o:])
        m = min(len(x), len(y))
        return float((np.abs(x[:m] - y[:m]) <= VERIF_EXACT).mean()) if m else 0.0
    p0 = part(0)
    meilleur = max(range(-3, 4), key=lambda o: (part(o), -abs(o)))
    ok = len(vu) >= (b - a) * VERIF_PART and p0 >= VERIF_PART and part(meilleur) <= p0
    return {"image": k, "chapitre_s": round(chapitre, 3), "ok": bool(ok), "concordance": round(p0, 3),
            "decalage": 0 if part(meilleur) <= p0 else meilleur}


def faire(video, garde, mean, sortie, journal=print, fps=0.0):
    """Copie à chapitres de `video` écrite dans `sortie` (fichier provisoire :
    l'appelant le met ensuite à sa place). `garde` : segments [(1re image,
    dernière image)] du détecteur. Rend {ok, chapitres, verification, …} ;
    si la vérification échoue, `sortie` est effacé. Erreur : exception."""
    import export_ffmpeg
    n = len(mean)
    temps = export_ffmpeg.temps_images(video, n, fps=fps)
    if abs(len(temps) - n) > 2:
        raise RuntimeError(f"{len(temps)} images lues au lieu de {n} mesurées : "
                           "la numérotation ne concorde pas")
    garde = [(a, min(b, len(temps) - 1)) for a, b in garde if a < len(temps)]
    if not garde:
        raise RuntimeError("aucun segment à marquer")
    decalage = _debut_format(video)
    tmp = tempfile.mkdtemp(prefix="chapitres-")
    meta = os.path.join(tmp, "chapitres.ffmeta")
    reussi = False
    try:
        for essai in range(2):
            chaps = chapitres(garde, temps, decalage)
            _ecrire_meta(meta, chaps)
            _remux(video, meta, sortie)
            # La copie ramène son début à 0 : sa 1re image doit tomber là où on l'attend.
            p = _premiere_image(sortie)
            if p is None:
                raise RuntimeError("copie illisible (aucune image)")
            attendu = temps[0] - decalage
            if abs(p - attendu) <= 0.002 or essai == 1:
                break
            journal(_j("j.chap.1re_image_copie_au", a=f"{p:.3f}", b=f"{attendu:.3f}"))
            decalage = temps[0] - p
        # chapitres relus dans la copie : ce sont eux que le lecteur suivra
        lus = [float(c["start_time"]) for c in _sonde(sortie, "-show_chapters").get("chapters", [])]
        segments = lus[len(lus) - len(garde):] if len(lus) >= len(garde) else []
        points = [_verifier_point(sortie, mean, temps, c, a, fps, decalage) for c, (a, _) in zip(segments, garde)]
        bons = sum(1 for x in points if x["ok"])
        premiere = _premiere_image(sortie)
        ok = (len(lus) == len(chaps) and len(points) == len(garde) and bons == len(points)
              and premiere is not None and abs(premiere - (temps[0] - decalage)) <= 0.002)
        reussi = ok
        return {"ok": ok, "decalage_s": round(decalage, 6),
                "chapitres": [[t, round(a / 1000, 3)] for t, a, _ in chaps],
                "verification": {"ok": ok, "chapitres_lus": len(lus), "chapitres_attendus": len(chaps),
                                 "points_exacts": bons, "points": len(points),
                                 "decales": [x for x in points if not x["ok"]]}}
    finally:
        if not reussi and os.path.exists(sortie):
            try:
                os.remove(sortie)
            except OSError:
                pass
        try:
            os.remove(meta)
            os.rmdir(tmp)
        except OSError:
            pass
