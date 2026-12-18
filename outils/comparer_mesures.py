"""Compare deux séries de mesures des mêmes enregistrements (par exemple Windows
contre conteneur, ou avant et après une mise à jour de ffmpeg), champ par champ,
puis la détection sur chacune, notée contre la validation.

Usage : python outils/comparer_mesures.py <dossier A> <dossier B>
Seuls les .npz présents dans les deux dossiers sont comparés. Les profils,
repères et validations sont ceux du détecteur (réglage « donnees »).
Rien n'est écrit.

Résultat de référence (2026-12-09, Windows ffmpeg 5.1 d'Emby contre conteneur
ffmpeg 5.1.9 de Debian 12, 4 enregistrements H.264 et MPEG-2) : écarts
d'arrondi seulement (son ~1e-5 dB ; une image sur 236 812 dans un enregistrement
S39E11) et mêmes pauses détectées partout.
"""
import contextlib
import glob
import io
import os
import sys

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [RACINE, os.path.join(RACINE, "lib")]
import numpy as np  # noqa: E402
import detect       # noqa: E402
import matin        # noqa: E402


def comparer(a_dir, b_dir):
    noms = sorted({os.path.basename(p)[:-4] for p in glob.glob(os.path.join(a_dir, "*.npz"))}
                  & {os.path.basename(p)[:-4] for p in glob.glob(os.path.join(b_dir, "*.npz"))})
    if not noms:
        print("Aucun enregistrement commun.")
        return 1
    differentes = 0
    for nom in noms:
        a, b = dict(np.load(os.path.join(a_dir, nom + ".npz"))), dict(np.load(os.path.join(b_dir, nom + ".npz")))
        print(f"\n== {nom[:70]}")
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                print(f"   {k:16s} absent de {'B' if k not in b else 'A'}")
                continue
            x, y = np.asarray(a[k]), np.asarray(b[k])
            if x.shape != y.shape:
                print(f"   {k:16s} TAILLE {x.shape} -> {y.shape}")
            elif x.dtype.kind in "fiub" and x.size:
                d = np.abs(x.astype(np.float64) - y.astype(np.float64))
                if d.max() > 0:
                    print(f"   {k:16s} écart max {d.max():.4g}, {int((d > 0).sum())}/{d.size} valeurs")
            elif not np.array_equal(x, y):
                print(f"   {k:16s} différent")
        meta = matin.load_json(os.path.join(matin.MES, nom + ".json"), {})
        tag, video = meta.get("channel", ""), meta.get("video", "")
        verite = os.path.join(matin.VER, nom + ".VPrj")
        prof = next((p for p in (matin.load_profile(n) for n in detect.profile_names(tag, video)) if p), None)
        pre, post = matin.marges(meta)
        res = []
        for d in (a, b):
            with contextlib.redirect_stdout(io.StringIO()):
                br, _, cuts, total = detect.run_detection(dict(d), None, prof, None, None, pre, post,
                                                          reperes=matin.reperes_pour(tag, detect.group_of(video), nom),
                                                          grille=tag in detect.GRI_CHAINES)
            s = detect.score(br, detect.read_vprj(verite), total, cuts=cuts, fps=detect.fps_of(d)) \
                if os.path.exists(verite) else None
            res.append((br, s))
        (ba, sa), (bb, sb) = res
        note = f"A {sa['exactes']}/{sa['limites']}, B {sb['exactes']}/{sb['limites']} ; " if sa else ""
        print(f"   détection : {note}pauses {'identiques' if ba == bb else 'DIFFÉRENTES'}")
        differentes += ba != bb
    print(f"\n{len(noms)} enregistrement(s), {differentes} avec des pauses différentes")
    return 1 if differentes else 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(2)
    sys.exit(comparer(sys.argv[1], sys.argv[2]))
