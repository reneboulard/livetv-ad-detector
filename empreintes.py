"""Empreintes automatiques : repères récoltés tout seuls aux limites validées.

Idée de l'utilisateur : ce qui entoure une limite de pause, côté pub (bumper,
habillage, commanditaire), revient souvent d'une pause à l'autre et d'un
enregistrement à l'autre de la même chaîne. À chaque validation, on prend
donc un extrait de quelques secondes :
  - juste APRÈS chaque début de pause validé (côté « debut ») ;
  - juste AVANT chaque fin de pause validée   (côté « fin »),
et on le cherche (son, puis image) dans toutes les révisions de la chaîne.
Le côté « émission » n'est pas récolté : mesuré le 2026-12-06, il ne revient
jamais dans un autre enregistrement.

Une empreinte n'est gardée que si elle a fait ses preuves sur les révisions :
  - retrouvée sur au moins MIN_ALIGNEES autres limites validées du même
    type, à l'image près (ou de l'autre côté d'un même court noir) ;
  - AUCUNE occurrence ailleurs (émission, milieu d'une pause, limite décalée).
Plusieurs longueurs sont essayées ; on garde celle qui retrouve le plus de
limites, puis la plus longue. Deux secondes fixes ne suffisent pas : c'est
le tri sur les révisions, pas la longueur, qui rend l'empreinte fiable.

Les empreintes gardées deviennent des repères `reperes\\<CHAINE>-auto-…npz`
(`role='pauses'`, `cote`, `auto`, `image_min`) que detect.py utilise comme
les repères marqués à la main ; `origines.json` reçoit leur enregistrement
d'origine. Tout est refait à chaque appel (les anciens -auto- sont remplacés).

Usage : python empreintes.py [CHAINE …] [--essai]     (--essai : rien d'écrit)
"""
import glob
import os
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lib"))
import numpy as np  # noqa: E402
import detect  # noqa: E402
import reglages  # noqa: E402
from langues import j as _j, jr as _jr  # noqa: E402
import matin  # noqa: E402

LONGUEURS = (2.0, 3.0, 5.0)   # s, essayées pour chaque limite
MIN_ALIGNEES = 2              # autres limites validées retrouvées, au moins
COUVERTURE_MIN = 0.5          # part des pauses (de ce côté) où elle doit être
                              # présente, dans les enregistrements où on la
                              # trouve : distingue un habillage d'une pub
IMAGE_MIN = 0.9               # corrélation de l'image exigée (en plus du son)
ECART_MAX = 10.0              # écart moyen de luminance toléré
PEREMPTION_JOURS = 30         # empreinte retirée si elle n'a été retrouvée
                              # sur aucune limite d'un enregistrement validé
                              # mesuré depuis ce nombre de jours
TOL = 0.1                     # s : « à l'image près » (comme detect.score)
PLAT_IMAGE = 2.0              # écart-type de luminance sous lequel l'extrait
                              # est trop uniforme (noir) pour être reconnu


def _charger(tag):
    """Révisions actives de la chaîne qui ont une empreinte audio."""
    recs = []
    for v in sorted(glob.glob(os.path.join(matin.VER, "*.VPrj"))):
        name = os.path.splitext(os.path.basename(v))[0]
        meta = matin.load_json(os.path.join(matin.MES, name + ".json"), {})
        if meta.get("channel") != tag or not meta.get("verite"):
            continue
        p = os.path.join(matin.MES, name + ".npz")
        if not os.path.exists(p):
            continue
        z = np.load(p)
        if "audio_fp" not in z.files:
            continue
        d = {k: z[k] for k in ("mean", "bright", "audio_db", "audio_block_s",
                               "audio_fp", "audio_fp_hop_s", "audio_offset",
                               "fps") if k in z.files}
        fps = detect.fps_of(d)
        total = len(d["mean"]) / fps
        aoff = float(d.get("audio_offset", 0.0))
        cuts = matin.quiet(detect.find_cuts, d, fps, aoff)
        ref = detect.read_vprj(v)
        lim = [(s, "debut") for s, e in ref if 1.0 < s < total - 1.0] + \
              [(e, "fin") for s, e in ref if 1.0 < e < total - 1.0]
        recs.append({"date": os.path.getmtime(p),      # date de la mesure
                     "name": name, "d": d, "fps": fps, "total": total,
                     "aoff": aoff, "hop": float(d["audio_fp_hop_s"]),
                     "F": detect._fpn(d["audio_fp"]), "cuts": cuts,
                     "ref": ref, "lim": lim,
                     "groupe": detect.group_of(meta.get("video", ""))})
    return recs


def _norme(M):
    M = M - M.mean(axis=1, keepdims=True)
    return M / np.maximum(np.linalg.norm(M, axis=1, keepdims=True), 1e-6)


def _extrait(r, b, cote, L):
    """Extrait de L s côté pub de la limite b : dictionnaire « repère »."""
    fps, hop = r["fps"], r["hop"]
    n = int(round(L * fps))
    fb = int(round(b * fps))
    j0 = fb if cote == "debut" else fb - n
    if j0 < 0 or j0 + n > len(r["d"]["mean"]):
        return None
    mean = r["d"]["mean"][j0:j0 + n]
    if float(np.std(mean.astype(np.float32))) < PLAT_IMAGE:
        return None
    tc = j0 / fps
    Lf = int(round(L / hop))
    ia = int(round((tc + r["aoff"]) / hop))
    if ia < 0 or ia + Lf > len(r["d"]["audio_fp"]):
        return None
    return {"mean": mean, "audio_fp": r["d"]["audio_fp"][ia:ia + Lf],
            # heure vidéo du début du clip moins celle de son 1er bloc audio
            "audio_offset": np.array(tc - (ia * hop - r["aoff"])),
            "fps": np.array(fps), "role": np.array("pauses"),
            "cote": np.array(cote), "auto": np.array(1),
            "image_min": np.array(IMAGE_MIN), "ecart_max": np.array(ECART_MAX),
            "longueur": np.array(L), "_tc": tc, "_ia": ia, "_Lf": Lf}


def _aligne(r, tb, cote):
    """La limite tb retombe-t-elle sur une limite validée de ce type ?"""
    for x, k in r["lim"]:
        if k == cote and (abs(tb - x) <= TOL or detect.same_black(
                x, tb, r["cuts"], r["fps"])):
            return x
    return None


def _autre_bord(r, bt, L, cote):
    """Un bumper encadre souvent la pause : il l'ouvre ET la referme. Une
    empreinte « debut » retrouvée dans les dernières secondes d'une pause
    validée (ou « fin » dans les premières) est ce même bumper à l'autre
    bout : ni une preuve, ni une faute. detect.py ne cherche d'ailleurs une
    empreinte « debut » qu'autour du début de la pause, et inversement."""
    for s, e in r["ref"]:
        if cote == "debut" and e - detect.REP_W <= bt and bt + L <= e + 0.5:
            return True
        if cote == "fin" and s - 0.5 <= bt and bt + L <= s + detect.REP_W:
            return True
    return False


def _trier(recs, journal=print):
    """Candidats de toutes les limites, notés sur toutes les révisions.
    Renvoie les candidats : dict avec `rep`, `ri` (enregistrement), `b`,
    `cote`, `L`, `alignees` [(n° d'enregistrement, limite)], `fausses`."""
    cands = []
    for L in LONGUEURS:
        lot = []
        for ri, r in enumerate(recs):
            for b, cote in r["lim"]:
                rep = _extrait(r, b, cote, L)
                if rep is not None:
                    lot.append({"rep": rep, "ri": ri, "b": b, "cote": cote,
                                "L": L, "alignees": [], "fausses": 0})
        if not lot:
            continue
        Lf = lot[0]["rep"]["_Lf"]
        Q = _norme(np.array([detect._fpn(c["rep"]["audio_fp"]).ravel()
                             for c in lot]))
        for rj, r in enumerate(recs):
            # Une empreinte n'est cherchée, donc jugée, qu'à sa cadence.
            ok = [detect.meme_cadence(c["rep"], r["fps"]) for c in lot]
            if not any(ok):
                continue
            F = r["F"]
            n = len(F) - Lf + 1
            if n <= 0:
                continue
            W = np.lib.stride_tricks.sliding_window_view(
                F, (Lf, F.shape[1]))[:, 0]
            hits = {}
            for a in range(0, n, 6000):
                R = _norme(W[a:a + 6000].reshape(-1, Q.shape[1])) @ Q.T
                ii, qq = np.nonzero(R >= detect.REPERE_R)
                for i, q in zip(ii, qq):
                    hits.setdefault(int(q), []).append((a + int(i),
                                                        float(R[i, q])))
            for q, hs in hits.items():
                if not ok[q]:
                    continue
                c = lot[q]
                hs.sort()
                pics, cur = [], [hs[0]]
                for h in hs[1:]:
                    if h[0] - cur[-1][0] <= 20:
                        cur.append(h)
                    else:
                        pics.append(max(cur, key=lambda x: x[1]))
                        cur = [h]
                pics.append(max(cur, key=lambda x: x[1]))
                for k, _ in pics:
                    t = k * r["hop"] - r["aoff"] + float(c["rep"]["audio_offset"])
                    bt, img, ec = detect.cale_image(r["d"], r["fps"],
                                                    c["rep"], t, journal=False)
                    if img < IMAGE_MIN or ec > ECART_MAX:
                        continue          # le son seul : pas une occurrence
                    tb = bt if c["cote"] == "debut" else bt + c["L"]
                    if rj == c["ri"] and abs(tb - c["b"]) <= 0.5:
                        continue          # elle-même
                    x = _aligne(r, tb, c["cote"])
                    if x is None and _autre_bord(r, bt, c["L"], c["cote"]):
                        continue          # même bumper à l'autre bout de la pause
                    if x is None:
                        c["fausses"] += 1
                    elif (rj, x) not in c["alignees"]:
                        c["alignees"].append((rj, x))
        cands += lot
    return cands


def _deja_couvert(recs, c, manuels):
    """Un repère marqué à la main reconnaît-il déjà cette limite ?"""
    r = recs[c["ri"]]
    for rep in manuels:
        if "serie" in rep and detect._norm_groupe(rep["serie"]) != \
                detect._norm_groupe(r["groupe"]):
            continue
        if str(rep.get("type", "")) == "logo":
            continue
        f = matin.quiet(detect.find_repere, r["d"], r["fps"], rep,
                        c["b"] - 10.0, c["b"] + 10.0)
        if f and abs((f[0] if c["cote"] == "debut" else f[1]) - c["b"]) <= TOL:
            return str(rep.get("_nom", "?"))
    return None


def recolter(tag, ecrire=True, journal=print, sans_manuels=False):
    """Refait les empreintes automatiques de la chaîne. Renvoie leur liste.
    `sans_manuels` (essai) : fait comme si aucun repère n'avait été marqué à
    la main, pour voir ce que la récolte retrouverait toute seule."""
    t0 = time.time()
    recs = _charger(tag)
    if len(recs) < 2:
        journal("  " + _j("j.empreintes.empreintes_moins_2_revisions", a=tag))
        return []
    cands = _trier(recs, journal)
    # Par limite : la longueur qui retrouve le plus de limites sans aucune
    # fausse occurrence, puis la plus longue.
    par = {}
    for c in cands:
        if c["fausses"] == 0 and len(c["alignees"]) >= MIN_ALIGNEES:
            k = (c["ri"], c["cote"], round(c["b"], 2))
            if k not in par or (len(c["alignees"]), c["L"]) > \
                    (len(par[k]["alignees"]), par[k]["L"]):
                par[k] = c
    bons = sorted(par.values(), key=lambda c: (-len(c["alignees"]), -c["L"],
                                               c["ri"], c["b"]))
    detect._REP_CACHE.clear()
    manuels = []
    for p in sorted(glob.glob(os.path.join(detect.REPERES_DIR, tag + "-*.npz"))):
        nom = os.path.basename(p)[len(tag) + 1:-4]
        if not nom.startswith("auto-") and not sans_manuels:
            rep = dict(np.load(p))
            rep["_nom"] = nom
            manuels.append(rep)
    gardes, couvert, n_man, n_film, n_pub, n_perime = [], set(), 0, 0, 0, 0
    for c in bons:
        cle = (c["ri"], c["cote"], round(c["b"], 1))
        if cle in couvert:
            continue                       # même séquence qu'une déjà gardée
        tous = {c["ri"]} | {rj for rj, _ in c["alignees"]}
        # Péremption : dernière fois où elle a été vue sur une limite validée
        c["vue"] = max(recs[i]["date"] for i in tous)
        if time.time() - c["vue"] > PEREMPTION_JOURS * 86400:
            n_perime += 1
            continue
        groupes = {recs[i]["groupe"] for i in tous}
        serie = None
        if len(groupes) == 1 and None not in groupes and "films" not in groupes:
            serie = groupes.pop()          # propre à une émission
        elif len(tous) == 1:
            n_film += 1                    # propre à un seul film : inutile
            continue                       # ailleurs (séquences répétées)
        # Habillage ou simple pub ? Un habillage revient à presque toutes les
        # pauses des enregistrements où on le trouve. Une pub tombée quelques
        # fois en tête de pause (Noovo : les pauses commencent toujours par
        # une pub) n'apparaît qu'une fois par enregistrement : écartée.
        n_cote = sum(1 for i in tous for _, k in recs[i]["lim"] if k == c["cote"])
        c["couverture"] = (1 + len(c["alignees"])) / max(n_cote, 1)
        if c["couverture"] < COUVERTURE_MIN:
            n_pub += 1
            continue
        if _deja_couvert(recs, c, manuels):
            n_man += 1
            couvert.add(cle)
            couvert.update((rj, c["cote"], round(x, 1)) for rj, x in c["alignees"])
            continue
        couvert.add(cle)
        couvert.update((rj, c["cote"], round(x, 1)) for rj, x in c["alignees"])
        c["serie"] = serie
        gardes.append(c)
    journal("  " + _j("j.empreintes.empreintes_revisions_limites_extraits", a=tag, b=len(recs), c=sum((len(r['lim']) for r in recs)), d=len(cands), e=len(bons), f=len(gardes), g=n_man, h=n_film, i=n_pub, j=n_perime, k=PEREMPTION_JOURS, l=f"{time.time() - t0:.0f}"))
    for i, c in enumerate(gardes, 1):
        c["nom"] = f"{tag}-auto-{c['cote'][0]}{i:02d}"
        ou = sorted({recs[rj]["name"][:28] for rj, _ in c["alignees"]})
        journal(f"    {c['nom']}  {c['cote']:<5} " + _j(
                    "j.empreintes.detail", a=f"{c['L']:.0f}", b=recs[c["ri"]]["name"][:40],
                    c=detect.fmt(c["b"]), d=len(c["alignees"]), e=len(ou), f=f"{100 * c['couverture']:.0f}")
                + (_j("j.empreintes.detail_emission", a=c["serie"]) if c["serie"] else ""))
    if ecrire:
        _ecrire(tag, recs, gardes)
    return gardes


def _ecrire(tag, recs, gardes):
    """Remplace les repères -auto- de la chaîne et leurs origines."""
    for p in glob.glob(os.path.join(detect.REPERES_DIR, tag + "-auto-*.npz")):
        os.remove(p)
    po = os.path.join(detect.REPERES_DIR, "origines.json")
    orig = {k: v for k, v in matin.load_json(po, {}).items()
            if not k.startswith(tag + "-auto-")}
    for c in gardes:
        rep = {k: v for k, v in c["rep"].items() if not k.startswith("_")}
        rep["origine"] = np.array(recs[c["ri"]]["name"])
        rep["origine_t"] = np.array(c["b"])
        rep["alignees"] = np.array(len(c["alignees"]))
        rep["vue"] = np.array(time.strftime("%Y-%m-%d", time.localtime(c["vue"])))
        if c.get("serie"):
            rep["serie"] = np.array(c["serie"])
        with reglages.ecriture(os.path.join(detect.REPERES_DIR, c["nom"] + ".npz"), "wb") as f:
            np.savez(f, **rep)
        orig[c["nom"]] = recs[c["ri"]]["name"]
    with reglages.ecriture(po, encoding="utf-8") as f:
        import json
        json.dump(orig, f, ensure_ascii=False, indent=1, sort_keys=True)
    detect._REP_CACHE.clear()


if __name__ == "__main__":
    essai = "--essai" in sys.argv
    tags = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not tags:
        metas = [matin.load_json(p, {}) for p in
                 glob.glob(os.path.join(matin.MES, "*.json"))]
        tags = sorted({m.get("channel", "") for m in metas
                       if m.get("verite")} - {""})
    for tag in tags:
        recolter(tag, ecrire=not essai)
