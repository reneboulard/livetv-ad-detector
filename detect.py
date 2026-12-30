"""Passe 2 : mesures (.npz) -> pauses publicitaires (.edl), + comparaison.

Usage :
  python detect.py mesures.npz sortie.edl [--ref comskip.edl]
                   [--fps 29.97003] [--audio-offset 0.0] [--mode logo|black]

--audio-offset : secondes à retirer aux temps audio pour les aligner sur la
                 vidéo (début vidéo - début audio, donné par ffprobe).
"""
import argparse
import os as _os
import sys as _sys

# Copie locale de numpy (lib\), voir measure.py.
_sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                                  "lib"))
import numpy as np  # noqa: E402
import grille  # noqa: E402
import reglages  # noqa: E402
from langues import j as _j, jr as _jr, traduire_message as _tm  # noqa: E402

AD_LENGTHS = np.array([10, 15, 20, 30, 45, 60, 90, 120], float)


def runs(mask):
    """Liste des (début, fin_exclue) des suites de True."""
    m = np.concatenate([[False], mask, [False]]).astype(np.int8)
    d = np.diff(m)
    return list(zip(np.where(d == 1)[0], np.where(d == -1)[0]))


def rolling_median(x, k):
    if k <= 1:
        return x
    pad = k // 2
    xp = np.pad(x, pad, mode="edge")
    win = np.lib.stride_tricks.sliding_window_view(xp, k)
    return np.median(win, axis=1)[: len(x)]


# ---------------------------------------------------------------- coupures
def find_cuts(d, fps, audio_offset):
    mean, bright = d["mean"], d["bright"]
    floor = np.percentile(mean, 0.5)
    black = (mean <= floor + 8) & (bright < 0.01)

    db = d["audio_db"]
    blk = float(d["audio_block_s"])
    sil_th = max(np.percentile(db, 2) + 6, -60)
    silent = db < sil_th

    cuts = []
    for a, b in runs(black):
        t = (a + b - 1) / 2 / fps
        i = int((t + audio_offset) / blk)
        lo, hi = max(i - 5, 0), min(i + 6, len(silent))
        has_sil = bool(silent[lo:hi].any()) if hi > lo else False
        # bs/be : fin de pause = 1re image noire incluse ; début = après le noir
        cuts.append((t, (b - a) / fps, has_sil, (a + 1) / fps, b / fps))
    print(_j("j.detect.noir_seuil_lum_images", a=f"{floor + 8:.1f}", b=black.sum(), c=len(cuts), d=sum((c[2] for c in cuts)), e=f"{sil_th:.1f}"))
    return cuts


def snap(t, cuts, edge, win=10.0):
    """Cale t sur la coupure noire la plus proche.

    edge="start" : début de pause = fin de la séquence noire (la pub commence
    après le noir) ; edge="end" : fin de pause = début de la séquence noire.
    Les noirs restent ainsi du côté du programme, comme dans une révision
    manuelle sous VideoReDo.
    """
    best, bd = None, win
    for c, _, sil, bs, be in cuts:
        dd = abs(c - t) - (1.0 if sil else 0.0)  # bonus aux coupures avec silence
        if dd < bd:
            best, bd = (be if edge == "start" else bs), dd
    return t if best is None else best


# ------------------------------------------------------------------- logo
def logo_presence(d, logo=None):
    # Cache : le calcul est le plus coûteux de la détection, et la
    # calibration relance la détection plusieurs fois sur les mêmes mesures.
    if logo is not None:
        _vu(logo)
        key = "_pres_" + str(logo["_nom"])
        if key not in d:
            d[key] = _logo_gabarit(d, logo)
        return d[key]
    if "_pres" in d:
        return d["_pres"]
    d["_pres"] = _logo_presence(d)
    return d["_pres"]


def _logo_gabarit(d, logo):
    """Logo d'émission imposé par un repère de type « logo » (ex. bloc rouge
    « le téléjournal », coin bas-gauche, présent aussi pendant les directs
    où le logo de la chaîne disparaît) : part des pixels de contour du
    gabarit présents dans le coin."""
    bits = d["logo"]
    shape = tuple(d["logo_shape"])
    npx = int(np.prod(shape))
    coin = int(logo["coin"])
    m = np.zeros(shape, bool)
    m[coin] = logo["masque"].astype(bool)
    m = m.ravel()
    names = ["haut-gauche", "haut-droit", "bas-gauche", "bas-droit"]
    print(_jr("j.detect.logo_gabarit_coin_pixels", a=logo['_nom'], b=names[coin], c=int(m.sum())))
    n = len(bits)
    pres = np.empty(n, np.float32)
    for s in range(0, n, 4000):
        u = np.unpackbits(bits[s:s + 4000], axis=1)[:, :npx].astype(bool)
        pres[s:s + 4000] = u[:, m].mean(1)
    return pres


def _logo_presence(d):
    bits = d["logo"]
    shape = tuple(d["logo_shape"])
    npx = int(np.prod(shape))
    n = len(bits)
    freq = np.zeros(npx, np.float64)
    for s in range(0, n, 4000):
        freq += np.unpackbits(bits[s:s + 4000], axis=1)[:, :npx].sum(0)
    freq /= n
    f4 = freq.reshape(shape)
    th = max(0.3, 0.6 * f4.max())
    counts = (f4 > th).reshape(4, -1).sum(1)
    corner = int(np.argmax(counts))
    names = ["haut-gauche", "haut-droit", "bas-gauche", "bas-droit"]
    print(_j("j.detect.logo_coin_pixels_contour", a=names[corner], b=counts[corner], c=f"{th:.2f}"))
    if counts[corner] < 15:
        return None
    mask = np.zeros(shape, bool)
    mask[corner] = f4[corner] > th
    mask = mask.ravel()
    pres = np.empty(n, np.float32)
    for s in range(0, n, 4000):
        u = np.unpackbits(bits[s:s + 4000], axis=1)[:, :npx].astype(bool)
        pres[s:s + 4000] = u[:, mask].mean(1)
    return pres


def scene_refine(t, d, fps, audio_offset, win=2.0):
    """Changement de plan le plus franc autour de t (sans image noire).

    Score = saut d'image relatif au mouvement local, + bonus si le son
    plonge au même instant. Renvoie le temps de la 1re image du nouveau plan.
    """
    diff, db = d["diff"], d["audio_db"]
    blk = float(d["audio_block_s"])
    i0 = max(int((t - win) * fps), 1)
    i1 = min(int((t + win) * fps), len(diff) - 1)
    if i1 <= i0:
        return t
    med = np.median(diff[max(i0 - 300, 0):i1 + 300]) + 0.5
    best, bs = t, -1.0
    for i in range(i0, i1):
        s = diff[i] / med
        a = int((i / fps + audio_offset) / blk)
        if 1 <= a < len(db) - 1 and db[a - 1:a + 2].min() < -50:
            s += 5.0
        if s > bs:
            best, bs = i / fps, s
    return best


TPL_HALF = 3.0   # demi-largeur (s) du modèle de transition


def diff_profile(d, fps, t):
    """Profil des sauts d'image autour de t, normalisé (pour corrélation)."""
    h = int(TPL_HALF * fps)
    i = int(round(t * fps))
    if i - h < 0 or i + h + 1 > len(d["diff"]):
        return None
    x = np.log1p(d["diff"][i - h:i + h + 1].astype(np.float64))
    x -= x.mean()
    n = np.linalg.norm(x)
    return x / n if n > 0 else None


def template_refine(t, tpl, d, fps, win=2.5):
    """Position où le profil local ressemble le plus au modèle appris."""
    best, bc = None, 0.4          # corrélation minimale pour faire confiance
    for k in range(-int(win * fps), int(win * fps) + 1):
        tt = t + k / fps
        p = diff_profile(d, fps, tt)
        if p is None:
            continue
        c = float(np.dot(p, tpl))
        if c > bc:
            best, bc = tt, c
    return best


def jumps(d, fps, t0, t1, k=15, min_score=15.0):
    """Les k plus gros sauts d'image entre t0 et t1 : [(temps, force)],
    force = saut / mouvement médian local."""
    diff = d["diff"]
    i0 = max(int(t0 * fps), 1)
    i1 = min(int(t1 * fps), len(diff) - 1)
    if i1 <= i0:
        return []
    med = np.median(diff[max(i0 - 600, 0):i1 + 600]) + 0.5
    seg = diff[i0:i1] / med
    idx = np.argsort(seg)[::-1][:k]
    return [((i0 + j) / fps, float(seg[j])) for j in idx
            if seg[j] > min_score]


# ------------------------------------------------- origine des limites
# Chaque limite garde le nom de la règle qui l'a posée (ou confirmée) :
# c'est ce qui permet de dire à l'utilisateur lesquelles vérifier. Le niveau
# de confiance de chaque origine vient de la mesure faite sur les révisions
# validées (outils\confiance.py : part des limites exactes par origine).
# Niveaux par défaut, d'après la mesure du 2026-12-06 sur 50 révisions,
# toutes chaînes (limites exactes) : répétition 26/27, noir 119/133,
# repère 83/100, grille 59/81, modèle 19/35, coupe 21/63, xds 2/27.
# matin.niveau_limite les remplace par la mesure propre à chaque chaîne
# (profils\confiance.json) dès qu'elle porte sur assez de limites.
CONFIANCE = {
    "répétition": "sûre",
    "noir": "probable", "repère": "probable", "grille": "probable",
    "empreinte": "probable", "bumper": "probable",
    "durée": "probable", "habillage": "probable", "saut": "probable",
    "modèle": "douteuse", "coupe": "douteuse", "repli-noirs": "douteuse",
    "xds": "douteuse", "noirs-seuls": "douteuse", "logo": "douteuse",
    "claude": "probable",
    "bord": "bord",
}


def _cle(t):
    return round(float(t), 3)


def _note_src(src, t, label):
    if src is not None:
        src[_cle(t)] = label


def duration_refine(s, e_raw, d, fps, profile, at_start, cuts=None, src=None):
    """Mode « durées » (ex. Radio-Canada : pauses de durée fixe, logo qui
    disparaît avant la pause et revient après la reprise).
      fin   = plus gros saut d'image avant le retour du logo ;
      début = saut, après la disparition du logo, qui donne une durée de
              pause apprise (à 2,5 images près)."""
    fd = profile.get("fen_debut", 35.0)
    ff = profile.get("fen_fin", 50.0)
    E = jumps(d, fps, e_raw - ff, e_raw + 2.0)
    if not E:
        return None
    te = max(E, key=lambda x: x[1])[0]
    if at_start:
        _note_src(src, te, "saut")
        return 0.0, te
    tol = 2.5 / fps
    durs = profile["durees"]
    S = [ts for ts, _ in jumps(d, fps, s - 3.0, s + fd, k=40)
         if ts < te and any(abs(te - ts - D) <= tol for D in durs)]
    if not S:
        # Aucune durée connue (nouvelle émission, pauses plus courtes) :
        # noirs dans les mêmes fenêtres. Début = 1er noir autour du départ
        # du logo ; fin = dernier noir avant son retour (le programme
        # reprend sur un noir, le logo revient plus tard). Fenêtres plus
        # serrées que pour les durées : quand le programme reprend SANS noir,
        # un noir plus lointain est celui qui sépare deux pubs (validation
        # croisée CBFT : 36/52, erreurs > 5 s : 9 au lieu de 13).
        ws = min(fd, 20.0)
        we = min(ff, 35.0)
        if cuts:
            bs_ = [c for c in cuts if s - 6.0 <= c[0] <= s + ws]
            be_ = [c for c in cuts if e_raw - we <= c[0] <= e_raw + 2.0]
            if bs_ and be_:
                ts, te2 = bs_[0][4], be_[-1][3]
                if te2 - ts >= 30.0:
                    _note_src(src, ts, "repli-noirs")
                    _note_src(src, te2, "repli-noirs")
                    return ts, te2
        return None
    # Le PREMIER saut qui donne une durée apprise : un saut plus loin qui
    # tombe aussi sur une durée connue est le plus souvent une coïncidence
    # (validation croisée CBFT : 23/36 contre 21/36 pour le plus fort).
    _note_src(src, min(S), "durée")
    _note_src(src, te, "durée")
    return min(S), te


def refine(t, kind, cuts, d, fps, audio_offset, profile=None, src=None):
    """Cale une limite de pause.

    1. modèle de transition appris pour la chaîne (profil), s'il y en a un ;
    2. image noire proche (fin de pause : jusqu'à 10 s avant, car le logo
       revient souvent après le noir de reprise) ;
    3. sinon, changement de plan le plus franc.
    """
    tpl = (profile or {}).get("tpl_" + kind)
    if tpl is not None:
        r = template_refine(t, np.array(tpl), d, fps)
        if r is not None:
            _note_src(src, r, "modèle")
            return r
    lo, hi = (3.0, 3.0) if kind == "start" else (10.0, 1.5)
    near = [c for c in cuts if t - lo <= c[0] <= t + hi]
    if near:
        r = snap(t, near, kind, win=max(lo, hi))
        # (snap rend t tel quel si aucun noir n'est assez proche)
        _note_src(src, r, "noir" if r != t else "logo")
        return r
    r = scene_refine(t, d, fps, audio_offset)
    _note_src(src, r, "coupe")
    return r


NEXT_SHOW = 300.0   # s avant la fin prévue où peut commencer l'émission suivante


DEBUT_TARDIF = 60.0   # s après la marge de début (voir detect_logo)


def detect_logo(d, fps, cuts, min_break, merge_gap, delay=0.0,
                audio_offset=0.0, raw_out=None, profile=None, pre=0.0,
                post=0.0, logo=None, src=None):
    """delay : secondes entre la reprise du programme et le retour du logo
    (0 pour Noovo, ~24,6 s pour TVA). raw_out reçoit les intervalles bruts
    sans logo, pour la calibration."""
    pres = logo_presence(d, logo)
    if pres is None:
        print(_j("j.detect.pas_logo_exploitable_mode"))
        return None
    step = int(d["logo_step"])
    sfps = fps / step
    sm = rolling_median(pres, int(sfps * 3) | 1)
    ref_level = np.percentile(sm, 80)
    th, th_hi = 0.5 * ref_level, 0.8 * ref_level
    # Hystérésis : le logo disparaît sous th, mais il ne « revient »
    # qu'au-dessus de th_hi (certaines chaînes le font réapparaître en fondu).
    absent = np.zeros(len(sm), bool)
    off = False
    for i, v in enumerate(sm):
        off = (v < th_hi) if off else (v < th)
        absent[i] = off
    print(_j("j.detect.logo_present_temps_seuils", a=f"{100 * (1 - absent.mean()):.0f}", b=f"{th:.2f}", c=f"{th_hi:.2f}"))

    iv = [(a / sfps, b / sfps) for a, b in runs(absent)]
    merged = []
    for s, e in iv:
        if merged and s - merged[-1][1] < merge_gap:
            merged[-1] = (merged[-1][0], e)
        else:
            merged.append((s, e))
    if raw_out is not None:
        raw_out.extend(merged)
    total = len(d["mean"]) / fps
    out = []
    for i, (s, e) in enumerate(merged):
        # Avant le début prévu (marge Emby) ou après la fin prévue, on est
        # forcément hors programme : on étend la coupure au bord du fichier.
        # L'émission précédente peut déborder un peu sur la marge (Télé-Québec :
        # fin à +9 / +20 s) : une absence qui commence jusqu'à DEBUT_TARDIF s
        # après la marge est encore la pause d'avant le programme.
        # Seulement pour la PREMIÈRE absence du fichier, le logo étant présent
        # depuis le tout début (émission précédente sur la même chaîne) :
        # ailleurs (bulletin de nouvelles), une absence peu après la marge est un direct.
        at_start = s < max(pre, 1.0) or (
            i == 0 and pre > 1.0 and s >= 1.0 and s < pre + DEBUT_TARDIF)
        # Seule la DERNIÈRE absence de logo peut aller jusqu'au bout du
        # fichier (un enregistrement plus court que prévu déplace la marge
        # de fin sur de vraies pauses). Elle y va si elle se termine dans
        # la marge de fin : le logo qui suit est alors celui de l'émission
        # suivante. Plus tôt, c'est le programme qui reprend (un dernier
        # segment peut durer moins de 5 min).
        last = i == len(merged) - 1
        at_end = e > total - 1.0 or (last and e > total - max(post, 1.0))
        # Fin de l'émission précédente : le fichier commence avec le logo et
        # celui-ci disparaît sur un noir dans la marge de début. L'habillage
        # qui suit est une série de noirs rapprochés (≤ 8 s) ; le programme
        # commence après le dernier.
        # (pas pour une absence « tardive » : les noirs y sont la fin de
        # l'émission précédente, le programme commence au retour du logo)
        if at_start and 1.0 < s < max(pre, 1.0) and not at_end:
            chain = [c[3] for c in cuts if abs(c[3] - s) <= 1.0][:1]
            for c in cuts:
                if chain and chain[-1] < c[3] <= chain[-1] + 8.0:
                    chain.append(c[3])
            if len(chain) >= 2 and chain[-1] < e:
                _note_src(src, chain[-1], "habillage")
                out.append((0.0, chain[-1]))
                continue
        e_raw = e
        if not at_end:
            e -= delay          # le programme reprend avant le retour du logo
        if e - s < min_break and not (at_start or at_end):
            continue
        if profile and profile.get("durees") and not at_end:
            r = duration_refine(s, e_raw, d, fps, profile, at_start, cuts,
                                src)
            if r is not None:
                out.append(r)
                continue
        s2 = 0.0 if at_start else refine(s, "start", cuts, d, fps,
                                         audio_offset, profile, src)
        e2 = total if at_end else refine(e, "end", cuts, d, fps,
                                         audio_offset, profile, src)
        if e2 - s2 >= 5.0:
            out.append((s2, e2))
    # Sécurité : jamais de pauses qui se chevauchent dans l'.edl.
    fused = []
    for s, e in sorted(out):
        if fused and s <= fused[-1][1]:
            fused[-1] = (fused[-1][0], max(fused[-1][1], e))
        else:
            fused.append((s, e))
    return fused


def build_profile(d, fps, raw, ref, total, pre, post):
    """Apprend un profil de chaîne à partir d'une révision VideoReDo :
    délai de retour du logo + modèles de transition début / fin de pause.
    Les coupures collées aux bords du fichier (marges) sont ignorées."""
    starts = [s for s, _ in ref if pre < s < total - post]
    ends = [e for _, e in ref if pre < e < total - post]
    prof = {}
    for kind, ts in (("start", starts), ("end", ends)):
        ps = [p for p in (diff_profile(d, fps, t) for t in ts)
              if p is not None]
        if len(ps) >= 2:
            m = np.median(np.array(ps), axis=0)
            m -= m.mean()
            prof["tpl_" + kind] = (m / np.linalg.norm(m)).tolist()
    vals = calibrate_delay(raw, ref, total)
    if vals:
        prof["logo_delay"] = float(np.median(vals))
    prof["n_start"], prof["n_end"] = len(starts), len(ends)
    return prof


def calibrate_delay(raw, ref, total):
    """Délai de retour du logo mesuré sur une révision (fins de pause)."""
    vals = []
    for _, re_ in ref:
        if re_ > total - 1.0:
            continue
        cand = [e - re_ for _, e in raw if -2.0 <= e - re_ <= 60.0]
        if cand:
            vals.append(min(cand))
    return vals


# -------------------------------------------- début / fin du programme
def program_bounds(d, cuts, fps, total, pre, post, tol=0.1):
    """Trouve où commence et finit le programme enregistré.

    Idée : la chaîne diffuse le même habillage (« ident ») avant chaque
    émission. Il apparaît donc au début de l'enregistrement (avant notre
    programme) et à la fin (avant le suivant), avec le même rythme de
    coupures noires. On cherche le décalage qui aligne le plus de coupures
    entre la tête et la queue du fichier.
      - début du programme = après la dernière coupure appariée en tête ;
      - fin du programme   = début de l'habillage en queue (on remonte tant
        que les images de la queue ressemblent à celles de la tête).
    Sans habillage trouvé : marges d'enregistrement Emby + coupure la plus
    proche.
    """
    head = [c for c in cuts if c[3] <= pre + 300]
    tail = [c for c in cuts if c[3] >= total - post - 600]
    offs = [(tc[3] - hc[3], hc, tc) for hc in head for tc in tail]
    best = []
    for o, _, _ in offs:
        grp = [x for x in offs if abs(x[0] - o) <= tol]
        if len(grp) > len(best):
            best = grp
    o = float(np.median([x[0] for x in best])) if best else 0.0
    # Un vrai habillage revient après une case horaire entière (multiple de
    # 30 min) ; sinon c'est un appariement fortuit.
    plausible = min(o % 1800, 1800 - o % 1800) <= 30
    if len(best) >= 3 and not plausible:
        print(_j("j.detect.appariement_rejete_decalage_pas", a=f"{o:.1f}"))
    if len(best) >= 3 and plausible:
        pairs = sorted((x[1][3], x[2][3]) for x in best)
        # Garder la plus longue série de coupures rapprochées (≤ 8 s) :
        # c'est l'habillage. Une coupure isolée qui s'aligne aussi (logo de
        # distributeur commun aux deux films, par ex.) est écartée.
        groups, cur = [], [pairs[0]]
        for p in pairs[1:]:
            if p[0] - cur[-1][0] <= 8.0:
                cur.append(p)
            else:
                groups.append(cur)
                cur = [p]
        groups.append(cur)
        g = max(groups, key=len)
        start = g[-1][0]           # après le dernier noir de l'habillage
        first_tail = g[0][1]
        # fin = dernière coupure noire juste avant l'habillage final
        # (= fin du générique de doublage, ajouté après le film)
        before = [c for c in cuts if first_tail - 15 <= c[3] < first_tail - 1]
        end = before[-1][3] if before else first_tail
        print(_j("j.detect.habillage_chaine_retrouve_coupures", a=len(g), b=f"{o:.2f}"))
        return start, end
    print(_j("j.detect.pas_habillage_commun_limites"))
    return None


# ------------------------------------------------- repli : noirs seulement
def detect_black(cuts, total, min_break):
    ts = [0.0] + [c[0] for c in cuts] + [total]
    segs = list(zip(ts[:-1], ts[1:]))
    adlike = [np.min(np.abs(AD_LENGTHS - (e - s))) < 1.5 for s, e in segs]
    out, cur = [], None
    for (s, e), ad in zip(segs, adlike):
        if ad:
            cur = (cur[0], e) if cur else (s, e)
        else:
            if cur and cur[1] - cur[0] >= min_break:
                out.append(cur)
            cur = None
    if cur and cur[1] - cur[0] >= min_break:
        out.append(cur)
    return out


# -------------------------------------------------------------- comparaison
def read_edl(path):
    if path.lower().endswith(".vprj"):
        return read_vprj(path)
    res = []
    for line in open(path, encoding="utf-8"):
        p = line.split()
        if len(p) >= 2:
            res.append((float(p[0]), float(p[1])))
    return res


def read_vprj(path):
    """Coupures d'un projet VideoReDo (temps en unités de 100 ns)."""
    import xml.etree.ElementTree as ET
    root = ET.parse(path).getroot()
    res = []
    for cut in root.iter():
        if cut.tag.lower() != "cut":
            continue
        s = cut.findtext("CutTimeStart")
        e = cut.findtext("CutTimeEnd")
        if s is not None and e is not None:
            res.append((int(s) / 1e7, int(e) / 1e7))
    return sorted(res)


def timecode(t, fps):
    """Format HH:MM:SS;FF comme dans les .VPrj écrits par Comskip."""
    t = max(t, 0)
    ff = int(round((t % 1) * fps))
    if ff >= 30:
        ff = 29
    s = int(t)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d};{ff:02d}"


def write_vprj(path, video, breaks, cuts, fps):
    from xml.sax.saxutils import escape
    lines = ["<?xml version='1.0' encoding='utf-8'?>",
             '<VideoReDoProject Version="3">',
             f"\t<Filename>{escape(reglages.vers_emby(video))}</Filename>",
             "\t<CutList>"]
    removed = 0.0
    for i, (s, e) in enumerate(breaks, 1):
        lines += [
            f'\t\t<cut Sequence="{i}" CutStart="{timecode(s, fps)}" '
            f'CutEnd="{timecode(e, fps)}" Elapsed="{timecode(removed, fps)}">',
            f"\t\t\t<CutTimeStart>{int(round(s * 1e7))}</CutTimeStart>",
            f"\t\t\t<CutTimeEnd>{int(round(e * 1e7))}</CutTimeEnd>",
            "\t\t</cut>"]
        removed += e - s
    lines += ["\t</CutList>", "\t<SceneList>"]
    # Les coupures noir/silence deviennent des marqueurs de scène :
    # pratique pour sauter d'une transition à l'autre pendant la révision.
    for i, (t, *_) in enumerate(cuts):
        tc = f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"
        lines.append(f'\t\t<SceneMarker Sequence="{i}" Timecode="{tc}">'
                     f"{int(round(t * 1e7))}</SceneMarker>")
    lines += ["\t</SceneList>", "</VideoReDoProject>", ""]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def compare(mine, ref, total):
    sec = np.arange(0, total, 0.1)

    def cover(iv):
        m = np.zeros(len(sec), bool)
        for s, e in iv:
            m[(sec >= s) & (sec < e)] = True
        return m

    a, b = cover(mine), cover(ref)
    tp = (a & b).sum()
    print("\n" + _jr("j.detect.comparaison_avec_reference_pauses", a=len(ref)))
    print("  " + _j("j.detect.rappel_pub_reference_retrouvee", a=f"{100 * tp / max(b.sum(), 1):.1f}"))
    print("  " + _j("j.detect.precision_pub_detectee_confirmee", a=f"{100 * tp / max(a.sum(), 1):.1f}"))
    print("  " + _j("j.detect.desaccord_au_total", a=f"{(a ^ b).sum() / 10:.0f}"))
    print("\n  " + _j("j.detect.ref_debutfin_moi_debutfin"))
    used = set()
    for rs, re_ in ref:
        best = None
        for j, (ms, me) in enumerate(mine):
            if min(re_, me) > max(rs, ms):
                best = j
                break
        if best is None:
            print("  " + _j("j.detect.manquee", a=fmt(rs), b=fmt(re_)))
        else:
            used.add(best)
            ms, me = mine[best]
            print(f"  {fmt(rs)}→{fmt(re_)}   {fmt(ms)}→{fmt(me)}   "
                  f"{ms - rs:+6.1f} {me - re_:+6.1f}")
    for j, (ms, me) in enumerate(mine):
        if j not in used:
            print("  " + _j("j.detect.trop", a=fmt(ms), b=fmt(me)))


def fmt(t):
    t = round(max(t, 0), 2)          # évite « 1:04:60.00 »
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def group_of(video):
    """Groupe de profil d'un enregistrement : « films » pour E:\\Films,
    sinon le nom de l'émission (dossier sous Series, sans l'année)."""
    import re
    v = (video or "").replace("/", "\\")
    films = "|".join(re.escape(x) for x in reglages.get("dossiers_films"))
    series = "|".join(re.escape(x) for x in reglages.get("dossiers_series"))
    if re.search(r"(?i)\\(" + films + r")\\", v):
        return "films"
    m = re.search(r"(?i)\\(?:" + series + r")\\([^\\]+)", v)
    name = m.group(1) if m else re.sub(r"(?i)\.ts$", "", v.split("\\")[-1])
    name = re.sub(r"[\._\s]+(19|20)\d\d[_\-\.][01]\d[_\-\.][0-3]\d.*$", "",
                  name)
    name = re.split(r"[\._\s]+[sS]\d{1,2}[eE]\d{1,2}", name)[0]
    return re.sub(r"\s*\(\d{4}\)", "", name).strip() or None


def profile_names(tag, video):
    """Profils à essayer, du plus précis au plus général."""
    g = group_of(video) if video else None
    return ([f"{tag} - {g}"] if g else []) + [tag]


def fps_of(d):
    """Cadence enregistrée par measure.py (29,97 par défaut : anciennes
    mesures). CBFT est en 720p à 59,94 images/s."""
    fps = float(d.get("fps", 30000 / 1001))
    # mesure faite sur la grille (émission à 24 images/s) : grille.py
    return grille.Cadence(fps) if "grille" in d and bool(d["grille"]) else fps


# Cadences de la télévision : cinéma, Europe (DVB), Amérique du Nord (ATSC).
CADENCES = (24000 / 1001, 25.0, 30000 / 1001, 50.0, 60000 / 1001)
CADENCE_TOL = 0.02


def cadence(fps):
    """Cadence standard la plus proche. Celle d'un clip court est approximative
    (60,28 pour 59,94) ; loin de toutes, la valeur elle-même, arrondie."""
    c = min(CADENCES, key=lambda x: abs(x - fps))
    return round(c if abs(c - fps) <= CADENCE_TOL * c else fps, 3)


def meme_cadence(rep, fps):
    """Un clip compte ses images : il ne vaut que pour une vidéo de sa cadence.
    Un gabarit de logo (sans cadence) vaut pour toutes."""
    return "fps" not in rep or cadence(float(rep["fps"])) == cadence(fps)


# ------------------------------------------------------------ repères
# Clips connus d'une chaîne (ex. CBFT : annonce « vidéodescription », 5 s,
# diffusée juste avant le programme), mesurés par measure.py et rangés dans
# reperes\<INDICATIF>-<nom>.npz. Reconnus par l'EMPREINTE AUDIO (l'image
# seule est trop banale), puis calés à l'image près par la luminance.
REPERES_DIR = reglages.donnees("reperes")
# Repères qui ont servi pendant la détection (trouvés et appliqués) : simple note,
# sans effet sur la détection ; main() en garde la date (reperes\utilisation.json),
# montrée dans l'écran Gestion pour juger si un repère sert encore.
REPERES_VUS = set()


def _vu(rep):
    if "auto" not in rep:                  # empreintes : péremption à part (empreintes.py)
        REPERES_VUS.add(str(rep.get("_nom", "")))


def noter_utilisation(tag, noms, dossier=None):
    """Date de dernière utilisation des repères `noms` (sans l'indicatif) de la chaîne."""
    import datetime
    import json
    if not tag or not noms:
        return
    p = _os.path.join(dossier or REPERES_DIR, "utilisation.json")
    try:
        with open(p, encoding="utf-8") as f:
            u = json.load(f)
    except (OSError, ValueError):
        u = {}
    jour = datetime.date.today().isoformat()
    u.setdefault("_debut", jour)
    for n in noms:
        u[f"{tag}-{n}"] = jour
    with reglages.ecriture(p, encoding="utf-8") as f:
        json.dump(u, f, ensure_ascii=False, indent=1, sort_keys=True)


REPERE_R = 0.9          # corrélation audio minimale
REP_IMG_FAIBLE = 0.9    # calage image à ±0,5 s jugé mauvais en dessous
REP_IMG_LOIN = 4.0      # s : on cherche alors l'image jusque-là
REP_IMG_SUR = 0.9       # ... et on ne la suit qu'au-dessus de cette corrélation,
REP_IMG_GAIN = 0.2      # ... nettement meilleure que celle trouvée à ±0,5 s,
REP_IMG_ECART = 10.0    # ... avec cet écart moyen de luminance au plus
                        # (Sorelle : r 0,92 à 0,99, écart 0,8 à 2,8)
_REP_CACHE = {}


def _norm_groupe(g):
    import re
    import unicodedata
    g = unicodedata.normalize("NFKD", str(g or "")).encode("ascii", "ignore")
    return re.sub(r"[^A-Z0-9]", "", g.decode().upper())


def load_reperes(tag, groupe=None):
    """Repères de la chaîne. Un repère qui porte `serie` (nom d'émission,
    comme group_of) ne sert qu'à cette émission : utile quand le clip est
    banal ailleurs (ex. fondu d'un bumper de série)."""
    if not tag:
        return []
    key = (tag, _norm_groupe(groupe))
    if key not in _REP_CACHE:
        import glob
        reps = []
        for p in sorted(glob.glob(_os.path.join(REPERES_DIR, tag + "-*.npz"))):
            r = dict(np.load(p))
            # `serie` : nom exact de l'émission ; `serie_debut` : début du nom
            # (ex. « Le téléjournal » pour toutes les éditions).
            if "serie" in r and _norm_groupe(r["serie"]) != key[1]:
                continue
            if "serie_debut" in r and not key[1].startswith(
                    _norm_groupe(r["serie_debut"])):
                continue
            if ("audio_fp" in r or str(r.get("mode", "")) == "image"
                    or str(r.get("type", "")) == "logo"):
                r["_nom"] = _os.path.splitext(_os.path.basename(p))[0][len(tag) + 1:]
                reps.append(r)
        _REP_CACHE[key] = reps
    return _REP_CACHE[key]


def _fpn(fp):
    f = fp.astype(np.float32)
    return f - f.mean(axis=1, keepdims=True)


def _find_image(d, fps, rep, t0, t1):
    """Repère en mode « image » (ex. CFTM : avertissement dont l'image est
    toujours la même mais la narration change selon le film) : luminance
    image par image, seuil propre au repère."""
    m = rep["mean"].astype(np.float32)
    n = len(m)
    m = (m - m.mean()) / (m.std() + 1e-6)
    j0 = max(int(t0 * fps), 0)
    j1 = min(int(t1 * fps), len(d["mean"]) - n)
    if j1 <= j0:
        return None
    w = np.lib.stride_tricks.sliding_window_view(
        d["mean"][j0:j1 + n].astype(np.float32), n)
    r = ((w @ m) / n) / (w.std(axis=1) + 1e-6)
    if "ecart_max" in rep:
        # même forme ET même niveau de luminance (un fondu banal a la même
        # forme mais pas les mêmes valeurs)
        mad = np.abs(w - rep["mean"].astype(np.float32)).mean(axis=1)
        r = np.where(mad <= float(rep["ecart_max"]), r, -1.0)
    k = int(np.argmax(r))
    if r[k] < float(rep.get("seuil_image", 0.98)):
        return None
    t = (j0 + k) / fps
    return t, t + n / fps, float(r[k])


def find_repere(d, fps, rep, t0, t1):
    """Meilleure occurrence du clip entre t0 et t1 (temps vidéo).
    Renvoie (début, fin, r) ou None."""
    if not meme_cadence(rep, fps):
        return None
    if str(rep.get("mode", "")) == "image":
        return _find_image(d, fps, rep, t0, t1)
    if "audio_fp" not in d:
        return None
    hop = float(d["audio_fp_hop_s"])
    aoff = float(d.get("audio_offset", 0.0))
    q = _fpn(rep["audio_fp"])
    L = len(q)
    q = q.ravel()
    q = (q - q.mean()) / (q.std() + 1e-6)
    i0 = max(int((t0 + aoff) / hop), 0)
    i1 = min(int((t1 + aoff) / hop), len(d["audio_fp"]) - L)
    if i1 <= i0:
        return None
    F = _fpn(d["audio_fp"][i0:i1 + L])
    W = np.lib.stride_tricks.sliding_window_view(F, (L, F.shape[1]))[:, 0]
    W = W.reshape(W.shape[0], -1)
    r = ((W @ q) / len(q) - W.mean(1) * q.mean()) / (W.std(1) + 1e-6)
    k = int(np.argmax(r))
    if r[k] < REPERE_R:
        return None
    t = (i0 + k) * hop - aoff + float(rep.get("audio_offset", 0.0))
    bt, best, ecart = cale_image(d, fps, rep, t)
    # Empreinte automatique (`image_min`) : le son ET l'image doivent
    # concorder, forme et niveau, sinon ce n'est pas elle.
    if "image_min" in rep and (
            best < float(rep["image_min"])
            or ecart > float(rep.get("ecart_max", REP_IMG_ECART))):
        return None
    return bt, bt + len(rep["mean"]) / fps, float(r[k])


def cale_image(d, fps, rep, t, journal=True):
    """Cale à l'image près un clip que le son situe vers t : luminance du
    clip, à ±0,5 s. Renvoie (début, corrélation de l'image, écart moyen de
    luminance)."""
    brut = rep["mean"].astype(np.float32)
    n = len(brut)
    m = (brut - brut.mean()) / (brut.std() + 1e-6)
    best, bt = -2.0, t
    for j in range(int((t - 0.5) * fps), int((t + 0.5) * fps) + 1):
        if j < 0 or j + n > len(d["mean"]):
            continue
        w = d["mean"][j:j + n].astype(np.float32)
        c = float(m @ ((w - w.mean()) / (w.std() + 1e-6))) / n
        if c > best:
            best, bt = c, j / fps
    # Image en désaccord avec le son (bumper d'une série : même bumper,
    # mais le son est reconnu 2,3 s après l'image) : on cherche l'image plus
    # loin, et on ne s'y fie que si elle concorde nettement.
    if best < REP_IMG_FAIBLE:
        b2, t2 = best, bt
        for j in range(int((t - REP_IMG_LOIN) * fps),
                       int((t + REP_IMG_LOIN) * fps) + 1):
            if j < 0 or j + n > len(d["mean"]):
                continue
            w = d["mean"][j:j + n].astype(np.float32)
            c = float(m @ ((w - w.mean()) / (w.std() + 1e-6))) / n
            # même forme ET même niveau : une image presque uniforme (noir,
            # fondu) a parfois la bonne forme par hasard (videodescription)
            if c > b2 and float(np.abs(w - brut).mean()) <= REP_IMG_ECART:
                b2, t2 = c, j / fps
        if b2 >= REP_IMG_SUR and b2 >= best + REP_IMG_GAIN:
            if journal:
                print(_jr("j.detect.repere_image_cale_sur", a=rep.get('_nom', '?'), b=f"{best:.2f}", c=fmt(bt), d=f"{b2:.2f}", e=fmt(t2)))
            bt, best = t2, b2
    j = int(round(bt * fps))
    w = d["mean"][j:j + n].astype(np.float32)
    ecart = float(np.abs(w - brut).mean()) if len(w) == n else 1e9
    return bt, best, ecart


def _fuse(breaks):
    out = []
    for s, e in sorted(breaks):
        if e - s < 0.05:
            continue
        if out and s <= out[-1][1] + 0.05:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


REP_SUITE_MIN = 1.0   # s : suite répétée après un clip de retour, pour la garder
RETOUR_LOIN = 120.0   # s : bumper de retour cherché après une fin détectée trop tôt
DEBUT_LOIN = 75.0     # s : bumper d'ouverture cherché avant un début détecté trop tard


def apply_reperes(breaks, d, fps, total, pre, post, reperes, surs=None,
                  vus=(), autos=None):
    """Clip au début : le programme commence à la fin du clip.
    Clip à la fin (émission suivante) : la pause finale commence AU PLUS
    TARD au début du clip (des promos peuvent le précéder).
    Clip à la fin d'une pause (retour au programme, ex. CFTM) : la pause
    se termine à la fin du clip."""
    for rep in reperes or []:
        if str(rep.get("type", "")) == "logo":
            continue
        # Retours de pause : on cherche le clip autour de chaque fin de pause
        # intérieure ; il doit toucher cette fin (à 15 s près).
        out, sans = [], []
        de_pause = str(rep.get("role", "")) == "pauses"
        # Empreinte automatique (empreintes.py) : `cote` dit si elle ouvre
        # la pause (« debut ») ou la referme (« fin ») ; elle ne sert qu'à
        # cette règle-là, et son absence ne fait jamais retirer une pause.
        cote = str(rep.get("cote", ""))
        auto = "auto" in rep
        n_surs = len(surs) if surs is not None else 0
        for i, (s, e) in enumerate(breaks):
            if s > 0.05 and e < total - 1.0:
                # Clip juste après le début de la pause (ex. CFTM-transition) :
                # la pause commence au début du clip.
                ouvert = False
                # bumper de série : début de pause cherché jusqu'à DEBUT_LOIN s
                # plus tôt (logo disparu en retard), sans remonter à la pause
                # précédente
                avant = 15.0
                if de_pause:
                    avant = DEBUT_LOIN
                    if i > 0:
                        avant = max(15.0, min(avant, s - breaks[i - 1][1] - 5.0))
                r = (find_repere(d, fps, rep, max(0.0, s - avant),
                                 min(e, s + 15.0 + 10.0))
                     if cote != "fin" else None)
                if r and -avant <= r[0] - s <= 15.0 and r[1] < e - 5.0:
                    print(_jr("j.detect.repere_debut_pause_r", a=rep['_nom'], b=fmt(r[0]), c=f"{r[2]:.2f}", d=fmt(s), e=fmt(r[0])))
                    _vu(rep)
                    s = r[0]
                    ouvert = True
                    if surs is not None:
                        surs.append(s)
                if cote == "debut":
                    out.append((s, e))
                    continue
                r = find_repere(d, fps, rep, max(s, e - 25.0), e + 25.0)
                if (not (r and r[0] > s and (abs(r[0] - e) <= 15.0 or abs(r[1] - e) <= 15.0))
                        and de_pause and ouvert):
                    # Pause ouverte par le bumper de série, fin détectée trop
                    # tôt (logo revenu avant la fin des pubs) : le bumper de
                    # retour est cherché jusqu'à RETOUR_LOIN s plus loin, sans
                    # atteindre la pause suivante.
                    lim = e + RETOUR_LOIN
                    if i + 1 < len(breaks):
                        lim = min(lim, breaks[i + 1][0] - 5.0)
                    r2 = find_repere(d, fps, rep, e, lim) if lim > e + 5.0 else None
                    if r2 and r2[0] > e:
                        print(_jr("j.detect.repere_au_retour_apres", a=rep['_nom'], b=fmt(r2[0]), c=f"{r2[2]:.2f}", d=fmt(e), e=fmt(r2[1])))
                        _vu(rep)
                        r, e = r2, r2[1]
                if r and r[0] > s and (abs(r[0] - e) <= 15.0
                                       or abs(r[1] - e) <= 15.0):
                    # (au moins REP_SUITE_MIN s de plus que le clip : un court
                    # noir après le clip se répète aussi, sans être un bumper)
                    if (r[1] + REP_SUITE_MIN <= e <= r[1] + REP_W
                            and any(abs(e - x) < 0.02 for x in vus)):
                        # La séquence répétée d'une pause à l'autre continue
                        # APRÈS le clip (un bumper suit l'avertissement ou le
                        # « prior ») : la pause finit à la fin de cette
                        # séquence, pas à la fin du clip (deux films :
                        # fins 3 à 4 s trop tôt sinon).
                        print(_jr("j.detect.repere_au_retour_pause", a=rep['_nom'], b=fmt(r[0]), c=f"{r[2]:.2f}", d=fmt(e)))
                        _vu(rep)
                    else:
                        print(_jr("j.detect.repere_au_retour_pause_2", a=rep['_nom'], b=fmt(r[0]), c=f"{r[2]:.2f}", d=fmt(e), e=fmt(r[1])))
                        _vu(rep)
                        e = r[1]
                    if surs is not None:
                        surs.append(e)
                else:
                    # Fin détectée loin du clip (logo revenu tard) : le clip
                    # peut être plus haut dans la pause. On l'y cherche, hors
                    # des 30 premières secondes (bumper d'ouverture), avant de
                    # conclure que ce n'est pas une pause.
                    r = (find_repere(d, fps, rep, s + 30.0, e + 25.0)
                         if e - s > 60.0 else None)
                    if r and r[0] > s + 30.0:
                        print(_jr("j.detect.repere_dans_pause_r", a=rep['_nom'], b=fmt(r[0]), c=f"{r[2]:.2f}", d=fmt(e), e=fmt(r[1])))
                        _vu(rep)
                        e = r[1]
                    elif ouvert:
                        # le bumper d'ouverture confirme déjà la pause
                        pass
                    elif s < max(pre, 1.0) + DEBUT_TARDIF:
                        # absence du début de l'enregistrement (avant le
                        # programme) : pas soumise à la règle « pause sans clip »
                        pass
                    elif not auto:
                        sans.append((s, e))
            elif (s > 0.05 and str(rep.get("role", "")) == "pauses"
                  and e - s > 30.0 and cote != "fin"):
                # Pause finale (jusqu'à la fin du fichier) : seule la règle
                # « début de pause » s'applique (bumper d'ouverture).
                r = find_repere(d, fps, rep, max(0.0, s - 15.0), s + 25.0)
                if r and abs(r[0] - s) <= 15.0:
                    print(_jr("j.detect.repere_debut_pause_finale", a=rep['_nom'], b=fmt(r[0]), c=f"{r[2]:.2f}", d=fmt(s), e=fmt(r[0])))
                    _vu(rep)
                    s = r[0]
                    if surs is not None:
                        surs.append(s)
            out.append((s, e))
        # Quand au moins 2 retours de pause sont annoncés par le clip, une
        # absence de logo intérieure qui ne finit pas par le clip n'est pas
        # une pause (scène sans logo).
        if len(out) - len(sans) >= 2 + sum(1 for s, e in out
                                           if s <= 0.05 or e >= total - 1.0):
            for s, e in sans:
                print(_jr("j.detect.repere_absent_fin_pas", a=rep['_nom'], b=fmt(s), c=fmt(e)))
            out = [b for b in out if b not in sans]
        breaks = _fuse(out)
        if auto and autos is not None and surs is not None:
            autos.extend(surs[n_surs:])
        # Repère « pauses » (bumper de série, transition) : il entoure les
        # pauses et ne marque jamais le début ni la fin du programme.
        if str(rep.get("role", "")) == "pauses":
            continue
        h = find_repere(d, fps, rep, 0.0, min(total, pre + 300.0))
        if h:
            ps = h[1]
            print(_jr("j.detect.repere_au_debut_r", a=rep['_nom'], b=fmt(h[0]), c=f"{h[2]:.2f}", d=fmt(ps)))
            _vu(rep)
            # Une absence de logo qui entoure le clip s'arrête au clip : ce
            # qui suit est le programme (générique d'ouverture sans logo).
            # Aucune pause ne commence dans les 30 s qui suivent le clip.
            breaks = [(s, e) for s, e in breaks if s >= ps + 30.0]
            breaks = _fuse([(0.0, ps)] + breaks)
        t = find_repere(d, fps, rep,
                        max(0.0, total - post - NEXT_SHOW - 300.0), total)
        # (un clip qui termine une pause annonce la reprise du programme,
        # pas l'émission suivante)
        # (la fin de pause peut dépasser la fin du clip de REP_W s au plus,
        # quand une séquence répétée le suit : voir « retour de pause »)
        if t and any(e - REP_W - 0.1 <= t[1] <= e + 0.1 and e < total - 1.0
                     for _, e in breaks):
            t = None
        if t and (not h or t[0] > h[1] + 60):
            pe = t[0]
            print(_jr("j.detect.repere_fin_r_hors", a=rep['_nom'], b=fmt(pe), c=f"{t[2]:.2f}", d=fmt(pe)))
            _vu(rep)
            breaks = [(s, min(e, pe)) for s, e in breaks if s < pe]
            breaks = [b for b in breaks if b[1] - b[0] >= 5.0 or b[0] < 0.05
                      or b[1] >= pe - 0.05]
            breaks = _fuse(breaks + [(pe, total)])
    return breaks


# ------------------------------------------------- grille publicitaire
# Les pubs sont vendues par tranches de 15 s : dans une pause, les frontières
# entre pubs (noirs, coupes) tombent à ±1 image sur une grille de 15 s qui part
# du début de la pause. Radio-Canada : la pause dure un multiple de 30 s
# (+0 à +1,7 s) et le programme reprend sur un noir. Utile quand le logo
# disparaît bien avant la pause (bulletin de nouvelles en direct).
GRI_CHAINES = tuple(reglages.get("grille_chaines"))   # chaînes où la règle est validée
GRI_TOL = 0.05       # écart toléré entre un événement et un point de grille
GRI_MOD = 30.0       # la durée de pause est un multiple de GRI_MOD ...
GRI_PLUS = (-0.06, 1.7)  # ... plus ce reliquat (s)
GRI_MIN = 4          # points de grille touchés au minimum
GRI_AVANT, GRI_APRES = 40.0, 90.0   # recherche du début autour du début détecté
GRI_FIN = (90.0, 30.0)              # recherche de la fin (avant, après)


def _grille_events(d, fps, cuts, t0, t1):
    J = [t for t, _ in jumps(d, fps, t0, t1, k=2000, min_score=8)]
    bl = [(c[3], c[4]) for c in cuts if t0 <= c[0] <= t1]
    return np.array(sorted(J + [x for b in bl for x in b])), bl


def _grille_hits(ev, t, te):
    g = t + 15.0 * np.arange(1, int((te - t) / 15.0) + 1)
    g = g[g < te - 1.0]
    if not g.size or not ev.size:
        return 0
    return int((np.min(np.abs(ev[None, :] - g[:, None]), axis=1)
                <= GRI_TOL).sum())


GRI_LOGO = 0.25      # début avancé refusé si le logo y reste présent :
GRI_LOGO_MIN = 2.0   # présence moyenne > niveau de la pause + GRI_LOGO,
                     # sur un recul d'au moins GRI_LOGO_MIN s


def apply_grille(breaks, d, fps, total, cuts, surs=(), pres=None):
    out = []
    st = int(d["logo_step"]) if pres is not None else 1

    def pm(a, b):
        i, j = int(a * fps / st), int(b * fps / st)
        return float(np.mean(pres[i:j])) if j > i else 0.0

    for s, e in breaks:
        sur = any(abs(x - y) < 0.05 for x in (s, e) for y in surs)
        if sur or not (s > 1.0 and e < total - 1.0):
            out.append((s, e))
            continue
        ev, bl = _grille_events(d, fps, cuts, s - GRI_AVANT - 5,
                                e + GRI_FIN[1] + 5)
        S = [t for t in ev if s - GRI_AVANT <= t <= s + GRI_APRES]
        # Le vrai début compte lui-même comme un point de la grille d'un
        # début 30 s plus tôt : sans ce filtre, la grille avance la pause
        # dans le programme (bulletin de nouvelles : 3 pauses à −30 s).
        if pres is not None and e - s > 60.0:
            niv = pm(s + 20.0, e - 20.0) + GRI_LOGO
            S = [t for t in S if t > s - GRI_LOGO_MIN or pm(t, s) <= niv]
        E = sorted({x for b in bl for x in b
                    if e - GRI_FIN[0] <= x <= e + GRI_FIN[1]})
        best = None
        for t in S:
            for te in E:
                D = te - t
                if D < 60.0:
                    continue
                r = D - GRI_MOD * round(D / GRI_MOD)
                if not (GRI_PLUS[0] <= r <= GRI_PLUS[1]):
                    continue
                key = (_grille_hits(ev, t, te), t, -abs(r))
                if best is None or key > best[0]:
                    best = (key, t, te)
        if best is None or best[0][0] < GRI_MIN:
            out.append((s, e))
            continue
        # Garde-fou : des limites détectées qui suivent déjà la grille
        # presque aussi bien sont gardées (pauses de durée libre, bumpers).
        cur = _grille_hits(ev, s, e)
        if cur >= best[0][0] - 1:
            out.append((s, e))
            continue
        print(_jr("j.detect.grille_pub_points_avant", a=best[0][0], b=cur, c=fmt(s), d=fmt(e), e=fmt(best[1]), f=fmt(best[2])))
        out.append((best[1], best[2]))
    return _fuse(out)


# ------------------------------------------------- séquences répétées
# Dans un même enregistrement, les pauses s'ouvrent souvent sur la même
# séquence (TVA : commanditaire du film) et se referment sur la même
# séquence (avertissement, transition, bumper de retour Noovo). On cherche,
# entre limites de même type, la plus longue suite d'images identiques ;
# son début (ouverture) ou sa fin (fermeture) est la limite, à l'image près.
REP_W = 8.0          # demi-fenêtre autour de chaque limite détectée (s)
REP_MIN = 2.0        # durée minimale de la suite identique (s)
REP_TOL = 3.0        # écart de luminance toléré par image
REP_STD = 4.0        # la suite ne doit pas être plate (noir, image fixe)


def _longest_common(a, b):
    """Plus longue suite d'images identiques (à REP_TOL près) entre a et b,
    avec n'importe quel décalage. Renvoie (longueur, fin_a, fin_b), fins
    exclues."""
    D = np.abs(a[:, None] - b[None, :]) <= REP_TOL
    run = np.zeros(len(b), np.int32)
    best = (0, 0, 0)
    for t in range(len(a)):
        nr = np.zeros(len(b), np.int32)
        nr[1:] = run[:-1] + 1
        nr[0] = 1
        nr *= D[t]
        run = nr
        k = int(np.argmax(nr))
        if nr[k] > best[0]:
            best = (int(nr[k]), t + 1, k + 1)
    return best


def apply_repeats(breaks, d, fps, total, vus=None):
    """`vus` reçoit les limites posées OU confirmées (à une demi-image près)
    par une séquence répétée, pour la confiance."""
    m = d["mean"].astype(np.float32)
    wf, nmin = int(REP_W * fps), int(REP_MIN * fps)
    inner = [i for i, (s, e) in enumerate(breaks)
             if s > 0.05 and e < total - 1.0]
    if len(inner) < 2:
        return breaks
    new = [list(b) for b in breaks]
    for kind, col in (("ouverture", 0), ("fermeture", 1)):
        pts = [int(round(breaks[i][col] * fps)) for i in inner]
        segs = [(max(p - wf, 0), m[max(p - wf, 0):p + wf]) for p in pts]
        cand = {i: [] for i in range(len(pts))}
        for i in range(len(pts)):
            for j in range(i + 1, len(pts)):
                (oa, a), (ob, b) = segs[i], segs[j]
                ln, ea, eb = _longest_common(a, b)
                if ln < nmin:
                    continue
                sa = ea - ln
                if a[sa:ea].std() < REP_STD:
                    continue
                if kind == "ouverture":
                    # la suite doit commencer DANS la fenêtre (divergence
                    # visible avant elle : le programme diffère)
                    if sa == 0 or eb - ln == 0:
                        continue
                    cand[i].append((oa + sa) / fps)
                    cand[j].append((ob + eb - ln) / fps)
                else:
                    if ea >= len(a) or eb >= len(b):
                        continue
                    cand[i].append((oa + ea) / fps)
                    cand[j].append((ob + eb) / fps)
        for i, cs in cand.items():
            if not cs:
                continue
            # accord entre partenaires : valeur la plus soutenue (±2 images)
            sup = [sum(abs(c - x) <= 2.0 / fps for x in cs) for c in cs]
            c = cs[int(np.argmax(sup))]
            # Au moins 2 partenaires d'accord : avec une seule paire, une
            # fin de segment propre à l'émission (gardée dans le programme)
            # suivie de la même pub donne une fausse limite (cas d'un magazine).
            if max(sup) < 2:
                continue
            b = new[inner[i]]
            if abs(c - b[col]) < 0.5 / fps:
                if vus is not None:
                    vus.append(b[col])       # limite confirmée telle quelle
                continue
            if abs(c - b[col]) > REP_W:
                continue
            if vus is not None:
                vus.append(c)
            print(_jr("j.detect.sequence_repetee_debut" if col == 0 else "j.detect.sequence_repetee_fin",
                      a=_j("j.detect.sequence_" + kind), b=max(sup), c=fmt(b[col]), d=fmt(c)))
            b[col] = c
    return _fuse([tuple(b) for b in new if b[1] - b[0] > 1.0])


# ------------------------------------------------------------------ XDS
# Noms des éléments diffusés (TVA), mesurés par measure.py / xds.py. Un
# nouveau nom apparaît de -1 à +5,5 s après le vrai changement d'image :
# la limite réelle est dans [nom - XDS_AVANT, nom + XDS_APRES].
XDS_AVANT, XDS_APRES = 6.0, 1.5
XDS_PROG_MIN = 120.0     # un segment du programme dure au moins 2 min
XDS_LAG = 2.5            # retard typique du nom


def xds_pauses(d, total):
    """Pauses selon le XDS : liste de (A, B), A = 1er nom hors programme
    (None : début du fichier), B = 1er nom du programme qui suit (None :
    fin du fichier). None si le XDS est absent ou ne nomme pas l'émission."""
    if "xds_t" not in d or not len(d["xds_t"]):
        return None
    try:
        import xds as _xds
    except Exception:
        return None
    key = _xds.norm(str(d.get("xds_titre", "")))[:12]
    if len(key) < 3:
        return None
    t = [float(x) for x in d["xds_t"]]
    noms = [str(n) for n in d["xds_nom"]]
    prog = [_xds.norm(n).startswith(key) for n in noms]
    # Chaîne qui diffuse le titre exact, sans numéro de segment : un nom plus
    # long est celui d'une AUTRE émission (« Titre » et « Titre : la suite »,
    # diffusées l'une après l'autre), pas un segment. Seulement si le titre
    # exact occupe la plus grande partie de l'enregistrement : les segments
    # « TITRE P1 », « TITRE P2 » restent des noms du programme.
    titre = _xds.norm(str(d.get("xds_titre", "")))
    fins = t[1:] + [total]
    if sum(b - a for a, b, n in zip(t, fins, noms)
           if _xds.norm(n) == titre) > total / 2:
        prog = [_xds.norm(n) == titre for n in noms]
    # Mauvaise réception : le nom du segment arrive corrompu (« DU »,
    # « P1-2026 », « TRxB »…) puis revient intact. L'automate ne rejoue
    # jamais le MÊME segment après une vraie pause (P1, puis P2…) : des noms
    # étrangers coincés moins de XDS_BRUIT s entre deux envois du même nom
    # de segment sont du bruit, pas une pause (film : fausse pause 938-1148 s).
    vu, bruit = {}, 0
    for j, n in enumerate(noms):
        if not prog[j]:
            continue
        i = vu.get(n)
        if i is not None and j > i + 1 and t[j] - t[i + 1] < XDS_BRUIT:
            for k in range(i + 1, j):
                bruit += not prog[k]
                prog[k] = True
        vu[n] = j
    if bruit:
        print(_jr("j.detect.xds_nom_corrompu_ignore", a=bruit))
    # suites d'éléments de même nature
    runs = []
    for i, (a, p) in enumerate(zip(t, prog)):
        if runs and runs[-1][0] == p:
            continue
        runs.append([p, a])
    for k, r in enumerate(runs):
        r.append(runs[k + 1][1] if k + 1 < len(runs) else total)
    # un « segment » nommé comme l'émission mais court = promo
    for r in runs:
        if r[0] and r[2] - r[1] < XDS_PROG_MIN:
            r[0] = False
    prs = [r for r in runs if r[0]]
    if not prs:
        print(_jr("j.detect.xds_noms_aucun_segment", a=len(t), b=d.get('xds_titre')))
        return None
    out = []
    if runs[0][0] is False or prs[0][1] > t[0] + 1:
        out.append((None, prs[0][1]))
    for r0, r1 in zip(prs, prs[1:]):
        out.append((r0[2], r1[1]))
    if prs[-1][2] < total - 1:
        out.append((prs[-1][2], None))
    return out


XDS_SUR = 15.0       # écart nom/limite toléré pour une limite posée par un repère
XDS_BRUIT = 45.0     # s : noms étrangers plus brefs entre deux envois du même segment = bruit
XDS_DERIVE_MIN = 4.0  # s : retard supplémentaire à partir duquel on recale les noms


XDS_ANCRES = ("repère", "empreinte", "répétition", "noir")   # origines précises (voir CONFIANCE)


def _xds_derive(xp, breaks, src=None):
    """Retard supplémentaire des noms XDS, pause par pause.

    Les noms sont datés par l'horloge du flux, les images par leur rang. Quand
    la réception perd des images, les noms arrivent « en retard » de la durée
    perdue, et ce retard grandit au fil du fichier (deux films : +35 à +72 s,
    +10 à +13 s). On l'estime par l'écart entre chaque nom et
    la limite détectée de la même pause (médiane sur les limites voisines,
    donc insensible à quelques limites mal placées), moins le retard normal.
    Seules les limites d'origine précise (XDS_ANCRES) servent d'ancres quand
    il y en a au moins 3 : une limite posée par le logo peut être fausse de
    plusieurs dizaines de secondes sans que le XDS soit en cause.
    Renvoie (pauses XDS aux noms recalés, {(n° de pause, 0 début | 1 fin)}
    des noms recalés) ; inchangées si le retard supplémentaire reste sous
    XDS_DERIVE_MIN s."""
    pts = []
    for k, (A, B) in enumerate(xp):
        lo = 0.0 if A is None else A - XDS_AVANT
        hi = float("inf") if B is None else B + XDS_APRES
        m = [(s, e) for s, e in breaks if s < hi and e > lo]
        if not m:
            continue
        if A is not None and m[0][0] > 0.05:
            pts.append((k, 0, A - m[0][0], m[0][0]))
        if B is not None:
            pts.append((k, 1, B - m[-1][1], m[-1][1]))
    anc = [p for p in pts if src and src.get(_cle(p[3])) in XDS_ANCRES]
    if len(anc) >= 3:
        ref = anc
    else:
        ref = pts
    if len(ref) < 3:
        return xp, set()
    out = [list(p) for p in xp]
    corr, vals = set(), []
    for k, c, _, _ in pts:
        x = xp[k][c]
        # médiane des écarts des 5 ancres les plus proches dans le temps
        prox = sorted(ref, key=lambda p: abs(xp[p[0]][p[1]] - x))[:5]
        o = float(np.median([p[2] for p in prox])) - XDS_LAG
        if o >= XDS_DERIVE_MIN:
            out[k][c] -= o
            corr.add((k, c))
            vals.append(o)
    if corr:
        print(_jr("j.detect.xds_noms_retard_images", a=f"{min(vals):.0f}", b=f"{max(vals):.0f}", c=len(corr)))
    return [tuple(p) for p in out], corr


def apply_xds(breaks, d, fps, total, cuts, surs=(), src=None):
    """Contrôle des pauses par le XDS : une pause XDS sans pause détectée est
    ajoutée ; une pause détectée hors de toute pause XDS est retirée ; une
    limite hors de sa fenêtre XDS est recalée sur un noir de la fenêtre.
    Une limite posée par un repère (`surs`) n'est pas recalée si le nom est
    à XDS_SUR s près (ex. bumper de série : nom 6,7 s après son début)."""

    def sure(x, A):
        return (any(abs(x - y) < 0.05 for y in surs)
                and abs(x - A) <= XDS_SUR)
    xp = xds_pauses(d, total)
    if xp is None:
        return breaks
    t_first = float(d["xds_t"][0])
    print(_jr("j.detect.xds_pauses_selon_noms", a=len(xp)))
    # Noms en retard (images perdues) : leur heure est alors reconstruite à
    # partir des limites détectées. Ils gardent leur rôle de carte (pauses
    # ajoutées, retirées, réunies) mais ne déplacent plus ces limites.
    xp, recales = _xds_derive(xp, breaks, src)

    def place(x, edge):
        """Limite dans la fenêtre du nom x : noir le plus proche du retard
        typique, sinon le retard typique."""
        c = snap(x - XDS_LAG, cuts, edge, win=XDS_AVANT - XDS_LAG)
        if not (x - XDS_AVANT <= c <= x + XDS_APRES):
            c = x - XDS_LAG
        return max(0.0, min(total, c))

    # Un XDS qui nomme chaque élément diffusé (TVA) a des pauses intérieures.
    # Sans aucune, il ne donne que le nom de l'émission, pubs comprises
    # (cas d'une chaîne américaine : le titre d'un bout à l'autre) : il ne prouve alors
    # pas qu'une absence intérieure n'est pas une pause, et le nom ne change
    # qu'après les pubs de la fin : il ne retarde pas le début de la dernière pause.
    elements = any(A is not None and B is not None for A, B in xp)
    used, out = set(), []
    for k, (A, B) in enumerate(xp):
        lo = 0.0 if A is None else A - XDS_AVANT
        hi = total if B is None else B + XDS_APRES
        m = [i for i, (s, e) in enumerate(breaks) if s < hi and e > lo]
        used.update(m)
        if m:
            s = min(breaks[i][0] for i in m)
            e = max(breaks[i][1] for i in m)
            if (k, 0) in recales:
                A = None if s <= 0.05 else s      # limite détectée gardée
            if (k, 1) in recales:
                B = None if e >= total - 1.0 else e
            if not elements and A is not None and s < A - XDS_AVANT:
                A = s                             # pubs avant le changement de nom
            if A is not None and sure(s, A) and not (
                    A - XDS_AVANT <= s <= A + XDS_APRES):
                print(_jr("j.detect.xds_debut_pause_garde", a=fmt(s), b=fmt(A)))
            elif A is not None and not (A - XDS_AVANT <= s <= A + XDS_APRES):
                s2 = place(A, "start")
                print(_jr("j.detect.xds_debut_pause_hors", a=fmt(s), b=fmt(A), c=fmt(s2)))
                s = s2
            if B is not None and sure(e, B) and not (
                    B - XDS_AVANT <= e <= B + XDS_APRES):
                print(_jr("j.detect.xds_fin_pause_gardee", a=fmt(e), b=fmt(B)))
            elif B is not None and not (B - XDS_AVANT <= e <= B + XDS_APRES):
                e2 = place(B, "end")
                print(_jr("j.detect.xds_fin_pause_hors", a=fmt(e), b=fmt(B), c=fmt(e2)))
                e = e2
            if len(m) > 1:
                print(_jr("j.detect.xds_pauses_reunies", a=len(m), b=fmt(s), c=fmt(e)))
        else:
            s = 0.0 if A is None else place(A, "start")
            e = total if B is None else place(B, "end")
            print(_jr("j.detect.xds_pause_ajoutee", a=fmt(s), b=fmt(e)))
        out.append((s, e))
    if not elements and len(used) < len(breaks):
        print(_jr("j.detect.xds_aucune_pause_interieure"))
    for i, (s, e) in enumerate(breaks):
        if i not in used:
            if s >= t_first - 1 and elements:
                print(_jr("j.detect.xds_n_est_pas", a=fmt(s), b=fmt(e)))
            else:
                out.append((s, e))     # avant le début du XDS : on garde
    return _fuse(out)


PROGRAMME_MIN = 60.0   # s : en dessous, le programme trouvé par l'habillage est ignoré


def _sans_chevauchement(breaks):
    """Dernier garde-fou : deux pauses qui se chevauchent n'en font qu'une.
    Des pauses qui se touchent restent séparées (comme avant)."""
    out = []
    for s, e in sorted(breaks):
        if out and s < out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


# Bumper de durée fixe propre à une émission :
# certaines émissions encadrent chaque pause d'un bumper de durée
# constante dont l'IMAGE change à chaque pause (aucun repère ne le
# reconnaît d'avance). Son bord côté émission est un changement d'image
# franc ; son bord côté pub, souvent faible (bumper et pub sombres). Le
# détecteur s'arrêtait alors au bord côté pub : limites à 4,2 s à
# l'intérieur de la pause. La durée est apprise sur les épisodes validés
# (matin.calibrate -> gabarit de l'émission, clé « bumper ») ; la règle
# recule chaque limite intérieure de cette durée, si un saut franc s'y trouve.
BUMPER_MIN, BUMPER_MAX = 1.0, 10.0   # durées de bumper envisagées (s)
BUMPER_TOL = 0.12                     # écart toléré entre épisodes (s)
BUMPER_JEU = 2                        # images de jeu autour de la durée apprise
BUMPER_FRANC = 2.5                    # saut ≥ 2,5 × la médiane des sauts à ±1 s
BUMPER_GAIN_MIN = 2                   # limites gagnées au moins, sur les épisodes validés
BUMPER_GARDES = ("repère", "empreinte", "répétition")   # limites jamais déplacées


def bord_bumper(d, fps, t, duree, sens):
    """Bord extérieur d'un bumper de `duree` s posé contre la limite t
    (sens -1 : avant t, début de pause ; +1 : après t, fin de pause).
    Rend le temps du saut d'image franc à `duree` s (± BUMPER_JEU images),
    s'il est le plus fort à ±1 s ; sinon None."""
    df = np.asarray(d["diff"], dtype=float)
    k0, w = int(round((t + sens * duree) * fps)), int(round(fps))
    if k0 - w < 1 or k0 + w >= len(df):
        return None
    zone = df[k0 - w:k0 + w + 1]
    k = k0 - BUMPER_JEU + int(np.argmax(df[k0 - BUMPER_JEU:k0 + BUMPER_JEU + 1]))
    if df[k] < zone.max() or df[k] < BUMPER_FRANC * max(float(np.median(zone)), 1e-6):
        return None
    return k / fps


def apply_bumper(breaks, d, fps, total, bumper, src=None, bavard=True):
    """Recule les limites des pauses intérieures jusqu'au bord extérieur du
    bumper de l'émission ({"debut": s, "fin": s}, l'un ou l'autre absent).
    Une limite posée par un repère, une empreinte ou une séquence répétée
    n'est pas touchée."""
    if not bumper:
        return breaks
    src = src if src is not None else {}
    out, bouge = [], []
    for s, e in breaks:
        if s > 1.0 and e < total - 1.0:
            for cote, sens in (("debut", -1), ("fin", +1)):
                L = bumper.get(cote)
                t = s if cote == "debut" else e
                if not L or src.get(_cle(t)) in BUMPER_GARDES:
                    continue
                x = bord_bumper(d, fps, t, float(L), sens)
                if x is None:
                    continue
                src[_cle(x)] = "bumper"
                bouge.append(f"{'début' if cote == 'debut' else 'fin'} {fmt(t)} -> {fmt(x)}")
                if cote == "debut":
                    s = x
                else:
                    e = x
        out.append((s, e))
    if bavard and bouge:
        print(_j("j.detect.bumper_emission", a=bumper, b=', '.join(bouge)))
    return out


def bumper_apprendre(cas):
    """Durée du bumper d'une émission, apprise sur ses épisodes validés.
    `cas` : [{"br": pauses détectées SANS la règle, "src": origines
    ({_cle(t): origine}), "ref": pauses validées, "d", "fps", "total",
    "cuts"} ; ou "f" (révision de matin.py) à la place de "d"]. Rend {"debut": s, "fin": s} (côté absent : pas de bumper
    fixe de ce côté), ou None.
    Une durée n'est retenue que si le détecteur se trompe de cette même
    durée (vers l'intérieur de la pause) sur au moins 2 limites validées,
    puis si la règle, rejouée sur les épisodes, gagne au moins
    BUMPER_GAIN_MIN limites exactes sans en perdre une seule dans aucun
    épisode."""
    ecarts = {"debut": [], "fin": []}
    for c in cas:
        for vs, ve in c["ref"]:
            if vs <= 1.0 or ve >= c["total"] - 1.0 or not c["br"]:
                continue
            ds, de = max(c["br"], key=lambda b: min(b[1], ve) - max(b[0], vs))
            if min(de, ve) <= max(ds, vs):
                continue
            ecarts["debut"].append(ds - vs)
            ecarts["fin"].append(ve - de)
    bumper = {}
    for cote, v in ecarts.items():
        v = np.array([x for x in v if BUMPER_MIN <= x <= BUMPER_MAX])
        if len(v) < 2:
            continue
        L = float(np.median(v))
        proches = v[np.abs(v - L) <= BUMPER_TOL]
        if len(proches) >= 2 and len(proches) * 2 >= len(v):
            bumper[cote] = round(float(np.median(proches)), 3)
    if not bumper:
        return None
    gain = 0
    for c in cas:
        avant = score(c["br"], c["ref"], c["total"], cuts=c["cuts"], fps=c["fps"])["exactes"]
        d = c["d"] if "d" in c else c["f"]["d"]      # révision de matin.py : mesures à la demande
        nb = apply_bumper(c["br"], d, c["fps"], c["total"], bumper, dict(c["src"]), bavard=False)
        apres = score(nb, c["ref"], c["total"], cuts=c["cuts"], fps=c["fps"])["exactes"]
        if apres < avant:
            return None
        gain += apres - avant
    return bumper if gain >= BUMPER_GAIN_MIN else None


def run_detection(d, fps=None, profile=None, audio_offset=None,
                  logo_delay=None, pre=180.0, post=120.0, mode="logo",
                  min_break=45.0, merge_gap=15.0, no_bounds=False,
                  reperes=None, grille=False, infos=None, bumper=None):
    """Détection complète sur des mesures chargées.
    Renvoie (pauses, intervalles bruts sans logo, coupures noires, durée).
    `infos` (dict) reçoit "limites" : pour chaque pause, l'origine et le
    niveau de confiance de son début et de sa fin (voir CONFIANCE).
    `bumper` : durée du bumper de l'émission ({"debut", "fin"} en s, voir
    apply_bumper), apprise sur ses épisodes validés ; None : pas de règle."""
    src = {}

    def marque(label):
        """Toute limite encore sans origine vient de l'étape qui s'achève."""
        for b in breaks:
            for t in b:
                src.setdefault(_cle(t), label)
    if fps is None:
        fps = fps_of(d)
    if audio_offset is None:
        audio_offset = float(d.get("audio_offset", 0.0))
    total = len(d["mean"]) / fps
    # Modèles de transition appris à une autre cadence (même chaîne reçue
    # en 29,97 et en 59,94 i/s, par exemple par un tuner qui réencode) :
    # leur longueur ne correspond pas, ils sont ignorés (noirs et coupes).
    n_tpl = 2 * int(TPL_HALF * fps) + 1
    if profile and any(profile.get("tpl_" + k) and len(profile["tpl_" + k]) != n_tpl
                       for k in ("start", "end")):
        profile = {k: v for k, v in profile.items()
                   if not k.startswith("tpl_")}
        print(_jr("j.detect.modeles_autre_cadence", a=f"{fps:.3f}"))
    # Même raison pour les repères : seuls ceux de cette cadence servent.
    n_rep = len(reperes or [])
    reperes = [r for r in reperes or [] if meme_cadence(r, fps)]
    if len(reperes) < n_rep:
        print(_jr("j.detect.reperes_autre_cadence", a=n_rep - len(reperes),
                  b=f"{cadence(fps):.2f}"))
    cuts = find_cuts(d, fps, audio_offset)
    delay = logo_delay if logo_delay is not None else \
        (profile or {}).get("logo_delay", 0.0)

    breaks, raw = None, []
    logo = next((r for r in reperes or []
                 if str(r.get("type", "")) == "logo"), None)
    if mode == "logo":
        breaks = detect_logo(d, fps, cuts, min_break, merge_gap, delay,
                             audio_offset, raw, profile, pre, post,
                             logo=logo, src=src)
        if breaks is not None:
            marque("logo")
    if breaks is None:
        breaks = detect_black(cuts, total, min_break)
        marque("noirs-seuls")

    bounds = None if no_bounds else program_bounds(
        d, cuts, fps, total, pre, post)
    if bounds and bounds[1] - bounds[0] < PROGRAMME_MIN:
        # Programme incohérent (fin avant le début, ex. extrait de quelques
        # minutes) : les pauses ajoutées autour se chevaucheraient.
        print(_jr("j.detect.programme_incoherent_ignore", a=fmt(bounds[0]), b=fmt(bounds[1])))
        bounds = None
    if bounds:
        ps, pe = bounds
        print(_jr("j.detect.programme", a=fmt(ps), b=fmt(pe)))
        breaks = [(max(s, ps), min(e, pe)) for s, e in breaks
                  if e > ps and s < pe]
        breaks = [b for b in breaks if b[1] - b[0] >= 5.0]
        breaks = [(0.0, ps)] + breaks + [(pe, total)]
        marque("habillage")
    # Séquences répétées d'abord : les repères connus ont le dernier mot.
    vus = []
    breaks = apply_repeats(breaks, d, fps, total, vus)
    for t in vus:
        src[_cle(t)] = "répétition"
    surs = []
    if reperes:
        autos = []
        breaks = apply_reperes(breaks, d, fps, total, pre, post, reperes,
                               surs, vus, autos)
        for t in surs:
            src[_cle(t)] = "repère"
        for t in autos:
            src[_cle(t)] = "empreinte"
        marque("repère")
    if grille:
        breaks = apply_grille(breaks, d, fps, total, cuts, surs,
                              logo_presence(d, logo) if mode == "logo"
                              else None)
        marque("grille")
    breaks = apply_xds(breaks, d, fps, total, cuts, surs, src)
    marque("xds")
    if bumper:
        breaks = apply_bumper(breaks, d, fps, total, bumper, src)
    if infos is not None:
        infos["src"] = dict(src)
    breaks = _sans_chevauchement(breaks)
    if infos is not None:
        def une(t):
            o = ("bord" if t <= 0.05 or t >= total - 1.0
                 else src.get(_cle(t), "logo"))
            return {"origine": o, "niveau": CONFIANCE.get(o, "douteuse")}
        infos["limites"] = [[une(s), une(e)] for s, e in breaks]
    return breaks, raw, cuts, total


def same_black(t1, t2, cuts, fps, max_len=2.0):
    """Vrai si t1 et t2 sont deux bords (ou l'intérieur) d'un même court
    noir : une coupure avant ou après ce noir se vaut à l'écran."""
    tol = 1.5 / fps
    for _, ln, _, _, be in cuts:
        if ln > max_len:
            continue
        a = be - ln
        if a - tol <= t1 <= be + tol and a - tol <= t2 <= be + tol:
            return True
    return False


def score(mine, ref, total, exact=0.1, cuts=None, fps=30000 / 1001):
    """Note chiffrée d'une détection contre une référence.

    Limites de pause : écart de chaque début/fin de la référence avec la
    limite détectée correspondante (pause qui chevauche). Les limites collées
    aux bords du fichier (0 / fin) ne comptent pas. Avec `cuts`, une limite
    placée de l'autre côté d'un même court noir (≤ 2 s) compte comme
    exacte (choix validé : les deux côtés se valent)."""
    sec = np.arange(0, total, 0.1)

    def cover(iv):
        m = np.zeros(len(sec), bool)
        for s, e in iv:
            m[(sec >= s) & (sec < e)] = True
        return m

    a, b = cover(mine), cover(ref)
    tp = (a & b).sum()
    errs, ok, missed = [], [], 0
    for rs, re_ in ref:
        hit = [(ms, me) for ms, me in mine if min(re_, me) > max(rs, ms)]
        if not hit:
            missed += 1
            continue
        ms, me = hit[0][0], hit[-1][1]
        for r, m in ((rs, ms), (re_, me)):
            if 1.0 < r < total - 1.0:
                errs.append(m - r)
                ok.append(abs(m - r) <= exact or
                          (cuts is not None and same_black(r, m, cuts, fps)))
    extra = sum(1 for ms, me in mine
                if not any(min(re_, me) > max(rs, ms) for rs, re_ in ref))
    errs = np.abs(np.array(errs)) if errs else np.zeros(0)
    return {
        "rappel": 100.0 * tp / max(b.sum(), 1),
        "precision": 100.0 * tp / max(a.sum(), 1),
        "limites": int(len(errs)),
        "exactes": int(sum(ok)),
        "a_1s": int((errs <= 1.0).sum()),
        "ecart_median": float(np.median(errs)) if len(errs) else 0.0,
        "ecart_max": float(errs.max()) if len(errs) else 0.0,
        "manquees": missed,
        "en_trop": extra,
    }


# ------------------------------------------------------ pauses suspectes
# Le .edl sert au visionnement dans Emby AVANT la validation : une fausse
# pause y fait sauter du programme. Il ne reçoit donc que les pauses sûres ;
# le .VPrj et le .pauses.json gardent toutes les pauses détectées, pour la
# validation. Une pause intérieure est « suspecte » quand :
#   (A) elle est plus courte que la plus courte pause validée de la chaîne,
#    ou (B) elle est plus près d'une autre pause que le plus court segment
#           de programme validé de la chaîne,
#   ET (C) rien n'y a déjà été entendu comme pub (ephemeres.py).
# Mesuré le 2026-12-07 sur les révisions : les 7 pauses en trop désignées,
# 2 vraies pauses sur 225 à tort. Les bornes viennent de profils\bornes.json
# (matin.bornes_chaine). Sans bornes ou sans bibliothèque de pubs assez
# fournie, aucune pause n'est suspecte.
SUS_DUREE = 0.9        # A : durée < SUS_DUREE × plus courte pause validée
SUS_ESPACE = 0.8       # B : espace < SUS_ESPACE × plus court segment validé
SUS_PUB = 1.0          # C : moins de SUS_PUB s déjà entendues comme pub
SUS_BIBLIO_MIN = 5     # C ne joue qu'avec au moins autant d'enregistrements
SUS_GRILLE_MIN = 3     # points de grille de 15 s pour calculer la part touchée


# Gabarit : pas de jugement à moins de 30 s du début ou de la fin habituels du
# programme (mesure du 2026-12-10 : 30 et 60 s donnent les mêmes totaux ; 60 s
# laissait passer une pause en trop d'un magazine finissant 3,8 s trop près).
GAB_MARGE = 30.0


def _suspecte_gabarit(breaks, i, total, gab, pubs, n_biblio, r):
    """Pause jugée d'après le gabarit de son émission régulière (emissions.py) :
    durée plus courte que les pauses habituelles, ou trop près d'une autre
    pause, ET aucune pub déjà entendue. Vaut aussi dans les dernières minutes,
    entre le début et la fin habituels du programme (magazine : pauses en
    trop dans le dernier segment, que la règle de la chaîne ne jugeait pas)."""
    s, e = breaks[i]
    if s <= 1.0 or e >= total - 1.0:
        return
    if gab.get("debut") is not None and s < float(gab["debut"]) + GAB_MARGE:
        return
    if gab.get("fin") is not None and e > float(gab["fin"]) - GAB_MARGE:
        return
    if pubs is None or n_biblio < SUS_BIBLIO_MIN:
        return
    pub = sum(max(0.0, min(e, y) - max(s, x)) for x, y in pubs)
    if r["pub_s"] is None:
        r["pub_s"] = round(pub, 1)
    if pub >= SUS_PUB:
        return
    vois = [x for x in ((s - breaks[i - 1][1]) if i > 0 else None,
                        (breaks[i + 1][0] - e) if i + 1 < len(breaks) else None) if x is not None]
    esp = min(vois) if vois else None
    A = (e - s) < SUS_DUREE * float(gab["pause_min"])
    B = esp is not None and esp < SUS_ESPACE * float(gab["segment_min"])
    r["criteres"]["gabarit"] = bool(A or B)
    if not (A or B) or r["suspecte"]:
        return
    r["suspecte"] = True
    r["gabarit"] = True
    r["raisons"] = []
    if A:
        r["raisons"].append(f"plus courte ({e - s:.0f} s) que les pauses habituelles de "
                            f"l'émission ({float(gab['pause_min']):.0f} s et plus)")
    if B:
        r["raisons"].append(f"à {esp:.0f} s d'une autre pause (l'émission a au moins "
                            f"{float(gab['segment_min']):.0f} s de programme entre deux pauses)")
    r["raisons"].append("aucune pub déjà entendue")


# Comportements par défaut d'une chaîne sans apprentissage (2026-12-14) :
# un utilisateur qui ne valide pas doit quand même avoir un .edl
# valable). Mesure : outil\claude\travail\defauts\defauts_essai.py, 73 révisions
# détectées comme sur une installation neuve.
#  - délai du logo de 4 s sans profil : 406 -> 425/659 limites exactes ;
#  - pause intérieure de moins de 120 s hors du .edl sans bornes apprises :
#    émission sautée 91 -> 74 min, pauses en trop 36 -> 18, aucune vraie pause
#    perdue de plus (150 s en perd 2 ; l'écart minimal entre pauses en perdait 14) ;
#  - début du programme détecté plus de 120 s avant l'horaire (marge d'Emby) :
#    1re pause prolongée jusqu'à l'horaire dans le .edl (2 pauses retrouvées,
#    rien de cassé).
DELAI_DEFAUT = 4.0
PAUSE_MIN_DEFAUT = 120.0
HORAIRE_AVANCE = 120.0


def profil_defaut():
    """Profil d'une chaîne qui n'en a pas encore (réglage `delai_logo_defaut`)."""
    x = reglages.get("delai_logo_defaut")
    x = DELAI_DEFAUT if x is None else float(x)
    return {"choix": "défaut", "logo_delay": x} if x else None


def pause_min_defaut():
    x = reglages.get("pause_min_defaut")
    return PAUSE_MIN_DEFAUT if x is None else float(x)


def pauses_suspectes(breaks, d, fps, total, cuts, bornes=None, pubs=None,
                     n_biblio=0, grille=False, pre=180.0, post=120.0, gabarit=None):
    """Pour chaque pause : {"suspecte", "raisons", "duree", "espace",
    "pub_s", "grille", "criteres"}. `pubs` : passages déjà entendus comme
    pub [(début, fin)] ; `n_biblio` : taille de la bibliothèque. `grille` :
    calcule aussi la part des points d'une grille de 15 s touchés par une
    coupe (indicatif ; fiable sur Radio-Canada seulement). `gabarit` : celui
    de l'émission régulière (emissions.gabarit_pour), jugé en plus."""
    bornes = bornes or {}
    dmin = float(bornes.get("pause_min") or 0.0)
    gmin = float(bornes.get("segment_min") or 0.0)
    out = []
    for i, (s, e) in enumerate(breaks):
        r = {"suspecte": False, "raisons": [], "duree": round(e - s, 2),
             "espace": None, "pub_s": None, "grille": None, "criteres": {}}
        out.append(r)
        # Premières et dernières minutes (marge d'Emby + NEXT_SHOW) : émission
        # en retard, horloges décalées, courte pause d'avant le film... Ces
        # pauses n'ont pas la forme d'une pause normale : jamais jugées par les
        # bornes de la chaîne (le gabarit d'une émission régulière, lui, sait
        # où son programme commence et finit).
        if s < pre + NEXT_SHOW or e > total - post - NEXT_SHOW:
            r["bord"] = True
            if gabarit:
                _suspecte_gabarit(breaks, i, total, gabarit, pubs, n_biblio, r)
            continue
        vois = [x for x in ((s - breaks[i - 1][1]) if i > 0 else None,
                            (breaks[i + 1][0] - e) if i + 1 < len(breaks) else None)
                if x is not None]
        esp = min(vois) if vois else None
        r["espace"] = None if esp is None else round(esp, 2)
        A = dmin > 0 and (e - s) < SUS_DUREE * dmin
        B = gmin > 0 and esp is not None and esp < SUS_ESPACE * gmin
        C = False
        if pubs is not None and n_biblio >= SUS_BIBLIO_MIN:
            pub = sum(max(0.0, min(e, y) - max(s, x)) for x, y in pubs)
            r["pub_s"] = round(pub, 1)
            C = pub < SUS_PUB
        if grille:
            ev, _ = _grille_events(d, fps, cuts, s - 5, e + 5)
            n = len([g for g in s + 15.0 * np.arange(1, int((e - s) / 15.0) + 1)
                     if g < e - 1.0])
            if n >= SUS_GRILLE_MIN:
                r["grille"] = round(_grille_hits(ev, s, e) / n, 2)
        r["criteres"] = {"duree": bool(A), "espace": bool(B), "pub": bool(C)}
        pdef = 0.0 if dmin > 0 else pause_min_defaut()
        if pdef and (e - s) < pdef:
            # chaîne sans bornes apprises : seuil par défaut, sans exiger C
            # (la bibliothèque de pubs est vide sans validation)
            r["suspecte"] = True
            r["criteres"]["defaut"] = True
            r["raisons"].append(f"plus courte ({e - s:.0f} s) que {pdef:.0f} s "
                                "(seuil par défaut : chaîne sans bornes apprises)")
        elif (A or B) and C:
            r["suspecte"] = True
            if A:
                r["raisons"].append(f"plus courte ({e - s:.0f} s) que la plus "
                                    f"courte pause validée de la chaîne ({dmin:.0f} s)")
            if B:
                r["raisons"].append(f"à {esp:.0f} s d'une autre pause (programme "
                                    f"minimal validé entre deux pauses : {gmin:.0f} s)")
            r["raisons"].append("aucune pub déjà entendue")
        if gabarit:
            _suspecte_gabarit(breaks, i, total, gabarit, pubs, n_biblio, r)
    return out


def suspectes_claude(sus, limites):
    """Pauses où Claude ne voit aucune vraie limite, ni au début ni à la fin
    (aide_claude.py) : suspectes, comme celles de pauses_suspectes (en place)."""
    for x, l in zip(sus, limites or []):
        if l and all((i or {}).get("sans_limite") for i in l):
            x["suspecte"] = True
            x["raisons"].append("aucune vraie limite aux deux bouts selon Claude")


# Une pause écartée du .edl pour sa seule durée y revient si Claude est sûr de ses deux
# bouts, avec deux limites. 153 enregistrements validés, 495 vraies pauses : la plus courte
# fait 122 s, et 0,2 % font moins de 0,5 fois la plus courte connue quand la chaîne n'a
# qu'un enregistrement validé. 7 fausses pauses connues sur 8 : 46 à 107 s.
CLAUDE_DUREE = 0.5       # au moins cette part de la plus courte pause validée de la chaîne
CLAUDE_DUREE_MIN = 120.0 # … et au moins ces secondes


def _confirmable(x, dmin):
    """Pause « suspecte » que Claude peut faire revenir dans le .edl (confirmees_claude)."""
    c = x.get("criteres") or {}
    return bool(x["suspecte"] and dmin > 0 and c.get("duree") and not c.get("espace")
                and not c.get("gabarit") and x["duree"] >= max(CLAUDE_DUREE * dmin, CLAUDE_DUREE_MIN))


def hors_edl(sus, bornes):
    """Rangs des pauses suspectes que Claude ne peut pas faire revenir dans le .edl en les
    confirmant : ses questions vont d'abord aux autres (aide_claude.limites_a_soumettre)."""
    dmin = float((bornes or {}).get("pause_min") or 0.0)
    return {i for i, x in enumerate(sus) if x["suspecte"] and not _confirmable(x, dmin)}


def confirmees_claude(sus, limites, bornes):
    """Pauses « suspectes » seulement parce que plus courtes que celles de la chaîne, mais
    dont Claude est sûr des deux bouts : plus suspectes (en place). Leurs rangs. Une pause
    trop proche d'une autre, ou hors des habitudes de son émission, reste suspecte."""
    dmin = float((bornes or {}).get("pause_min") or 0.0)
    out = []
    for i, (x, l) in enumerate(zip(sus, limites or [])):
        if not _confirmable(x, dmin):
            continue
        if l and all((k or {}).get("confirme") or (k or {}).get("origine") == "claude" for k in l):
            x["suspecte"], x["confirmee"] = False, True
            x["raisons"] = []
            out.append(i)
    return out


# Rognage du .edl (2026-12-10, règle « A »). Le .edl sert à
# regarder AVANT la validation : une pause qui déborde fait sauter du programme,
# alors qu'une pause un peu trop courte ne fait voir que quelques secondes de
# pub. Le .VPrj et l'outil gardent les limites détectées. Mesure sur 70
# révisions jamais vues (outil\claude\travail\edl_confirme\analyse2.py) :
# programme sauté 15,2 -> 7,5 min, pub vue en plus 20,8 min.
EDL_DOUTEUSE = 5.0       # limite « douteuse » : rentrée de 5 s dans la pause
EDL_PLAFOND = 1.05       # pause du milieu : au plus 1,05 × la plus longue pause (émission, sinon chaîne)
EDL_DEBUT = 15.0         # 1re pause (début du fichier) : finit au plus 15 s après le début habituel
EDL_DEBUT_MARGE = 160.0  # … ou, sans gabarit, au plus 160 s après la marge d'Emby
EDL_FIN = 15.0           # dernière pause : commence au plus tôt 15 s avant la fin habituelle (gabarit)
EDL_MIN = 5.0            # une pause rognée à moins de 5 s n'est pas écrite


def rogner_edl(pauses, niveaux, total, pre, gabarit=None, bornes=None, horaire=False,
               fin_prevue=None, fin_confirmee=False):
    """Bornes à écrire dans le .edl pour chaque pause : [(début, fin, raisons)].
    `niveaux` : [(niveau du début, niveau de la fin)] (« sûre », « probable »,
    « douteuse », « bord » ou None). `horaire` : `pre` est la marge réelle de la
    minuterie d'Emby (le programme ne commence pas plus de HORAIRE_AVANCE s
    avant) ; sans gabarit, une 1re pause qui finit avant est prolongée.
    `fin_prevue` : heure de fin prévue (s dans le fichier). Couper la fin trop tôt fait
    manquer le programme, trop tard ne montre que de la pub : une dernière pause qui
    commence avant n'est écrite qu'à partir de là, sauf si son début est confirmé
    (`fin_confirmee`).
    Une limite « sûre » ou « probable » est toujours écrite telle quelle : seules les
    autres sont rognées (mesuré sur 80 enregistrements : les rogner laissait voir 6 min
    de pub de plus et ne protégeait que quelques secondes d'émission)."""
    fiable = {"probable", "sûre"}
    out = []
    for (s, e), (nd, nf) in zip(pauses, niveaux):
        a = b = 0.0
        raisons = []
        debut, fin = s <= 1.0, e >= total - 1.0
        if not debut and nd == "douteuse":
            a = EDL_DOUTEUSE
        if not fin and nf == "douteuse":
            b = EDL_DOUTEUSE
        if a or b:
            raisons.append("limite douteuse")
        if not debut and not fin:
            m = (gabarit or {}).get("pause_max") or (bornes or {}).get("pause_max")
            if m and not (nd in fiable and nf in fiable):
                exces = (e - s - a - b) - EDL_PLAFOND * float(m)
                if exces > 0:
                    if nf in fiable:
                        a += exces
                    elif nd in fiable:
                        b += exces
                    else:
                        a += exces / 2
                        b += exces / 2
                    raisons.append(f"plus longue que {EDL_PLAFOND} × {float(m):.0f} s")
        if debut and not fin:
            if (gabarit or {}).get("debut") is not None:
                lim = float(gabarit["debut"]) + EDL_DEBUT
            else:
                lim = pre + EDL_DEBUT_MARGE
            if e > lim and nf not in fiable:
                b = max(b, e - lim)
                raisons.append("finit après le début habituel du programme")
            elif (horaire and (gabarit or {}).get("debut") is None
                  and e < pre - HORAIRE_AVANCE):
                b = e - pre                     # négatif : pause prolongée
                raisons.append("programme détecté plus de "
                               f"{HORAIRE_AVANCE:.0f} s avant l'horaire")
        if fin and not debut and nd not in fiable and (gabarit or {}).get("fin") is not None:
            lim = float(gabarit["fin"]) - EDL_FIN
            if s < lim:
                a = max(a, lim - s)
                raisons.append("commence avant la fin habituelle du programme")
        if (fin and not debut and fin_prevue is not None and not fin_confirmee
                and nd not in fiable and s + a < fin_prevue):
            a = fin_prevue - s
            raisons.append("commence avant l'heure de fin prévue, sans confirmation")
        out.append((s + a, e - b, raisons))
    return out


def fin_prevue(minut, total):
    """Heure de fin prévue par la minuterie d'Emby, en secondes dans le fichier (None si
    inconnue). Fichier plus court que prévu : comptée depuis sa fin."""
    if not minut or not minut.get("duree"):
        return None
    return min(minut["pre"] + minut["duree"], total - minut["post"])


def write_pauses_json(path, video, tag, d, fps, total, profile, breaks, sus,
                      limites, bornes, biblio, marges=None, emby=None, gabarit=None):
    """Fichier d'accompagnement de l'outil : TOUTES les pauses détectées,
    avec ce que le .VPrj ne sait pas porter (confiance des limites, pauses
    suspectes, ce qui est allé dans le .edl)."""
    import datetime
    import json
    pauses = []
    for (s, e), x, lim in zip(breaks, sus, limites or [None] * len(breaks)):
        pauses.append({
            "debut": round(float(s), 3), "fin": round(float(e), 3),
            "debut_image": int(round(s * fps)),
            "fin_image": int(round(e * fps)) - 1,
            "dans_edl": not x["suspecte"], "suspecte": x["suspecte"],
            "raisons": x["raisons"], "duree": x["duree"],
            "espace": x["espace"], "pub_s": x["pub_s"], "grille": x["grille"],
            # bornes réellement écrites dans le .edl (rognage, voir rogner_edl)
            "edl": x.get("edl"), "rognage": x.get("rognage"),
            "limites": lim})
    doc = {"format": 1,
           "etat": "détecté",          # la validation viendra dans une étape suivante
           "date": datetime.datetime.now().isoformat(timespec="seconds"),
           "video": video, "chaine": tag,
           "images_par_seconde": round(float(fps), 5),
           "images": int(len(d["mean"])), "duree": round(float(total), 2),
           "profil": (profile or {}).get("choix", "aucun"),
           "bornes": bornes or None, "bibliotheque_pubs": biblio,
           "marges": marges, "emby": emby, "gabarit": gabarit,
           "pauses": pauses}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("npz")
    ap.add_argument("edl")
    ap.add_argument("--ref", help=".edl ou .VPrj de référence")
    ap.add_argument("--vprj", help="écrire aussi un projet VideoReDo ici")
    ap.add_argument("--video", help="chemin de la vidéo (pour le .VPrj)")
    ap.add_argument("--fps", type=float, default=None,
                    help="par défaut : cadence mesurée par measure.py")
    ap.add_argument("--audio-offset", type=float, default=None,
                    help="par défaut : valeur mesurée par measure.py")
    ap.add_argument("--mode", choices=["logo", "black"], default="logo")
    ap.add_argument("--min-break", type=float, default=45.0)
    ap.add_argument("--merge-gap", type=float, default=15.0)
    ap.add_argument("--pre-padding", type=float, default=None,
                    help="marge avant, s (par défaut : celle de la minuterie "
                         "d'Emby de cet enregistrement, sinon 180)")
    ap.add_argument("--post-padding", type=float, default=None,
                    help="marge après, s (par défaut : celle de la minuterie "
                         "d'Emby de cet enregistrement, sinon 120)")
    ap.add_argument("--logo-delay", type=float, default=None,
                    help="retard du retour du logo après une pause, s "
                         "(remplace celui du profil)")
    ap.add_argument("--profile", help="profil de chaîne (profils/NOM.json)")
    ap.add_argument("--calibrate", metavar="NOM",
                    help="apprendre le profil NOM à partir de --ref")
    ap.add_argument("--fiche", default=None,
                    help="où écrire la fiche .pauses.json (par défaut : "
                         "fiches\\<nom>.pauses.json dans le dossier du détecteur)")
    ap.add_argument("--no-bounds", action="store_true",
                    help="ne pas couper avant/après le programme")
    a = ap.parse_args()

    d = dict(np.load(a.npz))
    if a.fps is None:
        a.fps = fps_of(d)
    if a.audio_offset is None:
        a.audio_offset = float(d.get("audio_offset", 0.0))
    total = len(d["mean"]) / a.fps
    print(_j("j.detect.duree_analysee_images", a=fmt(total), b=len(d['mean'])))

    import json
    import os
    # Marges réelles de CET enregistrement : sa minuterie d'Emby (emby.py).
    # Elle est aussi rangée dans la fiche mesures\<nom>.json, pour que le
    # bilan et l'outil utilisent les mêmes marges.
    minut = None
    try:
        if a.video:
            import emby
            minut = emby.noter_fiche(os.path.splitext(a.npz)[0] + ".json",
                                     a.video)
    except Exception as ex:
        print(_j("j.detect.minuterie_emby_illisible_marges", a=ex))
    if a.pre_padding is None:
        a.pre_padding = minut["pre"] if minut else 180.0
    if a.post_padding is None:
        a.post_padding = minut["post"] if minut else 120.0
    print(_jr("j.detect.marges_programme", a=f"{a.pre_padding:.0f}", b=f"{a.post_padding:.0f}",
              c=_j("j.detect.marges_source_emby" if minut else "j.detect.marges_source_defaut")))
    if minut and minut.get("duree"):
        prevu = minut["pre"] + minut["duree"] + minut["post"]
        if total < prevu - 60.0:
            print(_jr("j.detect.programme_enregistrement_plus_court", a=f"{prevu - total:.0f}", b=fmt(prevu)))
    prof_dir = reglages.donnees("profils")
    profile = None
    if a.profile and not a.calibrate:
        # Profil de l'émission (ou « films ») s'il existe, sinon la chaîne
        for name in profile_names(a.profile, a.video):
            ppath = os.path.join(prof_dir, name + ".json")
            if os.path.exists(ppath):
                with open(ppath, encoding="utf-8") as f:
                    profile = json.load(f)
                print(_jr("j.detect.profil", a=name, b=profile.get('choix', '?')))
                break
        else:
            profile = None if a.calibrate else profil_defaut()
            print(_jr("j.detect.pas_profil_defaut", a=a.profile)
                  + (_j("j.detect.pas_profil_delai", a=f"{profile['logo_delay']:.0f}") if profile else ""))
    infos = {}
    bumper = None
    if a.profile and a.video and not a.calibrate:
        try:                         # bumper de durée fixe de l'émission (emissions.py)
            import emissions
            nom_b = os.path.splitext(os.path.basename(a.video))[0]
            fiche_b = os.path.join(reglages.donnees("mesures"), nom_b + ".json")
            meta_b = {}
            if os.path.exists(fiche_b):
                with open(fiche_b, encoding="utf-8-sig") as f:
                    meta_b = json.load(f)
            bumper = emissions.bumper_pour(a.profile, group_of(a.video), meta_b)
        except Exception as ex:
            print(_j("j.detect.bumper_emission_indisponible", a=ex))
    REPERES_VUS.clear()
    breaks, raw, cuts, total = run_detection(
        d, a.fps, profile, a.audio_offset, a.logo_delay, a.pre_padding,
        a.post_padding, a.mode, a.min_break, a.merge_gap,
        no_bounds=a.no_bounds or bool(a.calibrate),
        reperes=None if a.calibrate else load_reperes(
            a.profile, group_of(a.video) if a.video else None),
        grille=a.profile in GRI_CHAINES, infos=infos, bumper=bumper)
    if a.profile and not a.calibrate and REPERES_VUS:
        try:                         # simple note pour l'écran Gestion, jamais bloquante
            noter_utilisation(a.profile, sorted(REPERES_VUS))
        except Exception:
            pass
    # De quoi juger les pauses suspectes (plus bas, et avant les questions à Claude).
    bornes, biblio, gabarit, juger = None, {"n": 0}, None, None
    try:
        if a.profile and not a.calibrate:
            pb = os.path.join(prof_dir, "bornes.json")
            if os.path.exists(pb):
                with open(pb, encoding="utf-8") as f:
                    bornes = json.load(f).get(a.profile)
            nom = os.path.splitext(os.path.basename(a.video or a.npz))[0]
            try:                     # gabarit de l'émission régulière (emissions.py)
                import emissions
                fiche = os.path.join(reglages.donnees("mesures"), nom + ".json")
                meta_g = {}
                if os.path.exists(fiche):
                    with open(fiche, encoding="utf-8-sig") as f:
                        meta_g = json.load(f)
                gabarit = emissions.gabarit_pour(a.profile, group_of(a.video or ""), meta_g)
                if gabarit:
                    print(_jr("j.detect.gabarit_emission_pauses_plus", a=group_of(a.video or ''), b=f"{gabarit['pause_min']:.0f}", c=gabarit['episodes']))
            except Exception as ex:
                print(_jr("j.detect.gabarit_emission_indisponible", a=ex))
            pubs = None
            if bornes or gabarit:
                import ephemeres
                pubs, biblio = ephemeres.intervalles(d, sauf=nom)

            def juger(br):
                return pauses_suspectes(br, d, a.fps, total, cuts, bornes, pubs,
                                        biblio.get("n", 0), a.profile in GRI_CHAINES,
                                        a.pre_padding, a.post_padding, gabarit)
    except Exception as ex:
        print(_jr("j.detect.pauses_suspectes_controle_impossible", a=ex))

    def tard(br):
        try:
            return hors_edl(juger(br), bornes) if juger else ()
        except Exception:            # ordre des questions seulement : jamais bloquant
            return ()
    # Aide de Claude (facultative, aide_claude.py) : jamais bloquante.
    if a.video and a.profile and not a.calibrate and infos.get("limites"):
        try:
            import aide_claude
            if aide_claude.active() and os.path.exists(a.video):
                breaks = aide_claude.ameliorer(
                    breaks, infos["limites"], d, a.fps, cuts, total, a.video, a.profile,
                    os.path.splitext(os.path.basename(a.video))[0], minut, tard)
        except Exception as ex:
            print(_jr("j.claude.erreur", a=ex))

    if a.calibrate:
        if not (a.ref and raw):
            raise SystemExit("--calibrate demande --ref et un logo détecté")
        prof = build_profile(d, a.fps, raw, read_edl(a.ref), total,
                             a.pre_padding, a.post_padding)
        os.makedirs(prof_dir, exist_ok=True)
        path = os.path.join(prof_dir, a.calibrate + ".json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(prof, f)
        print(_jr("j.detect.profil_enregistre_delai_logo", a=a.calibrate, b=f"{prof.get('logo_delay', 0):.1f}", c=prof['n_start'], d=prof['n_end'], e=path))
        print(_jr("j.detect.relancez_avec_profile", a=a.calibrate))
        return

    # Pauses suspectes : absentes du .edl (visionnement), gardées dans le
    # .VPrj et le .pauses.json (validation). Rien ici ne doit faire échouer
    # la détection : au moindre souci, toutes les pauses vont dans le .edl.
    sus = [{"suspecte": False, "raisons": [], "duree": round(e - s, 2),
            "espace": None, "pub_s": None, "grille": None} for s, e in breaks]
    try:
        if juger:
            sus = juger(breaks)
    except Exception as ex:
        print(_jr("j.detect.pauses_suspectes_controle_impossible", a=ex))
    suspectes_claude(sus, infos.get("limites"))
    for i in confirmees_claude(sus, infos.get("limites"), bornes):
        print(_jr("j.claude.pause_confirmee", a=fmt(breaks[i][0]), b=fmt(breaks[i][1]),
                  c=f"{sus[i]['duree']:.0f}", d=f"{bornes['pause_min']:.0f}"))
    surs = [b for b, x in zip(breaks, sus) if not x["suspecte"]]
    for (s, e), x in zip(breaks, sus):
        if x["suspecte"]:
            # (« Pauses » : mot que le filtre du journal de comskip.ps1 retient)
            print(_jr("j.detect.pauses_suspectes_absente_edl", a=fmt(s), b=fmt(e), c=" ; ".join(_tm(r, None) for r in x["raisons"])))
    # Rognage du .edl (rogner_edl) : niveaux de confiance mesurés sur la chaîne
    # (profils\confiance.json, comme dans l'outil). Au moindre souci : pas de rognage.
    try:
        import matin
        stats = matin.load_json(os.path.join(prof_dir, "confiance.json"), {})
        lim = infos.get("limites") or [None] * len(breaks)
        niv = [tuple(matin.niveau_limite(a.profile or "", i["origine"], stats)[0] for i in l)
               if l else (None, None) for l in lim]
        rog = rogner_edl(breaks, niv, total, a.pre_padding, gabarit, bornes,
                         horaire=bool(minut) and not bornes,
                         fin_prevue=fin_prevue(minut, total),
                         fin_confirmee=bool(lim and lim[-1] and (
                             lim[-1][0].get("confirme") or lim[-1][0]["origine"] == "claude")))
        surs = []
        for (s, e), x, (s2, e2, r) in zip(breaks, sus, rog):
            if x["suspecte"]:
                continue
            if e2 - s2 < EDL_MIN:
                print(_jr("j.detect.pauses_rognees_trop_courte", a=fmt(s), b=fmt(e), c=" ; ".join(_tm(x, None) for x in r)))
                x["rognage"] = r
                continue
            surs.append((s2, e2))
            x["edl"] = [round(s2, 3), round(e2, 3)]
            if r:
                x["rognage"] = r
                print(_jr("j.detect.pauses_rognees_dans_edl", a=fmt(s), b=fmt(e), c=fmt(s2), d=fmt(e2), e=" ; ".join(_tm(x, None) for x in r)))
    except Exception as ex:
        print(_jr("j.detect.rognage_edl_impossible_pauses", a=ex))
        surs = [b for b, x in zip(breaks, sus) if not x["suspecte"]]
    with open(a.edl, "w", encoding="utf-8") as f:
        for s, e in surs:
            f.write(f"{s:.2f}\t{e:.2f}\t3\n")
    print("\n" + _jr("j.detect.pauses_ecrites", a=len(surs), b=a.edl,
                     c=f"{sum(e - s for s, e in surs) / 60:.1f}")
          + (_j("j.detect.pauses_laissees", a=len(breaks) - len(surs)) if len(surs) < len(breaks) else ""))
    if a.vprj and not reglages.get("vprj"):
        print(_jr("j.detect.projet_vprj_non_ecrit"))
    elif a.vprj:
        write_vprj(a.vprj, a.video or "", breaks, cuts, a.fps)
        print(_jr("j.detect.projet_videoredo_ecrit_dans", a=a.vprj, b=len(breaks)))
    try:
        # Rangée dans le dossier du détecteur (fiches\), pas à côté de la
        # vidéo : la synchronisation vers la bibliothèque ne la copie pas, et
        # elle reste quand la vidéo est effacée.
        pj = a.fiche
        if pj is None:
            fd = reglages.donnees("fiches")
            os.makedirs(fd, exist_ok=True)
            pj = os.path.join(fd, os.path.splitext(os.path.basename(
                a.video or a.edl))[0] + ".pauses.json")
        write_pauses_json(pj, a.video or "", a.profile or "", d, a.fps, total,
                          profile, breaks, sus, infos.get("limites"), bornes,
                          biblio, [a.pre_padding, a.post_padding], minut, gabarit)
        print(_jr("j.detect.fiche_pauses_ecrite_dans", a=pj))
    except Exception as ex:
        print(_jr("j.detect.fiche_pauses_ecriture_impossible", a=ex))

    if a.ref:
        compare(breaks, read_edl(a.ref), total)


if __name__ == "__main__":
    main()
