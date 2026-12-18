"""Exactitude des limites selon leur origine (sans rien écrire).
Usage : python confiance.py <dossier_du_code>

Pour chaque révision validée, la détection est refaite comme en production
(profil actuel de l'émission ou de la chaîne), mais sans les repères
découpés dans cette révision (comme à la première vue). Chaque limite
détectée est comparée à la limite validée correspondante ; le tableau donne,
par origine (règle qui a posé la limite), la part de limites exactes.
Sert à régler detect.CONFIANCE : une origine est « sûre » si elle est presque
toujours exacte, « douteuse » si elle se trompe souvent.
"""
import glob, os, sys
import cadre                                # données de cette installation (outils/cadre.py)
detect, matin, DONNEES = cadre.charger(sys.argv[1])

pre, post = matin.paddings()
par = {}        # (chaîne, origine) -> [exactes, à 1 s, total]
niv = {}        # niveau -> [exactes, à 1 s, total]
pires = []
for v in sorted(glob.glob(os.path.join(matin.VER, "*.VPrj"))):
    name = os.path.splitext(os.path.basename(v))[0]
    meta = matin.load_json(os.path.join(matin.MES, name + ".json"), {})
    if not os.path.exists(os.path.join(matin.MES, name + ".npz")):
        continue
    tag, video = meta.get("channel", ""), meta.get("video", "")
    d = matin.load_npz(name, meta)
    fps = detect.fps_of(d)
    prof = next((p for p in (matin.load_profile(n) for n in
                             detect.profile_names(tag, video)) if p), None)
    infos = {}
    br, _, cuts, total = matin.quiet(
        detect.run_detection, d, None, prof, None, None, pre, post,
        reperes=matin.reperes_pour(tag, detect.group_of(video), name),
        grille=tag in detect.GRI_CHAINES, infos=infos)
    ref = detect.read_vprj(v)
    for (s, e), (is_, ie) in zip(br, infos["limites"]):
        hit = [(rs, re_) for rs, re_ in ref if min(re_, e) > max(rs, s)]
        for t, i, r in ((s, is_, hit[0][0] if hit else None),
                        (e, ie, hit[-1][1] if hit else None)):
            if i["origine"] == "bord":
                continue
            ok = r is not None and (abs(t - r) <= 0.1
                                    or detect.same_black(r, t, cuts, fps))
            pres = r is not None and abs(t - r) <= 1.0
            for dico, k in ((par, (tag, i["origine"])), (par, ("TOUTES", i["origine"])),
                            (niv, i["niveau"])):
                a = dico.setdefault(k, [0, 0, 0])
                a[0] += ok
                a[1] += pres
                a[2] += 1
            if not ok and i["niveau"] == "sûre":
                pires.append(f"   {name[:45]:<45} {detect.fmt(t)} {i['origine']} "
                             + ("pause en trop" if r is None else f"écart {t - r:+.2f} s"))

print("Origine         niveau     " + "exactes        à 1 s")
for (tag, o), (a, b, n) in sorted(par.items()):
    print(f"{tag:<7} {o:<14} {detect.CONFIANCE.get(o, '?'):<9} "
          f"{a:>3}/{n:<3} {100 * a / n:3.0f} %   {b:>3}/{n:<3} {100 * b / n:3.0f} %")
print("\nPar niveau :")
for k, (a, b, n) in sorted(niv.items()):
    print(f"  {k:<9} {a:>3}/{n:<3} exactes ({100 * a / n:.0f} %), "
          f"{b}/{n} à 1 s ({100 * b / n:.0f} %)")
print("\nLimites « sûres » fausses :")
print("\n".join(pires) or "   aucune")
