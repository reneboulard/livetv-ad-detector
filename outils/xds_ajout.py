"""Ajoute le XDS (noms des éléments diffusés) aux mesures existantes dont le
.ts est encore présent. Seules les clés xds_* sont ajoutées ou remplacées.
Usage : python xds_ajout.py [nom_de_mesure ...]   (sans argument : toutes)"""
import glob, json, os, shutil, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import xds
import reglages
import numpy as np

MES = reglages.donnees("mesures")           # réglage « donnees » (avant : à côté du code)
want = set(sys.argv[1:])
for js in sorted(glob.glob(os.path.join(MES, "*.json"))):
    name = os.path.splitext(os.path.basename(js))[0]
    if want and name not in want:
        continue
    video = json.load(open(js, encoding="utf-8-sig")).get("video", "")
    npz = os.path.join(MES, name + ".npz")
    if not (os.path.exists(npz) and os.path.exists(video)):
        print(f"--  {name} : .ts ou mesures absents")
        continue
    d = dict(np.load(npz))
    d.update(xds.measure(video))
    tmp = npz[:-4] + ".tmp.npz"
    np.savez_compressed(tmp, **d)
    os.replace(tmp, npz)
    print(f"OK  {name} : {len(d['xds_t'])} changements de nom XDS "
          f"(titre « {d['xds_titre']} »)")
