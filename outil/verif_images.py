"""Vérification du moteur d'images : chaque image extraite doit avoir
exactement la luminosité mesurée par le détecteur pour le même n° d'image.

Usage : python outil\\verif_images.py [motif_nom] [--aleatoires N]
Teste, pour chaque enregistrement validé dont le .ts est disponible
(emplacement d'origine ou archive), toutes les frontières validées
(première et dernière image de chaque pause) et N positions au hasard.
"""
import glob
import json
import os
import shutil
import sys
import tempfile

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(ICI))
sys.path.insert(0, os.path.join(os.path.dirname(ICI), "lib"))
import numpy as np            # noqa: E402
import detect                 # noqa: E402
import images                 # noqa: E402

RACINE = os.path.dirname(ICI)
MES, VER = images.reglages.donnees("mesures"), images.reglages.donnees("verites")
ARCHIVE = images.reglages.get("archive")
FENETRE = 4                   # images de chaque côté de la position testée


def trouver_video(name, meta):
    v = meta.get("video", "")
    if v and os.path.exists(v):
        return v
    base = os.path.basename(v) or name + ".ts"
    hits = glob.glob(os.path.join(ARCHIVE, "**", base), recursive=True) if ARCHIVE else []
    return hits[0] if hits else None


def main():
    motif = next((a for a in sys.argv[1:] if not a.startswith("--")
                  and not a.isdigit()), "")
    n_alea = 10
    if "--aleatoires" in sys.argv:
        n_alea = int(sys.argv[sys.argv.index("--aleatoires") + 1])
    rng = np.random.default_rng(1)
    tot = {"pos": 0, "ok": 0, "decal": {}, "duree": []}
    for v in sorted(glob.glob(os.path.join(VER, "*.VPrj"))):
        name = os.path.splitext(os.path.basename(v))[0]
        if motif and motif not in name:
            continue
        mp = os.path.join(MES, name + ".json")
        npz = os.path.join(MES, name + ".npz")
        if not (os.path.exists(mp) and os.path.exists(npz)):
            continue
        with open(mp, encoding="utf-8-sig") as f:
            meta = json.load(f)
        video = trouver_video(name, meta)
        if not video:
            print(f"-- {name[:60]} : vidéo introuvable, ignorée")
            continue
        d = np.load(npz)
        mean, fps = d["mean"], detect.fps_of(d)
        ref = detect.read_vprj(v)
        pos = []
        for s, e in ref:
            for k in (images.image(s, fps), images.image(e, fps) - 1):
                if 0 <= k < len(mean):
                    pos.append(("frontière", k))
        pos += [("hasard", int(k)) for k in
                rng.integers(FENETRE, len(mean) - FENETRE, n_alea)]
        ok, decs, durs, echecs = 0, {}, [], []
        tmp = tempfile.mkdtemp(prefix="verif_")
        try:
            for kind, k in pos:
                try:
                    r = images.extraire(video, mean, fps, k - FENETRE,
                                        k + FENETRE, tmp)
                    nums = [n for n, _ in r["images"]]
                    att = list(range(max(0, k - FENETRE),
                                     min(len(mean), k + FENETRE + 1)))
                    if nums == att:
                        ok += 1
                    else:
                        echecs.append(f"{kind} {k}: n° {nums[:2]}…")
                    decs[r["essais"]] = decs.get(r["essais"], 0) + 1
                    durs.append(r["duree"])
                except images.Introuvable as ex:
                    echecs.append(f"{kind} {k} ({k / fps:.2f} s): {ex}")
                for f in glob.glob(os.path.join(tmp, "*.jpg")):
                    os.remove(f)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        print(f"== {name[:60]}  [{meta.get('channel', '?')}, "
              f"{fps:.3f} i/s, {len(mean)} images]")
        print(f"   {ok}/{len(pos)} positions exactes "
              f"({sum(1 for p in pos if p[0] == 'frontière')} frontières, "
              f"{n_alea} au hasard) ; essais ffmpeg : "
              + ", ".join(f"{o}×{c}" for o, c in sorted(decs.items()))
              + f" ; {np.mean(durs) if durs else 0:.2f} s par bande")
        for e in echecs[:5]:
            print("   ÉCHEC", e)
        tot["pos"] += len(pos)
        tot["ok"] += ok
        tot["duree"] += durs
        for o, c in decs.items():
            tot["decal"][o] = tot["decal"].get(o, 0) + c
    print(f"\nTOTAL : {tot['ok']}/{tot['pos']} positions exactes ; "
          f"décalages " + ", ".join(f"{o}×{c}" for o, c in
                                    sorted(tot["decal"].items()))
          + f" ; {np.mean(tot['duree']) if tot['duree'] else 0:.2f} s par "
          f"bande en moyenne (max {max(tot['duree'] or [0]):.2f} s)")


if __name__ == "__main__":
    main()

