"""Aide de Claude à la détection des pauses (facultative, réglage « claude_detection »).

Après la détection, au plus QUESTIONS_H limites douteuses par heure de vidéo (débuts et
fins du programme d'abord) sont montrées à Claude (Opus) : une planche d'images par position candidate,
précédée d'une planche d'exemples tirée d'un autre enregistrement validé de la même
émission (ou de la même chaîne) ; sans exemple pour la chaîne (premier enregistrement),
les mêmes questions sont posées sans elle. La limite n'est déplacée que si Claude se dit « sûr ».

Jamais bloquant : sans crédit, sans connexion, ou à la moindre erreur, plus aucune
question pour cette détection (message au journal) ; tout reprend à la suivante.

Exemples : fabriqués à la validation (`python aide_claude.py exemple <nom>`, lancé par
l'outil), rangés dans <données>/exemples_claude/. Rien n'y est jamais envoyé ailleurs
qu'à Claude, au moment d'une question.

    python aide_claude.py exemple <nom>    planche d'exemples d'un enregistrement validé
    python aide_claude.py exemples         celle de chaque enregistrement validé dont la vidéo existe
"""
import asyncio
import base64
import datetime
import io
import json
import os
import random
import re
import shutil
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

ICI = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(ICI, "lib"), os.path.join(ICI, "outil")):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)
import numpy as np  # noqa: E402

import reglages  # noqa: E402
from langues import j as _j, jr as _jr  # noqa: E402

MODELE = "opus"            # décision de l'usager : Opus seulement (Sonnet et Haiku dégradent)
QUESTIONS_H = 8            # limites soumises au plus, par heure de vidéo
QUESTIONS_MIN = 8          # … et ce maximum n'est jamais plus petit que ça
DUREE_MAX_S = 600          # temps total au plus pour Claude dans une détection
QUESTION_MAX_S = 120       # une question sans réponse dans ce délai est abandonnée
RESTE_MIN_S = 20           # moins que ça avant DUREE_MAX_S : plus de question
FEN = 120.0                # candidates cherchées à ± FEN s de la limite du détecteur
FRISE_S = 200.0            # recherche plus large (aucune candidate ne convient) : frise à ± FRISE_S s
FRISE_N, FRISE_COL = 48, 8 # images de la frise, et par rangée
# Début du programme : cherché par rapport à l'heure prévue (minuterie d'Emby), pas au
# début du fichier. 139 enregistrements validés : de 123 s avant à 341 s après, 90 % de
# 24 à 131 s après.
DEBUT_AVANT, DEBUT_APRES = 180.0, 270.0   # 1re frise : de H - 180 s à H + 270 s
DEBUT_LOIN = 300.0                        # programme reporté : une 2e frise, 300 s de plus
DEBUT_TOT, DEBUT_TARD = 30.0, 200.0       # détecté plus de 30 s avant H, ou plus de 200 s après : douteux
RANGS = 8                  # candidates au plus par planche (limite du détecteur comprise)
DECAL = [-4.0, -1.5, -0.4, 0.4, 1.5, 4.0]
DECAL_FIN = DECAL + [8.0, 15.0]   # fin de pause : plus loin, pour voir si l'émission a vraiment repris
L, H = 200, 112            # taille d'une image des planches
GROUPE_S = 4.2             # images à moins de GROUPE_S s l'une de l'autre : un seul ffmpeg
_VUES = {}                 # images déjà sorties : {"video": chemin, n°: image}
EXEMPLE_JOURS = 120        # un exemple plus vieux n'est plus utilisé (et il est effacé)
EXEMPLES_GARDES = 3        # planches gardées par émission (ou par chaîne pour les films)
PRIORITE = {("bord", "douteuse"): 0, ("", "douteuse"): 1, ("bord", "probable"): 2, ("", "probable"): 3}

_INTRO = """Tu aides à repérer les pauses publicitaires dans des enregistrements de télévision (Québec, Canada, États-Unis).
"""
_REGLES = """Règles de l'usager pour situer une limite :
- Début de pause : là où l'émission laisse place à la pub, à une promo ou à l'habillage de la chaîne. Le générique de fin d'une émission ou d'un film (y compris le générique de doublage québécois) fait partie de l'émission ; la pause commence après lui.
- Fin de pause : là où l'émission reprend (ou commence). Les indicatifs et bumpers de la chaîne (ex. « ciné-fête », « Ciné magie », « Cinéma des fêtes », logo CBC Gem, CBS, avertissement de contenu, décompte « Dans un instant ») font partie de la pause. Un carton au titre de l'émission elle-même (son titre ou ses initiales) fait partie de l'émission.
- Avant de choisir une fin de pause, vérifie ce qui suit : ce doit être l'émission elle-même (son plateau, son contenu, son carton ou celui d'une de ses rubriques). Si une promo, une pub ou un autre carton de la chaîne vient encore après, dans cette rangée ou dans une rangée plus tardive, la pause n'est pas finie.
- Une règle de l'usager propre à l'émission, donnée avec la question, l'emporte sur ces règles générales.
- Un segment « AU RETOUR » (aperçu de la suite) fait partie de l'émission ; le carton de chaîne qui le suit ouvre la pause.
"""
# Retiré de la consigne quand la chaîne n'a encore aucun exemple validé.
_AVEC_EXEMPLE = """Une première image d'EXEMPLES précède : elle vient d'un autre épisode de la même émission (ou de la même chaîne), validé par l'usager ; elle montre où il place les limites, l'habillage de la chaîne qui ouvre et ferme ses pauses et, pour une émission régulière, à quoi ressemble l'émission. Sers-t'en pour reconnaître les conventions, puis juge la seconde image.
"""
_REGLES += _AVEC_EXEMPLE
CONSIGNE = _INTRO + """On te montre une planche : chaque rangée (A, B, C…) est une position candidate, avec des images avant et après (le trait rouge marque la position ; les temps sous les images sont relatifs à elle). Les rangées sont en ordre chronologique et l'heure de chacune dans l'enregistrement est écrite sous sa lettre : lis-les ensemble, comme le déroulement d'une même pause.
""" + _REGLES + """Choisis la rangée où se trouve la limite demandée, ou « aucune » si aucune ne convient.
Réponds UNIQUEMENT par une ligne JSON : {"choix": "A"|"B"|…|"aucune", "certitude": "sur"|"hesitant", "raison": "<10 mots au plus>"}"""
CONSIGNE_FRISE = _INTRO + """On te montre une frise : des images prises à intervalle régulier, en ordre chronologique (de gauche à droite, puis rangée suivante), chacune avec son numéro et l'heure dans l'enregistrement. Elle couvre plusieurs minutes autour d'une limite que le détecteur a mal placée.
""" + _REGLES + """Repère sur la frise le passage demandé et donne le numéro de la PREMIÈRE image qui suit ce passage. S'il y a plusieurs passages de ce genre, choisis celui qui est le plus près du milieu de la frise. Si la frise n'en montre aucun (que l'émission, ou que de la pub), réponds « aucune ».
Réponds UNIQUEMENT par une ligne JSON : {"choix": <numéro>|"aucune", "certitude": "sur"|"hesitant", "raison": "<10 mots au plus>"}"""

CONSIGNE_DEBUT = _INTRO + """On te montre une frise : des images prises à intervalle régulier, en ordre chronologique (de gauche à droite, puis rangée suivante), chacune avec son numéro et l'heure dans l'enregistrement. Elle couvre le moment où un programme doit commencer. Avant lui, on peut voir la fin de l'émission précédente (son générique compris), des pubs, des promos (y compris une bande-annonce de ce même programme) et l'habillage de la chaîne.
""" + _REGLES + """Le programme commence avec sa première image : logos des studios et générique d'ouverture compris, sauf règle contraire de l'usager.
Donne le numéro de la PREMIÈRE image du programme demandé. Si la frise commence alors que ce programme est déjà en cours, réponds « en_cours ». Si on n'y voit pas encore le programme, réponds « aucune ». Dans le doute entre l'émission précédente et le programme demandé, réponds « hesitant ».
Réponds UNIQUEMENT par une ligne JSON : {"choix": <numéro>|"en_cours"|"aucune", "certitude": "sur"|"hesitant", "raison": "<10 mots au plus>"}"""


class PlusDeCredit(Exception):
    pass


def active():
    return bool(reglages.get("claude_detection"))


def _dossier(*p):
    return reglages.donnees("exemples_claude", *p)


# ------------------------------------------------------------------ images
def _priorite_basse():
    """L'extraction des images cède le processeur à Emby (ffmpeg en hérite)."""
    import measure
    measure.priorite_basse()


def _groupes(ks, ecart):
    """Images n° ks (triées) réunies quand elles se suivent à `ecart` images au plus."""
    out = []
    for k in ks:
        if out and k - out[-1][-1] <= ecart:
            out[-1].append(k)
        else:
            out.append([k])
    return out


def _images(video, d, fps, ks):
    """Images n° ks (exactes, outil/images.py), PIL, réduites ; None si introuvable.

    Les images voisines sont sorties par un seul ffmpeg (GROUPE_S), et une image déjà
    sortie pour cette vidéo est reprise (_VUES). Groupe introuvable : image par image."""
    import images
    from PIL import Image
    tmp = tempfile.mkdtemp(prefix="claude_")
    n = len(d["mean"])
    if _VUES.get("video") != video:
        _VUES.clear()
        _VUES["video"] = video

    def lire(chemin):
        with Image.open(chemin) as im:
            return im.convert("RGB").resize((L, H))

    def une(k):
        for dk in (0, 1, -1, 3, -3):
            kk = int(min(max(k + dk, 0), n - 1))
            try:
                r = images.extraire(video, d["mean"], fps, kk, kk, tmp)
                return lire(r["images"][0][1])
            except Exception:
                continue
        return None

    def groupe(g):
        dos = tempfile.mkdtemp(prefix="g_", dir=tmp)
        try:
            r = dict(images.extraire(video, d["mean"], fps, g[0], g[-1], dos)["images"])
            return {k: lire(r[k]) for k in g}
        except Exception:
            return {k: une(k) for k in g}
        finally:
            shutil.rmtree(dos, ignore_errors=True)
    ks = [int(min(max(k, 0), n - 1)) for k in ks]
    try:
        a_faire = _groupes(sorted(set(ks) - set(_VUES)), int(GROUPE_S * fps))
        with ThreadPoolExecutor(4) as ex:
            for r in ex.map(groupe, a_faire):
                _VUES.update(r)
        return [_VUES[k] for k in ks]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _planche(rangs, trait_milieu, avec_etiquette, decal=DECAL):
    """rangs : [(titre, [images], trait)] -> JPEG (octets). Le trait est au passage de 0
    dans `decal` (temps des colonnes)."""
    from PIL import Image, ImageDraw
    gauche = 60 if avec_etiquette else 6
    milieu = sum(o < 0 for o in decal)
    haut_titre = 0 if avec_etiquette else 12
    im = Image.new("RGB", (gauche + len(decal) * (L + 4), 10 + len(rangs) * (H + 20 + haut_titre)), "white")
    dr = ImageDraw.Draw(im)
    for r, (titre, ims, trait) in enumerate(rangs):
        y = 10 + r * (H + 20 + haut_titre)
        if avec_etiquette:
            dr.text((10, y + H // 2 - 8), titre, fill="black")
        else:
            dr.text((gauche, y - 2), titre, fill="black")
        y += haut_titre
        for j, f in enumerate(ims):
            x = gauche + j * (L + 4)
            if f is not None:
                im.paste(f, (x, y))
            if avec_etiquette:
                dr.text((x + 2, y + H + 3), f"{decal[j]:+g} s", fill="black")
        if trait and trait_milieu:
            x = gauche + milieu * (L + 4) - 3
            dr.line([(x, y - 2), (x, y + H + 2)], fill="red", width=3)
    b = io.BytesIO()
    im.save(b, "JPEG", quality=85)
    return b.getvalue()


def _noir(d):
    floor = np.percentile(d["mean"], 0.5)
    return lambda k: d["mean"][k] <= floor + 8 and d["bright"][k] < 0.01


# ------------------------------------------------------------------ exemples
def fabriquer_exemple(nom):
    """Planche d'exemples d'un enregistrement validé, dont la vidéo existe encore :
    une transition début et une fin de pause validées, l'habillage d'ouverture et de
    fermeture de deux autres pauses, et (émission régulière) des images du programme.
    Aucune image noire. Renvoie le chemin, ou None (rien à faire)."""
    import detect
    import emissions
    import matin
    meta = matin.load_json(reglages.donnees("mesures", nom + ".json"), {})
    video = meta.get("video", "")
    vp = matin.projet_valide(nom, video) if hasattr(matin, "projet_valide") else None
    vp = vp or reglages.donnees("verites", nom + ".VPrj")
    if not (video and os.path.exists(video) and vp and os.path.exists(vp)):
        return None
    d = dict(np.load(reglages.donnees("mesures", nom + ".npz")))
    fps = detect.fps_of(d)
    n = len(d["mean"])
    dur = n / fps
    vrai = detect.read_vprj(vp)
    inter = [p for p in vrai if p[0] > 1 and p[1] < dur - 1]
    if not inter:
        return None
    tag, groupe = meta.get("channel", ""), detect.group_of(video) or ""
    try:
        reguliere = emissions.format_de(tag, groupe, meta)[0] == "reguliere"
    except Exception:
        reguliere = False
    noir = _noir(d)
    rng = random.Random(nom)

    def pas_noir(t, sens):
        k = int(min(max(round(t * fps), 0), n - 1))
        for _ in range(int(8 * fps)):
            if 0 <= k < n and not noir(k):
                return k
            k += sens
        return int(min(max(round(t * fps), 0), n - 1))
    p = rng.choice(inter)
    autres = [q for q in inter if q != p] or [p]
    pp = rng.sample(autres, min(2, len(autres)))
    while len(pp) < 2:
        pp.append(p)
    plan = [(_j("claude.ex.debut"), [pas_noir(p[0] + o, -1 if o < 0 else 1) for o in DECAL], True),
            (_j("claude.ex.fin"), [pas_noir(p[1] + o, -1 if o < 0 else 1) for o in DECAL], True),
            (_j("claude.ex.ouverture"), [pas_noir(q[0] + o, 1) for q in pp for o in (0.5, 1.5, 3)], False),
            (_j("claude.ex.fermeture"), [pas_noir(q[1] - o, -1) for q in pp for o in (3, 1.5, 0.5)], False)]
    if reguliere:
        prog = [(e, s2) for (_, e), (s2, _) in zip(vrai, vrai[1:]) if s2 - e > 30]
        ks = []
        for _ in range(60):
            if not prog or len(ks) == 6:
                break
            a, b = rng.choice(prog)
            k = int(round(rng.uniform(a + 5, b - 5) * fps))
            if 0 <= k < n and not noir(k):
                ks.append(k)
        if ks:
            plan.append((_j("claude.ex.programme"), ks, False))
    tous = [k for _, ks, _ in plan for k in ks]
    ims = iter(_images(video, d, fps, tous))
    rangs = [(t, [next(ims) for _ in ks], tr) for t, ks, tr in plan]
    os.makedirs(_dossier(), exist_ok=True)
    chemin = _dossier(nom + ".jpg")
    with open(chemin, "wb") as f:
        f.write(_planche(rangs, True, False))
    idx = matin.load_json(_dossier("index.json"), {})
    idx[nom] = {"chaine": tag, "groupe": groupe, "reguliere": reguliere,
                "date": datetime.date.today().isoformat(),
                "horodatage": datetime.datetime.now().isoformat(timespec="seconds")}
    menage(idx)
    return chemin


def menage(idx=None):
    """Planches éphémères : par émission (ou par chaîne pour les films), seules les
    EXEMPLES_GARDES plus récentes sont gardées ; les autres, celles de plus de
    EXEMPLE_JOURS jours et celles dont l'image manque sont effacées."""
    import matin
    if idx is None:
        idx = matin.load_json(_dossier("index.json"), {})
    limite = (datetime.date.today() - datetime.timedelta(days=EXEMPLE_JOURS)).isoformat()
    groupes = {}
    for nom, v in idx.items():
        groupes.setdefault((v.get("chaine"), v.get("groupe") or ""), []).append(nom)
    garder = set()
    for noms in groupes.values():
        noms.sort(key=lambda n: (idx[n].get("horodatage") or idx[n].get("date", "")), reverse=True)
        garder.update(n for n in noms[:EXEMPLES_GARDES]
                      if idx[n].get("date", "") >= limite and os.path.exists(_dossier(n + ".jpg")))
    for nom in [n for n in idx if n not in garder]:
        del idx[nom]
        try:
            os.remove(_dossier(nom + ".jpg"))
        except OSError:
            pass
    with reglages.ecriture(_dossier("index.json"), encoding="utf-8") as f:
        json.dump(idx, f, ensure_ascii=False, indent=1)
    return idx


def choisir_exemple(tag, groupe, sauf):
    """Exemple le plus récent : même émission, sinon même chaîne et même groupe
    (« films »), sinon même chaîne. Jamais l'enregistrement lui-même."""
    import matin
    idx = matin.load_json(_dossier("index.json"), {})
    limite = (datetime.date.today() - datetime.timedelta(days=EXEMPLE_JOURS)).isoformat()
    vus = [(v["date"], k, v) for k, v in idx.items()
           if k != sauf and v.get("chaine") == tag and v.get("date", "") >= limite
           and os.path.exists(_dossier(k + ".jpg"))]
    for crit in (lambda v: groupe and v["groupe"] == groupe,
                 lambda v: not groupe and not v["groupe"],
                 lambda v: True):
        c = sorted((x for x in vus if crit(x[2])), reverse=True)
        if c:
            return c[0][1]
    return None


# ------------------------------------------------------------------ candidates
def candidates(d, fps, cuts, pres, t0, genre, total):
    """Positions candidates autour de la limite t0 du détecteur : bords des noirs
    (début de pause : après le noir ; fin : 1re image noire) et changements de plan
    francs, classés par le contraste du logo de part et d'autre (émission d'un côté,
    pub de l'autre), puis par la force du saut. t0 est toujours la première."""
    n = len(d["diff"])
    a, b = max(int((t0 - FEN) * fps), 1), min(int((t0 + FEN) * fps), n - 1)
    step = len(d["mean"]) / len(pres)

    def logo(u0, u1):
        i, j = int(max(u0, 0) * fps / step), int(min(u1, total) * fps / step)
        return float(pres[i:j].mean()) if j > i else 0.5
    cs = []
    for c in cuts:
        be, ln = c[4], c[1]
        if t0 - FEN <= c[0] <= t0 + FEN:
            cs.append((be if genre == "debut" else be - ln, 30.0))
    med = float(np.median(d["diff"])) + 0.5
    sc = np.asarray(d["diff"][a:b], float) / med
    for k in np.flatnonzero(sc >= 6):
        cs.append(((a + k) / fps, float(sc[k])))
    uniq = []
    for t, s in sorted(cs, key=lambda x: -x[1]):
        if all(abs(t - q) >= 1.0 for q, _ in uniq):
            uniq.append((t, s))

    def cle(x):
        av, ap = logo(x[0] - 20, x[0] - 2), logo(x[0] + 2, x[0] + 20)
        con = (av - ap) if genre == "debut" else (ap - av)
        return -(con + 0.01 * min(x[1], 30))
    out = [t0]
    for t, _ in sorted(uniq, key=cle):
        if abs(t - t0) >= 1.0 and 0 < t < total - 0.5:
            out.append(t)
        if len(out) >= RANGS:
            break
    return out


def questions_max(total):
    """Limites soumises au plus pour une vidéo de `total` secondes."""
    return max(QUESTIONS_MIN, int(round(QUESTIONS_H * total / 3600.0)))


def _repartir(xs):
    """Même liste, dans un ordre qui couvre toute la vidéo : le premier, le dernier, puis
    toujours le plus loin de ceux déjà pris."""
    xs, pris = list(xs), []
    while xs:
        x = xs[0] if not pris else max(xs, key=lambda v: (min(abs(v - p) for p in pris), -v))
        xs.remove(x)
        pris.append(x)
    return pris


def limites_a_soumettre(breaks, niveaux, total, tard=()):
    """[(i, 0|1, bord)] : au plus questions_max(total) limites, débuts et fins du
    programme douteux d'abord ; jamais les « sûres » ni les bords du fichier.
    bord : la limite est le début ou la fin du programme.
    Au-delà de QUESTIONS_MIN limites, les pauses sont prises réparties sur toute la vidéo
    (les deux bouts d'une pause ensemble) : si le temps manque, la fin n'est pas oubliée.
    tard : rangs des pauses déjà hors du .edl (detect.hors_edl), soumises en
    dernier."""
    out = []
    for i, (s, e) in enumerate(breaks):
        for cote, t in ((0, s), (1, e)):
            if t <= 0.05 or t >= total - 1.0:
                continue
            bord = (cote == 0 and e >= total - 1.0) or (cote == 1 and s <= 0.05)
            pr = PRIORITE.get(("bord" if bord else "", niveaux[i][cote]))
            if pr is not None:
                out.append((pr + (10 if i in tard else 0), i, cote, bord))
    out.sort()
    if len(out) > QUESTIONS_MIN:
        tri = []
        for pr in sorted({x[0] for x in out}):
            classe = [x for x in out if x[0] == pr]
            for i in _repartir(sorted({x[1] for x in classe})):
                tri += [x for x in classe if x[1] == i]
        out = tri[:questions_max(total)]
    return [(i, c, b) for _, i, c, b in out]


def planche_question(video, d, fps, cs, genre):
    """Planche à juger : candidates en ordre chronologique, lettre et heure à gauche.
    -> (JPEG, lettres, positions dans l'ordre des lettres)."""
    import detect
    rangs_t = sorted(cs)
    lettres = "ABCDEFGH"[:len(rangs_t)]
    decal = DECAL_FIN if genre == "fin" else DECAL
    ims = iter(_images(video, d, fps, [int(round((t + o) * fps)) for t in rangs_t for o in decal]))
    rangs = [(f"{lt}\n{detect.fmt(t).split('.')[0]}", [next(ims) for _ in decal], True)
             for lt, t in zip(lettres, rangs_t)]
    return _planche(rangs, True, True, decal), lettres, rangs_t


def frise(video, d, fps, t0, total, zone=None):
    """Frise à intervalle régulier autour de t0, ou sur zone = (début, fin)
    -> (JPEG, temps des images)."""
    import detect
    from PIL import Image, ImageDraw
    a, b = zone or (t0 - FRISE_S, t0 + FRISE_S)
    a, b = max(a, 0.5), min(b, total - 0.5)
    ts = [float(x) for x in np.linspace(a, b, FRISE_N)]
    ims = _images(video, d, fps, [int(round(x * fps)) for x in ts])
    im = Image.new("RGB", (6 + FRISE_COL * (L + 4), 6 + -(-FRISE_N // FRISE_COL) * (H + 20)), "white")
    dr = ImageDraw.Draw(im)
    for k, (x, f) in enumerate(zip(ts, ims)):
        px, py = 6 + (k % FRISE_COL) * (L + 4), 6 + (k // FRISE_COL) * (H + 20)
        if f is not None:
            im.paste(f, (px, py))
        dr.text((px + 2, py + H + 3), f"n° {k + 1}   {detect.fmt(x).split('.')[0]}", fill="black")
    o = io.BytesIO()
    im.save(o, "JPEG", quality=85)
    return o.getvalue(), ts


def candidates_zone(d, fps, cuts, genre, a, b):
    """Positions candidates entre a et b (s) : bords des noirs, puis les plus forts
    changements d'image, à au moins 1 s l'un de l'autre."""
    n = len(d["diff"])
    cs = []
    for c in cuts:
        t = c[4] if genre == "debut" else c[4] - c[1]
        if a <= t <= b:
            cs.append((t, 1e6))
    i, j = max(int(a * fps), 1), min(int(b * fps), n - 1)
    df = np.asarray(d["diff"][i:j], float)
    cs += [((i + k) / fps, float(df[k])) for k in np.argsort(-df)[:400]]
    out = []
    for t, _ in sorted(cs, key=lambda x: -x[1]):
        if all(abs(t - q) >= 1.0 for q in out):
            out.append(t)
        if len(out) >= RANGS:
            break
    return out


# ------------------------------------------------------------------ Claude
def _sdk():
    lib = os.path.join(ICI, "outil", "lib_sdk")
    if os.name == "nt" and os.path.isdir(lib):
        import site
        site.addsitedir(lib)
    import claude_agent_sdk
    return claude_agent_sdk


_CREDIT = re.compile(r"usage limit|rate limit|credit|quota|limit reached|too many requests|"
                     r"billing|insufficient|429|limite", re.I)


async def _demander(sdk, exemple, planche, genre, lettres, regle="", large=False, programme=None):
    b64 = lambda x: base64.b64encode(x).decode()
    if programme is not None:
        q = _j("claude.q.programme", a=programme[0], b=programme[1])
    elif large:
        q = _j("claude.q.frise_debut") if genre == "debut" else _j("claude.q.frise_fin")
    else:
        q = (_j("claude.q.debut") if genre == "debut" else _j("claude.q.fin")) + " " + ", ".join(lettres) + "."
    if regle:
        q += " " + regle

    consigne = CONSIGNE_DEBUT if programme is not None else CONSIGNE_FRISE if large else CONSIGNE
    ex = []
    if exemple is None:
        consigne = consigne.replace(_AVEC_EXEMPLE, "")
    else:
        ex = [{"type": "text", "text": "EXEMPLES (autre épisode, validé) :"},
              {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64(exemple)}}]

    async def flux():
        yield {"type": "user", "message": {"role": "user", "content": ex + [
            {"type": "text", "text": "FRISE À JUGER :" if large or programme is not None else "PLANCHE À JUGER :"},
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64(planche)}},
            {"type": "text", "text": q}]}, "parent_tool_use_id": None, "session_id": "default"}
    opts = sdk.ClaudeAgentOptions(model=MODELE, system_prompt=consigne, setting_sources=[], tools=[], max_turns=1,
                                  cwd=tempfile.gettempdir())
    texte, fin = "", None
    async for m in sdk.query(prompt=flux(), options=opts):
        if isinstance(m, sdk.AssistantMessage):
            texte += "".join(b.text for b in m.content if isinstance(b, sdk.TextBlock))
        elif isinstance(m, sdk.ResultMessage):
            fin = m
    if fin is None or fin.is_error:
        msg = " ".join(str(x) for x in ((fin.errors or []) + [fin.result or "", fin.api_error_status or ""]
                                         if fin else [texte]))
        if _CREDIT.search(msg + " " + texte):
            raise PlusDeCredit(msg.strip() or texte.strip())
        raise RuntimeError(msg.strip() or "réponse vide")
    try:
        rep = json.loads(texte[texte.index("{"):texte.rindex("}") + 1])
    except ValueError:
        raise RuntimeError("réponse illisible : " + texte[:120])
    return rep


def poser_debut(br, limites, t, info):
    """Le programme commence à t : une seule pause, de 0 à t, remplace tout ce que le
    détecteur a mis avant (en place)."""
    while br and br[0][1] <= t + 1.0:
        br.pop(0)
        limites.pop(0)
    if br and br[0][0] < t:                       # à cheval sur t : la pause s'arrête là
        br.pop(0)
        limites.pop(0)
    br.insert(0, [0.0, t])
    limites.insert(0, [{"origine": "bord", "niveau": "bord"}, info])


def reorganiser(br, limites, b, cote, bord, t, info):
    """Limite de Claude qui ne tient pas dans la pause b telle que détectée : les pauses
    sont réorganisées (en place) au lieu de refuser sa réponse. -> « reunie », « voisine »
    ou None (toujours incohérent). 7 réponses de ce genre dans les enregistrements
    validés : 7 justes, à l'image près.
    - début ou fin du programme : les pauses franchies sont réunies à celle du bord ;
    - pause intérieure : la vraie limite est celle de la pause voisine, qui la reçoit ;
      b n'en a pas (« sans_limite », donc suspecte), elle reste à valider."""
    i = next(k for k, x in enumerate(br) if x is b)
    if bord and cote == 1 and t > b[0]:
        info["claude"]["debut"] = True
        poser_debut(br, limites, t, info)
        return "reunie"
    if bord and cote == 0 and t < b[1]:
        while i and br[i - 1][1] > t:
            br.pop(i - 1)
            limites.pop(i - 1)
            i -= 1
        b[0] = t
        info["claude"]["fusion"] = True
        limites[i][0] = info
        return "reunie"
    j = i + 1 if cote == 0 else i - 1
    if bord or not 0 <= j < len(br):
        return None
    v = br[j]
    if not (t >= b[1] and v[0] - 1.0 <= t < v[1] - 5.0 if cote == 0
            else t <= b[0] and v[0] + 5.0 < t <= v[1] + 1.0):
        return None
    if abs(v[cote] - t) >= 0.05:
        info["claude"]["avant"] = round(v[cote], 3)
        v[cote] = t
        limites[j][cote] = info
    for x in limites[i]:
        x["sans_limite"] = True
    return "voisine"


def debut_douteux(br, h):
    """Faut-il chercher le début du programme à partir de l'heure prévue h ? Oui sans
    pause au début du fichier, ou quand elle finit loin de cette heure."""
    if not br or br[0][0] > 0.05:
        return True
    return not (h - DEBUT_TOT <= br[0][1] <= h + DEBUT_TARD)


def ameliorer(breaks, limites, d, fps, cuts, total, video, tag, nom, minut=None, tard=None):
    """Soumet à Claude les limites douteuses ; renvoie les pauses (une limite déplacée
    seulement si Claude est sûr et que la pause reste cohérente). `limites` (infos de
    run_detection, niveaux déjà mesurés) est mis à jour en place. `tard(pauses)` : rangs des
    pauses à soumettre en dernier (limites_a_soumettre)."""
    import detect
    import matin
    groupe = detect.group_of(video) or ""
    ex = choisir_exemple(tag, groupe, nom)
    exemple = None              # chaîne jamais validée : questions posées sans exemple
    if ex is not None:
        with open(_dossier(ex + ".jpg"), "rb") as f:
            exemple = f.read()
    regle = {}
    try:                    # règle de validation choisie par l'usager (emissions.py)
        import emissions
        regle = emissions.regle_de(tag, groupe)
    except Exception:
        pass
    stats = matin.load_json(os.path.join(reglages.donnees("profils"), "confiance.json"), {})
    niveaux = [tuple(matin.niveau_limite(tag, x["origine"], stats)[0] for x in l) for l in limites]
    h = float(minut["pre"]) if minut else None     # heure prévue, en secondes dans le fichier
    cherche = h is not None and h + DEBUT_APRES > 30.0 and debut_douteux(breaks, h)
    choix = limites_a_soumettre(breaks, niveaux, total, tard(breaks) if tard else ())
    if not choix and not cherche:
        print(_jr("j.claude.rien_a_soumettre"))
        return breaks
    if choix:
        print(_jr("j.claude.debut", a=len(choix), b=ex) if ex is not None
              else _jr("j.claude.sans_exemple", a=len(choix)))
    try:
        sdk = _sdk()
    except Exception as e:
        print(_jr("j.claude.erreur", a=e))
        return breaks
    _priorite_basse()
    pres = np.asarray(detect.logo_presence(d), float)
    br = [list(b) for b in breaks]
    t_debut, n_dep = time.time(), 0

    def debut_programme():
        """Cherche le début du programme autour de l'heure prévue, puis un peu plus loin
        (programme reporté). -> (temps ou None, réponse, « en_cours » / « aucune » / « ok »)."""
        gen = regle.get("generique")
        texte = _j("claude.regle.generique_" + gen) if gen else ""
        prog = ((minut or {}).get("nom") or groupe or nom, detect.fmt(max(h, 0.0)).split(".")[0])

        def poser(pl, lts, programme=None):
            delai = max(1.0, min(QUESTION_MAX_S, DUREE_MAX_S - (time.time() - t_debut)))
            return asyncio.run(asyncio.wait_for(
                _demander(sdk, exemple, pl, "fin", lts, texte, False, programme), delai))
        zones = [(h - DEBUT_AVANT, h + DEBUT_APRES), (h + DEBUT_APRES, h + DEBUT_APRES + DEBUT_LOIN)]
        rep = {}
        for n, z in enumerate(zones):
            if min(z[1], total) - max(z[0], 0.0) < 30.0:
                continue
            fr, ts = frise(video, d, fps, 0.0, total, z)
            rep = poser(fr, "", prog)
            c = str(rep.get("choix", ""))
            if c == "aucune":
                continue
            if rep.get("certitude") != "sur":
                return None, rep, "aucune"
            if c == "en_cours" or (c == "1" and n == 0):
                return None, rep, "en_cours" if n == 0 else "aucune"
            if c.isdigit() and 1 <= int(c) <= len(ts):
                k, pas = int(c) - 1, ts[1] - ts[0]
                zone = candidates_zone(d, fps, cuts, "fin", ts[max(k - 1, 0)] - pas / 2, ts[k] + pas / 2)
                if not zone:
                    return None, rep, "aucune"
                planche, lettres, rangs_t = planche_question(video, d, fps, zone, "fin")
                rep = poser(planche, lettres)
                c = str(rep.get("choix", ""))
                if c in list(lettres) and rep.get("certitude") == "sur":
                    return rangs_t[lettres.index(c)], rep, "ok"
                return None, rep, "aucune"
        return None, rep, "aucune"

    def chercher_debut():
        """Début du programme d'après l'heure prévue ; True s'il a été trouvé."""
        nonlocal br, n_dep
        a_pause = bool(br) and br[0][0] <= 0.05
        t0 = br[0][1] if a_pause else 0.0
        print(_jr("j.claude.debut_horaire", a=detect.fmt(t0) if a_pause else _j("j.claude.sans_pause"),
                  b=f"{h:.0f}"))
        t_new, rep, etat = debut_programme()
        raison = str(rep.get("raison", ""))[:80]
        # Programme dès les premières secondes : rien à couper, sauf si le détecteur a mis
        # une pause au début (elle est alors ramenée à t_new).
        if t_new is None or (t_new < 5.0 and not a_pause):
            print(_jr("j.claude.debut_en_cours" if etat == "en_cours" or t_new is not None
                      else "j.claude.debut_introuvable", a=raison))
            return False
        if abs(t_new - t0) < 0.05:
            print(_jr("j.claude.confirmee", a=_j("claude.genre.fin"), b=detect.fmt(t0), c=raison))
            return True
        poser_debut(br, limites, t_new, {
            "origine": "claude", "niveau": detect.CONFIANCE["claude"],
            "claude": {"avant": round(t0, 3), "raison": raison, "debut": True}})
        n_dep += 1
        print(_jr("j.claude.debut_trouve", a=detect.fmt(t_new), b=raison))
        return True

    def arret(e):
        """Une erreur arrête les questions de cette détection (message au journal)."""
        if isinstance(e, asyncio.TimeoutError):
            print(_jr("j.claude.question_lente", a=QUESTION_MAX_S))
        else:
            print(_jr("j.claude.plus_de_credit" if isinstance(e, PlusDeCredit) else "j.claude.erreur",
                      a=str(e)[:160]))
    if cherche:
        try:
            trouve = chercher_debut()
        except Exception as e:
            arret(e)
            return [tuple(b) for b in br]
        # Pauses refaites : limites à soumettre recalculées, sans la limite déjà jugée.
        niveaux = [tuple(matin.niveau_limite(tag, x["origine"], stats)[0] for x in l) for l in limites]
        choix = limites_a_soumettre(br, niveaux, total, tard(br) if tard else ())
        choix = [x for x in choix if not (x[2] and x[1] == 1)]
    # Les pauses sont suivies elles-mêmes, pas par leur rang : il change quand on en réunit.
    jugees = set()                                      # (pause, côté) déjà réglés par une voisine
    for b, cote, bord in [(br[i], cote, bord) for i, cote, bord in choix]:
        i = next((k for k, x in enumerate(br) if x is b), None)
        if i is None or (id(b), cote) in jugees:
            continue
        reste = DUREE_MAX_S - (time.time() - t_debut)
        if reste < RESTE_MIN_S:
            print(_jr("j.claude.temps_depasse", a=DUREE_MAX_S))
            break
        genre = "debut" if cote == 0 else "fin"
        t0 = br[i][cote]
        delai = QUESTION_MAX_S
        try:
            # Dans le « try » : une planche impossible rend les pauses déjà corrigées
            # avec leurs limites (`limites` est modifié en place).
            cs = candidates(d, fps, cuts, pres, t0, genre, total)
            planche, lettres, rangs_t = planche_question(video, d, fps, cs, genre)
            # Bumpers : pauses intérieures seulement (pas de bumper avant ou après le
            # programme) ; générique d'ouverture : début du programme seulement.
            texte_regle = ""
            if not bord and regle.get("bumpers"):
                texte_regle = _j("claude.regle.bumpers_" + regle["bumpers"])
            elif bord and cote == 1 and regle.get("generique"):
                texte_regle = _j("claude.regle.generique_" + regle["generique"])
            # Délai par question (jamais au-delà du temps total) : une question qui ne
            # revient pas (réseau, service figé) ne doit pas bloquer la détection.
            delai = max(1.0, min(QUESTION_MAX_S, DUREE_MAX_S - (time.time() - t_debut)))
            def poser(pl, lts, large=False):
                nonlocal delai
                delai = max(1.0, min(QUESTION_MAX_S, DUREE_MAX_S - (time.time() - t_debut)))
                return asyncio.run(asyncio.wait_for(
                    _demander(sdk, exemple, pl, genre, lts, texte_regle, large), delai))
            rep = poser(planche, lettres)
            # Aucune candidate ne convient : la limite est ailleurs. Une frise de plusieurs
            # minutes situe le passage, puis une planche précise est faite à cet endroit.
            if str(rep.get("choix", "")) not in list(lettres) and \
                    DUREE_MAX_S - (time.time() - t_debut) > 3 * RESTE_MIN_S:
                print(_jr("j.claude.plus_large", a=_j("claude.genre." + genre), b=detect.fmt(t0),
                          c=str(rep.get("raison", ""))[:80]))
                if bord and cote == 1 and h is not None:      # début du programme : selon l'horaire
                    chercher_debut()
                    continue
                fr, ts = frise(video, d, fps, t0, total)
                large = poser(fr, "", True)
                try:
                    k = int(large.get("choix")) - 1
                except (TypeError, ValueError):
                    k = -1
                if 0 < k < len(ts):
                    pas = ts[1] - ts[0]
                    zone = candidates_zone(d, fps, cuts, genre, ts[k - 1] - pas / 2, ts[k] + pas / 2)
                    if zone:
                        planche, lettres, rangs_t = planche_question(video, d, fps, zone, genre)
                        rep = poser(planche, lettres)
        except asyncio.TimeoutError:
            print(_jr("j.claude.question_lente", a=int(round(delai))))
            break
        except PlusDeCredit as e:
            print(_jr("j.claude.plus_de_credit", a=str(e)[:160]))
            break
        except Exception as e:
            print(_jr("j.claude.erreur", a=str(e)[:160]))
            break
        c, sur, raison = str(rep.get("choix", "")), rep.get("certitude") == "sur", str(rep.get("raison", ""))[:80]
        t_new = rangs_t[lettres.index(c)] if c in list(lettres) else None
        if t_new is None or abs(t_new - t0) < 0.05:
            # Même position sans certitude : pas une confirmation (le .edl reste prudent).
            print(_jr("j.claude.aucune" if t_new is None else
                      "j.claude.confirmee" if sur else "j.claude.meme_hesitant",
                      a=_j("claude.genre." + genre), b=detect.fmt(t0), c=raison))
            if t_new is None:
                limites[i][cote]["aucune"] = True
            elif sur:
                limites[i][cote]["confirme"] = True
            continue
        if not sur:
            print(_jr("j.claude.hesitant", a=_j("claude.genre." + genre), b=detect.fmt(t0),
                      c=detect.fmt(t_new), d=raison))
            continue
        s, e = (t_new, br[i][1]) if cote == 0 else (br[i][0], t_new)
        avant = br[i - 1][1] if i > 0 else 0.0
        apres = br[i + 1][0] if i + 1 < len(br) else total
        # Une pause de moins de 5 s n'a de sens qu'au tout début du fichier (marge d'Emby
        # nulle : le programme commence presque aussitôt).
        if (e - s < 5.0 and not (bord and cote == 1 and e > s)) or s < avant or e > apres:
            fin0, n0 = b[1], len(br)
            autres = [x[cote] for x in br if x is not b]
            sens = reorganiser(br, limites, b, cote, bord, t_new, {
                "origine": "claude", "niveau": detect.CONFIANCE["claude"],
                "claude": {"avant": round(t0, 3), "raison": raison}})
            if sens is None:
                print(_jr("j.claude.incoherent", a=_j("claude.genre." + genre), b=detect.fmt(t0),
                          c=detect.fmt(t_new)))
                continue
            if sens == "reunie" or autres != [x[cote] for x in br if x is not b]:
                n_dep += 1
            if sens == "reunie":
                print(_jr("j.claude.reunie", a=_j("claude.genre." + genre), b=detect.fmt(t0),
                          c=detect.fmt(t_new), d=raison, e=n0 - len(br)))
            else:
                v = br[i + 1] if cote == 0 else br[i - 1]
                jugees |= {(id(v), cote), (id(b), 0), (id(b), 1)}
                print(_jr("j.claude.voisine", a=_j("claude.genre." + genre), b=detect.fmt(t0),
                          c=detect.fmt(fin0), d=detect.fmt(t_new), e=raison, f=detect.fmt(b[0])))
            continue
        br[i][cote] = t_new
        limites[i][cote] = {"origine": "claude", "niveau": detect.CONFIANCE["claude"],
                            "claude": {"avant": round(t0, 3), "raison": raison}}
        n_dep += 1
        print(_jr("j.claude.deplacee", a=_j("claude.genre." + genre), b=detect.fmt(t0),
                  c=detect.fmt(t_new), d=raison))
    # Aucune vraie limite aux deux bouts : pause suspecte (detect.suspectes_claude), hors du
    # .edl, gardée pour la validation. 45 enregistrements validés, 257 pauses : 2 pauses
    # dans ce cas, 2 fausses.
    for i, b in enumerate(br):
        if all([x.pop("aucune", False) for x in limites[i]]):
            for x in limites[i]:
                x["sans_limite"] = True
            print(_jr("j.claude.pause_douteuse", a=detect.fmt(b[0]), b=detect.fmt(b[1])))
    print(_jr("j.claude.fin", a=n_dep, b=f"{time.time() - t_debut:.0f}"))
    return [tuple(b) for b in br]


def appliquer_fiche(nom, breaks, limites):
    """Pour l'outil (qui refait la détection) : reprend les déplacements de Claude
    notés dans la fiche .pauses.json, là où la limite du détecteur est la même."""
    try:
        with open(reglages.donnees("fiches", nom + ".pauses.json"), encoding="utf-8") as f:
            fiche = json.load(f)
    except (OSError, ValueError):
        return breaks
    br = [list(b) for b in breaks]
    for p in fiche.get("pauses", []):
        for cote, cle in ((0, "debut"), (1, "fin")):
            li = (p.get("limites") or [None, None])[cote] or {}
            av = (li.get("claude") or {}).get("avant")
            if av is None:
                continue
            if (li.get("claude") or {}).get("debut"):       # début du programme refait
                a_pause = bool(br) and br[0][0] <= 0.05
                if abs((br[0][1] if a_pause else 0.0) - av) < 0.01:
                    poser_debut(br, limites if limites else [[None, None] for _ in br], p[cle], dict(li))
                continue
            for i, b in enumerate(br):
                if abs(b[cote] - av) < 0.01:
                    if li["claude"].get("fusion"):      # fin du programme : pauses réunies
                        reorganiser(br, limites if limites else [[None, None] for _ in br],
                                    b, 0, True, p[cle], dict(li, claude=dict(li["claude"])))
                        break
                    b[cote] = p[cle]
                    if limites and i < len(limites):
                        limites[i][cote] = dict(li)
    for p in fiche.get("pauses", []):                   # pauses jugées fausses aux deux bouts
        if all((x or {}).get("sans_limite") for x in p.get("limites") or [None]):
            for i, b in enumerate(br):
                if limites and i < len(limites) and abs(b[0] - p["debut"]) < 0.01 and abs(b[1] - p["fin"]) < 0.01:
                    for x in limites[i]:
                        x["sans_limite"] = True
    for p in fiche.get("pauses", []):                   # limites confirmées telles quelles
        for cote, cle in ((0, "debut"), (1, "fin")):
            if not ((p.get("limites") or [None, None])[cote] or {}).get("confirme"):
                continue
            for i, b in enumerate(br):
                if limites and i < len(limites) and limites[i][cote] and abs(b[cote] - p[cle]) < 0.01:
                    limites[i][cote]["confirme"] = True
    return [tuple(b) for b in br]


def main(argv):
    act = argv[0] if argv else ""
    if act in ("exemple", "exemples"):
        _priorite_basse()
    if act == "exemple" and len(argv) > 1:
        print(fabriquer_exemple(argv[1]) or "rien")
    elif act == "exemples":
        import glob
        for vp in sorted(glob.glob(reglages.donnees("verites", "*.VPrj"))):
            nom = os.path.basename(vp)[:-5]
            try:
                print(nom, "->", fabriquer_exemple(nom) or "rien", flush=True)
            except Exception as e:
                print(nom, "-> erreur", e, flush=True)
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
