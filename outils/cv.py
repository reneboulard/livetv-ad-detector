"""Validation croisée par chaîne avec un detect.py donné (sans rien écrire).
Usage : python cv.py <dossier_du_code>

Deux notes par chaîne :
  - ligne « CBFT aucun 12/34 | … » : avec TOUS les repères, comme en
    production sur des enregistrements déjà connus. Sert à vérifier qu'un
    changement ne fait rien reculer ;
  - ligne « # sans fuite CBFT … » : chaque révision est notée sans les
    repères découpés en elle (reperes\\origines.json). C'est l'estimation
    de ce qu'on obtient sur un enregistrement jamais vu ; « m » = pauses
    manquées, « t » = pauses en trop.
"""
import glob, os, sys
import cadre                                # données de cette installation (outils/cadre.py)
detect, matin, DONNEES = cadre.charger(sys.argv[1])

SANS = hasattr(matin, "reperes_pour")      # ancien matin.py : une seule note
pre, post = matin.paddings()
by = {}
for v in sorted(glob.glob(os.path.join(matin.VER, "*.VPrj"))):
    name = os.path.splitext(os.path.basename(v))[0]
    meta = matin.load_json(os.path.join(matin.MES, name + ".json"), {})
    if os.path.exists(os.path.join(matin.MES, name + ".npz")):
        by.setdefault(meta.get("channel", ""), []).append((name, meta))
cadre.exiger_revisions(sum(len(v) for v in by.values()), DONNEES)


def noter(f, p, reps):
    br, _, cuts, _ = matin.quiet(detect.run_detection, f["d"], None, p,
                                 None, None, f.get("pre", pre), f.get("post", post), reperes=reps,
                                 grille=f["tag"] in detect.GRI_CHAINES)
    return detect.score(br, f["ref"], f["total"], cuts=cuts,
                        fps=detect.fps_of(f["d"]))


for tag, items in sorted(by.items()):
    files = matin.prepare(items, pre, post)
    if SANS:
        sans, res = matin.evaluate(files, files, pre, post, len(files) >= 2,
                                   les_deux=True)
    else:
        sans, res = None, matin.evaluate(files, files, pre, post,
                                         len(files) >= 2)
    print(tag, " | ".join(f"{k} {r[0]}/{r[1]}" for k, r in res.items()))
    if sans:
        print("# sans fuite", tag, " | ".join(
            f"{k} {r[0]}/{r[1]} {r[2]}m {r[3]}t" for k, r in sans.items()))
    # détail par fichier avec le profil de la chaîne actuellement choisi
    prof = matin.load_profile(tag)
    kind = (prof or {}).get("choix", "aucun")
    for f in files:
        train = [g for g in files if g is not f] or files
        p = matin.build(kind, train)
        tous = detect.load_reperes(tag, f["groupe"])
        s = noter(f, p, tous)
        suite = ""
        if SANS:
            propres = matin.reperes_pour(tag, f["groupe"], f["name"])
            if len(propres) != len(tous):
                z = noter(f, p, propres)
                suite = (f"  | sans ses repères {z['exactes']}/{z['limites']}"
                         f" manquées {z['manquees']} en trop {z['en_trop']}")
        print(f"   {kind:<14} {f['name'][:50]:<50} {s['exactes']}/{s['limites']}"
              f"  max {s['ecart_max']:.1f} s  manquées {s['manquees']} en trop {s['en_trop']}"
              + suite)
