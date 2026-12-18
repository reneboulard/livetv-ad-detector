"""Empreintes éphémères de pubs : « ce passage a-t-il déjà été entendu comme
pub ? » (idée de l'utilisateur, 2026-12-06).

La même pub repasse des dizaines de fois en quelques semaines, sur toutes les
chaînes. À chaque validation, on garde donc le son des pauses INTÉRIEURES
validées (pas le début ni la fin du fichier, qui contiennent l'émission
d'avant ou d'après) dans pubs\\<enregistrement>.npz, pendant PEREMPTION_JOURS.
Pour un nouvel enregistrement, carte() dit quels passages ont déjà été
entendus dans cette bibliothèque.

Ce que la mesure du 2026-12-06 a montré (README, « Empreintes éphémères ») :
  - presque aucune fausse reconnaissance dans le programme (0 à 3 s par heure) ;
  - une pause où rien n'est reconnu est suspecte, mais 1 vraie pause sur 7
    n'a rien de reconnu après une semaine : c'est un SIGNALEMENT pour la
    validation, le détecteur ne retire rien tout seul ;
  - inutile pour caler une limite (1er passage reconnu à 11-15 s du début).

Reconnaissance : un code de 15 bits par bloc de 0,05 s (signe des différences
d'énergie entre bandes voisines et blocs voisins de l'empreinte audio de
measure.py). Deux passages concordent s'ils ont au moins K codes identiques au
même décalage sur W blocs ; un passage reconnu dure au moins MIN_RUN blocs.

Usage : python ephemeres.py            synchronise la bibliothèque
        python ephemeres.py <nom>      passages reconnus dans un enregistrement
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
import matin  # noqa: E402
from langues import j as _j  # noqa: E402

PEREMPTION_JOURS = 30   # une pause validée sert de référence pendant 30 jours
W, K = 40, 8            # fenêtre (blocs de 0,05 s) et codes concordants exigés
TROU, MIN_RUN = 20, 60  # trous comblés (1 s) ; passage reconnu minimal (3 s)
LOT = 1500000           # blocs de bibliothèque traités à la fois (mémoire)


def dossier():
    """pubs\\ à côté de mesures\\ (suit le mode d'essai de l'outil)."""
    p = os.path.join(os.path.dirname(matin.MES), "pubs")
    os.makedirs(p, exist_ok=True)
    return p


def codes(fp):
    """(codes de 15 bits, blocs utilisables) d'une empreinte audio."""
    E = np.asarray(fp, np.float32)
    d = E[:, :-1] - E[:, 1:]
    b = (d[1:] - d[:-1]) > 0
    c = (b * (1 << np.arange(15))).sum(axis=1).astype(np.int32)
    c = np.concatenate(([0], c))
    m = E.mean(axis=1)
    ok = (E.max(axis=1) - E.min(axis=1)) > 6.0       # pas un bloc plat
    ok &= m > np.percentile(m, 5) + 3.0              # pas un silence
    ok[0] = False
    return c, ok


def _temps(d, n):
    """Heure vidéo de chaque bloc audio."""
    return np.arange(n) * float(d["audio_fp_hop_s"]) - float(d.get("audio_offset", 0.0))


def enregistrer(nom):
    """Écrit pubs\\<nom>.npz à partir des mesures et de la révision validée.
    Renvoie False si l'enregistrement n'a pas d'empreinte audio."""
    z = np.load(os.path.join(matin.MES, nom + ".npz"))
    if "audio_fp" not in z.files:
        return False
    d = {k: z[k] for k in ("audio_fp_hop_s", "audio_offset") if k in z.files}
    fps = float(z["fps"]) if "fps" in z.files else 30000 / 1001
    total = len(z["mean"]) / fps
    c, ok = codes(z["audio_fp"])
    t = _temps(d, len(c))
    ref = detect.read_vprj(os.path.join(matin.VER, nom + ".VPrj"))
    morceaux = []
    for s, e in ref:
        if s > 0.05 and e < total - 1.0:             # pauses intérieures
            m = (t >= s) & (t < e)
            morceaux.append(np.where(ok[m], c[m], -1))
            morceaux.append(np.full(W, -1, np.int32))  # séparateur
    cc = np.concatenate(morceaux).astype(np.int32) if morceaux else np.zeros(0, np.int32)
    meta = matin.load_json(os.path.join(matin.MES, nom + ".json"), {})
    with reglages.ecriture(os.path.join(dossier(), nom + ".npz"), "wb") as f:
        np.savez_compressed(f, codes=cc,
                            chaine=np.array(meta.get("channel", "")),
                            date=np.array(os.path.getmtime(os.path.join(matin.MES, nom + ".npz"))),
                            hop=np.array(float(z["audio_fp_hop_s"])))
    return True


def synchroniser():
    """Met la bibliothèque d'accord avec les révisions actives : ajoute ou
    refait celles qui ont changé, retire celles qui ne sont plus actives ou
    qui ont plus de PEREMPTION_JOURS jours. Renvoie une ligne de résumé."""
    lim = time.time() - PEREMPTION_JOURS * 86400
    voulus = {}
    for fn in glob.glob(os.path.join(matin.MES, "*.json")):
        nom = os.path.basename(fn)[:-5]
        npz = os.path.join(matin.MES, nom + ".npz")
        ver = os.path.join(matin.VER, nom + ".VPrj")
        if not (matin.load_json(fn, {}).get("verite") and os.path.exists(npz)
                and os.path.exists(ver)) or os.path.getmtime(npz) < lim:
            continue
        voulus[nom] = max(os.path.getmtime(ver), os.path.getmtime(npz))
    faits = retires = 0
    for p in glob.glob(os.path.join(dossier(), "*.npz")):
        if os.path.basename(p)[:-4] not in voulus:
            os.remove(p)
            retires += 1
    for nom, mt in voulus.items():
        p = os.path.join(dossier(), nom + ".npz")
        if not os.path.exists(p) or os.path.getmtime(p) < mt:
            faits += bool(enregistrer(nom))
    n, h = _taille()
    return "  " + _j("j.ephemeres.bibliotheque", a=n, b=f"{h:.1f}", c=faits, d=retires, e=PEREMPTION_JOURS)


def _fichiers(sauf=None, avant=None):
    out = []
    for p in sorted(glob.glob(os.path.join(dossier(), "*.npz"))):
        if os.path.basename(p)[:-4] == sauf:
            continue
        z = np.load(p)
        if avant is not None and float(z["date"]) >= avant:
            continue
        if len(z["codes"]):
            out.append(z["codes"])
    return out


def _taille():
    fs = _fichiers()
    return len(fs), sum(int((f >= 0).sum()) for f in fs) * 0.05 / 3600


def carte(d, sauf=None, avant=None):
    """Blocs audio de l'enregistrement déjà entendus comme pub.
    `sauf` : nom d'un enregistrement à ignorer (lui-même, s'il est validé) ;
    `avant` : ne prendre que les pauses mesurées avant cette date (essais).
    Renvoie (masque par bloc, heure vidéo de chaque bloc, infos)."""
    c, ok = codes(d["audio_fp"])
    t = _temps(d, len(c))
    m = np.zeros(len(c), bool)
    fs = _fichiers(sauf, avant)
    infos = {"n": len(fs),
             "heures": round(sum(int((f >= 0).sum()) for f in fs) * 0.05 / 3600, 1)}
    lot, n_lot = [], 0
    for f in fs + [None]:
        if f is not None:
            lot.append(f)
            n_lot += len(f)
        if lot and (f is None or n_lot >= LOT):
            m |= _concorde(c, ok, np.concatenate(lot))
            lot, n_lot = [], 0
    # combler les trous courts, écarter les passages trop brefs
    idx = np.nonzero(m)[0]
    if len(idx):
        g = np.diff(idx)
        sel = (g > 1) & (g <= TROU)
        for a, b in zip(idx[:-1][sel], idx[1:][sel]):
            m[a:b] = True
        for a, b in detect.runs(m):
            if b - a < MIN_RUN:
                m[a:b] = False
    return m, t, infos


def _concorde(c, ok, lc):
    """Blocs de la requête qui ont au moins K codes identiques, au même
    décalage, sur W blocs, avec un passage de la bibliothèque lc."""
    m = np.zeros(len(c), bool)
    order = np.argsort(lc, kind="stable")
    ls = lc[order]
    val = ls[ls >= 0]
    if not len(val):
        return m
    cnt = np.bincount(val, minlength=1 << 15)
    banal = cnt > 50 * max(1.0, len(val) / (1 << 15))   # codes trop communs
    qi = np.nonzero(ok & ~banal[c])[0]
    qc = c[qi]
    lo = np.searchsorted(ls, qc, "left")
    hi = np.searchsorted(ls, qc, "right")
    n = hi - lo
    if not n.sum():
        return m
    q = np.repeat(qi, n)
    li = order[np.repeat(lo, n) + np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)]
    key = (li.astype(np.int64) - q) * (1 << 22) + q     # (décalage, bloc)
    o = np.argsort(key)
    key, q = key[o], q[o]
    i = np.arange(len(key))
    dense = ((np.searchsorted(key, key + W, "left") - i >= K)
             | (i - np.searchsorted(key, key - W, "right") + 1 >= K))
    m[q[dense]] = True
    return m


def intervalles(d, sauf=None, avant=None):
    """Passages déjà entendus comme pub : ([(début, fin)] en heure vidéo, infos)."""
    if "audio_fp" not in d:
        return [], {"n": 0, "heures": 0.0, "sans_son": True}
    m, t, infos = carte(d, sauf, avant)
    hop = float(d["audio_fp_hop_s"])
    return [(max(0.0, float(t[a])), float(t[b - 1]) + hop)
            for a, b in detect.runs(m)], infos


def secondes(iv, s, e):
    """Secondes reconnues entre s et e."""
    return sum(max(0.0, min(e, y) - max(s, x)) for x, y in iv)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        nom = " ".join(sys.argv[1:])
        d = dict(np.load(os.path.join(matin.MES, nom + ".npz")))
        iv, infos = intervalles(d, sauf=nom)
        print(f"{nom} : bibliothèque {infos}")
        for s, e in iv:
            print(f"  {detect.fmt(s)} - {detect.fmt(e)}  ({e - s:.0f} s)")
    else:
        print(synchroniser())
