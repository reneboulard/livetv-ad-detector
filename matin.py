r"""Bilan matinal du détecteur (période de test).

Lancé à la fin de « comskip_channel_history.py process », après la
validation des enregistrements dans VideoReDo. Pour chaque enregistrement
mesuré par l'étape 6 du post-traitement dont le .VPrj porte la signature
d'une sauvegarde VideoReDo :

  1. note le détecteur (avec le profil de chaîne ACTUEL, donc avant
     d'apprendre de ce fichier) et Comskip brut (.edl.comskip) contre la
     révision -> bilan.csv ;
  2. archive la révision dans verites\ (les dossiers sont supprimés après
     l'export, les mesures et la vérité restent ici) ;
  3. recalibre le profil de chaque chaîne concernée sur TOUTES ses
     révisions archivées, et ne garde un réglage que s'il améliore le
     résultat sur ces révisions.

Usage : python matin.py [--recalibrer-tout]
"""
import contextlib
import csv
import datetime
import io
import json
import os
import re
import shutil
import sys
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lib"))   # copie locale de numpy
import numpy as np  # noqa: E402
import detect  # noqa: E402
import reglages  # noqa: E402
from langues import j as _j, jr as _jr  # noqa: E402

MES = reglages.donnees("mesures")
VER = reglages.donnees("verites")
PROF = reglages.donnees("profils")
STATE = reglages.donnees("bilan_state.json")
BILAN = reglages.donnees("bilan.csv")
FPS = 29.97003
COLS = ["date", "fichier", "chaine", "outil", "rappel", "precision",
        "limites", "exactes", "a_1s", "ecart_median", "ecart_max",
        "manquees", "en_trop"]


def paddings():
    """Marges d'enregistrement d'Emby (livetv.xml), sinon 180 / 120 s."""
    p = reglages.emby_data("config", "livetv.xml")
    pre, post = 180.0, 120.0
    try:
        txt = open(p, encoding="utf-8").read()
        m = re.search(r"<PrePaddingSeconds>(\d+)<", txt)
        n = re.search(r"<PostPaddingSeconds>(\d+)<", txt)
        pre = float(m.group(1)) if m else pre
        post = float(n.group(1)) if n else post
    except OSError:
        pass
    return pre, post


def marges(meta, defaut=None):
    """Marges (avant, après) d'UN enregistrement : celles de sa minuterie
    d'Emby, rangées dans sa fiche par detect.py ou emby.py (clé « emby »),
    sinon les marges par défaut de livetv.xml. Elles varient beaucoup d'une
    minuterie à l'autre (60/60 pour les Téléjournaux, 180/300 pour la plupart
    des films et séries) : supposer 180/120 partout fausse les bords."""
    e = (meta or {}).get("emby") or {}
    try:
        return float(e["pre"]), float(e["post"])
    except (KeyError, TypeError, ValueError):
        return defaut or paddings()


def vrd_validated(vprj):
    """Projet validé : sauvegarde VideoReDo (<ProjectTime> à la racine ou
    <CutByteStart> dans un cut, même règle que comskip_channel_history), ou
    enregistrement par l'outil de validation (commentaire « ValidationOutil »
    en tête du fichier, voir outil\\edition.py)."""
    try:
        with open(vprj, encoding="utf-8", errors="replace") as f:
            if "<!-- ValidationOutil " in f.read(400):
                return True
        root = ET.parse(vprj).getroot()
    except (OSError, ET.ParseError):
        return False
    if root.find("ProjectTime") is not None:
        return True
    return any(c.tag.lower() == "cut" and c.find("CutByteStart") is not None
               for c in root.iter())


# Validations de l'outil quand l'option « vprj » est désactivée : même format
# XML, mais rangé avec les données du détecteur plutôt qu'à côté de la vidéo.
VALID = reglages.donnees("validations")


def projet_interne(nom):
    return os.path.join(VALID, nom + ".VPrj")


def projet_valide(nom, video):
    """Projet validé le plus récent : à côté de la vidéo ou interne."""
    cands = [os.path.splitext(video)[0] + ".VPrj"] if video else []
    cands.append(projet_interne(nom))
    bons = [p for p in cands if os.path.exists(p) and vrd_validated(p)]
    return max(bons, key=os.path.getmtime) if bons else None


def projet_a_ecrire(nom, video):
    """Où l'outil écrit la validation."""
    if reglages.get("vprj"):
        return os.path.splitext(video)[0] + ".VPrj"
    return projet_interne(nom)


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


def load_json(path, default):
    try:
        with open(path, encoding="utf-8-sig") as f:   # BOM de PowerShell 5
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, obj):
    with reglages.ecriture(path, encoding="utf-8") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)


def load_npz(name, meta):
    d = dict(np.load(os.path.join(MES, name + ".npz")))
    if "audio_offset" not in d and "audio_offset" in meta:
        d["audio_offset"] = meta["audio_offset"]
    return d


# ---------------------------------------------- révisions en mémoire
# Une révision (prepare) porte des résumés de quelques Ko qui suffisent à
# apprendre (délais, profils de transition, durées...) et, sous f["d"], les
# mesures complètes (environ 250 Mo une fois chargées pour 1 h à 59,94 i/s),
# qui ne servent qu'à NOTER cette révision. Les garder toutes faisait grossir
# le recalcul d'une chaîne sans limite (8,3 Go pour 32 révisions de CBFT le
# 2026-12-11). Elles sont donc chargées à la demande, et seules les
# REVISIONS_EN_MEMOIRE dernières utilisées restent en mémoire. Les calculs
# déjà faits sur elles (présence du logo, clés « _… ») sont gardés à part
# (quelques centaines de Ko) et remis au rechargement.
REVISIONS_EN_MEMOIRE = 1


class Revision(dict):
    """Révision préparée par prepare(). f["d"] charge les mesures au besoin
    (même interface qu'avant : rien à changer chez les appelants)."""

    _ouvertes = []                     # révisions dont les mesures sont chargées
    import threading as _th
    _verrou = _th.Lock()

    def __init__(self, meta, d=None, **kw):
        super().__init__(**kw)
        self._meta = meta
        self._caches = {}
        self._d = None
        if d is not None:
            self._garder(d)

    def __getitem__(self, cle):
        if cle == "d":
            return self.mesures()
        return dict.__getitem__(self, cle)

    def get(self, cle, defaut=None):
        if cle == "d":
            return self.mesures()
        return dict.get(self, cle, defaut)

    def mesures(self):
        with Revision._verrou:
            d = self._d
            if d is not None:
                Revision._ouvertes.remove(self)
                Revision._ouvertes.append(self)
                return d
        d = load_npz(self["name"], self._meta)
        d.update(self._caches)
        self._garder(d)
        return d

    def _garder(self, d):
        with Revision._verrou:
            self._d = d
            if self in Revision._ouvertes:
                Revision._ouvertes.remove(self)
            Revision._ouvertes.append(self)
            while len(Revision._ouvertes) > REVISIONS_EN_MEMOIRE:
                Revision._ouvertes.pop(0)._liberer()

    def _liberer(self):
        d = self._d
        if d is not None:
            self._caches = {k: v for k, v in d.items() if k.startswith("_")}
        self._d = None

    # une révision est égale à elle-même seulement (comme avant : `g is not f`)
    __eq__ = object.__eq__
    __hash__ = object.__hash__


def load_profile(tag):
    return load_json(os.path.join(PROF, tag + ".json"), None) if tag else None


def reperes_pour(tag, groupe, nom, fuite=False):
    """Repères qui servent à NOTER l'enregistrement `nom`.

    Un repère découpé dans cet enregistrement (reperes\\origines.json :
    « INDICATIF-nom » -> enregistrement d'origine) est écarté : le compter
    reviendrait à noter le détecteur sur sa propre réponse. La note dit
    ainsi ce qu'on obtient sur un enregistrement jamais vu. `fuite=True`
    garde tous les repères (comportement réel en production)."""
    reps = detect.load_reperes(tag, groupe)
    if fuite or not reps:
        return reps
    orig = load_json(os.path.join(detect.REPERES_DIR, "origines.json"), {})
    return [r for r in reps if orig.get(f"{tag}-{r['_nom']}") != nom]


def note(r):
    """Clé de classement d'un résultat [exactes, limites, manquées, en
    trop] : d'abord le moins de pauses manquées ou en trop (priorité de
    l'utilisateur), puis le plus de limites exactes."""
    return (-(r[2] + r[3]), r[0])


# ------------------------------------------------- confiance par limite
SEUIL_SUR = 90.0        # % de limites exactes pour le niveau « sûre »
SEUIL_PROBABLE = 70.0   # ... pour « probable » ; en dessous : « douteuse »
CONF_MIN = 8            # limites mesurées au minimum pour se fier au taux


def _conf_path():
    return os.path.join(PROF, "confiance.json")


def confiance_chaine(tag, files, pre, post):
    """Exactitude des limites de la chaîne selon leur origine (la règle qui
    les a posées : detect.CONFIANCE), mesurée sur ses révisions avec le
    profil en service et sans les repères découpés dans la révision notée.
    Écrit profils\\confiance.json : {chaîne: {origine: [exactes, total]}}."""
    st = {}
    for f in files:
        prof = next((p for p in (load_profile(n) for n in
                                 ([f"{tag} - {f['groupe']}"] if f["groupe"]
                                  else []) + [tag]) if p), None)
        infos = {}
        fps = detect.fps_of(f["d"])
        br, _, cuts, _ = quiet(
            detect.run_detection, f["d"], None, prof, None, None,
            f["pre"], f["post"],
            reperes=reperes_pour(tag, f["groupe"], f["name"]),
            grille=tag in detect.GRI_CHAINES, infos=infos,
            bumper=_bumper_en_service(f))
        for (s, e), (i_s, i_e) in zip(br, infos.get("limites", [])):
            hit = [r for r in f["ref"] if min(r[1], e) > max(r[0], s)]
            for t, i, r in ((s, i_s, hit[0][0] if hit else None),
                            (e, i_e, hit[-1][1] if hit else None)):
                if i["origine"] == "bord":
                    continue
                a = st.setdefault(i["origine"], [0, 0])
                a[0] += int(r is not None and (
                    abs(t - r) <= 0.1 or detect.same_black(r, t, cuts, fps)))
                a[1] += 1
    tout = load_json(_conf_path(), {})
    tout[tag] = st
    save_json(_conf_path(), tout)
    return st


def niveau_limite(tag, origine, stats=None):
    """Niveau de confiance d'une limite : (niveau, exactes, total).
    Taux mesuré sur la chaîne s'il porte sur au moins CONF_MIN limites,
    sinon sur toutes les chaînes, sinon niveau par défaut du détecteur."""
    if origine == "bord":
        return "bord", None, None
    if stats is None:
        stats = load_json(_conf_path(), {})
    ex, n = stats.get(tag, {}).get(origine, [0, 0])
    if n < CONF_MIN:
        vs = [v[origine] for v in stats.values() if origine in v]
        ex, n = sum(v[0] for v in vs), sum(v[1] for v in vs)
    if n < CONF_MIN:
        return detect.CONFIANCE.get(origine, "douteuse"), ex, n
    p = 100.0 * ex / n
    return ("sûre" if p >= SEUIL_SUR else
            "probable" if p >= SEUIL_PROBABLE else "douteuse"), ex, n


# ---------------------------------------------- bornes des pauses (chaîne)
BORNES_MIN = 5          # pauses intérieures validées au minimum


def bornes_calcul(files, pre, post):
    """Plus courte et plus longue pause, plus court segment de programme
    entre deux pauses, d'après les pauses validées de `files`.

    Les premières et dernières minutes du fichier ne comptent pas (précision
    de l'utilisateur) : l'enregistrement déborde exprès avant et après
    l'émission, celle-ci commence parfois en retard, et l'horloge de
    l'ordinateur n'est pas celle du diffuseur. Ce qu'on y trouve (fin de
    l'émission précédente, courte pause d'avant le film, début de la
    suivante) n'a pas la forme d'une pause normale. Zone écartée : la marge
    d'Emby plus detect.NEXT_SHOW (5 min), de chaque côté."""
    durs, segs = [], []
    for f in files:
        lo = f.get("pre", pre) + detect.NEXT_SHOW
        hi = f["total"] - f.get("post", post) - detect.NEXT_SHOW
        r = sorted(f["ref"])
        durs += [e - s for s, e in r if s >= lo and e <= hi]
        segs += [b[0] - a[1] for a, b in zip(r, r[1:])
                 if a[1] >= lo and b[0] <= hi]
    if len(durs) < BORNES_MIN or not segs:
        return None
    return {"pause_min": round(min(durs), 2), "segment_min": round(min(segs), 2),
            "pause_max": round(max(durs), 2), "pauses": len(durs)}


def bornes_chaine(tag, files, pre, post):
    """Bornes de temps de la chaîne (bornes_calcul), écrites dans
    profils\\bornes.json : {chaîne: {...}}. detect.pauses_suspectes s'en
    sert pour laisser hors du .edl les pauses invraisemblables."""
    b = bornes_calcul(files, pre, post)
    p = os.path.join(PROF, "bornes.json")
    tout = load_json(p, {})
    if b:
        tout[tag] = dict(b, date=datetime.date.today().isoformat())
    else:
        tout.pop(tag, None)
    os.makedirs(PROF, exist_ok=True)
    save_json(p, tout)
    return tout.get(tag)


def _nom_origine(o):
    """Origine d'une limite (identifiant français de detect.CONFIANCE) dans la
    langue du journal : clés « origine.* » de la page, sinon telle quelle."""
    import unicodedata
    cle = "origine." + re.sub(r"[^a-z0-9]+", "_", unicodedata.normalize("NFD", str(o)).encode(
        "ascii", "ignore").decode().lower())
    v = _j(cle)
    return o if v == cle else v


def _nom_niveau(n):
    v = _j("conf." + {"sûre": "sure"}.get(n, n))
    return n if v.startswith("conf.") else v


def _nom_profil(p):
    """Profil d'un groupe (valeur gardée en français : « chaîne » ou
    « émission (type) ») dans la langue du journal."""
    if p == "chaîne":
        return _j("j.matin.profil_groupe_chaine")
    m = re.fullmatch(r"émission \((.+)\)", str(p))
    return _j("j.matin.profil_groupe_emission", a=m.group(1)) if m else p


def fautes(r):
    """Texte court des pauses manquées / en trop d'un résultat."""
    return (" " + _j("j.matin.fautes", a=r[2], b=r[3]) if r[2] or r[3] else "")


# ------------------------------------------------------------------ bilan
def write_rows(rows):
    # Verrou : l'outil (validation) et progression.py peuvent écrire ensemble
    with reglages.verrou(os.path.join(os.path.dirname(BILAN), "recalcul", ".bilan"),
                         attendre=True):
        old = []
        if os.path.exists(BILAN):
            with open(BILAN, encoding="utf-8-sig", newline="") as f:
                old = list(csv.DictReader(f, delimiter=";"))
        done = {(r["fichier"], r["outil"]) for r in rows}
        old = [r for r in old if (r["fichier"], r["outil"]) not in done]
        with reglages.ecriture(BILAN, encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, COLS, delimiter=";")
            w.writeheader()
            for r in old + rows:
                w.writerow(r)


def sans_apprentissage(tag, d, ref, pre, post):
    """Note de la détection avec les règles générales seulement (ni profil, ni
    repère, ni empreinte, ni bumper appris), comme sur une installation neuve.
    Comparée à la note du détecteur : ce que les validations apportent
    (progression.py)."""
    br, _, cuts, total = quiet(
        detect.run_detection, d, None, detect.profil_defaut(), None, None,
        pre, post, reperes=[], grille=tag in detect.GRI_CHAINES)
    return detect.score(br, ref, total, cuts=cuts, fps=detect.fps_of(d))


def row(name, tag, outil, s):
    r = {"date": datetime.date.today().isoformat(), "fichier": name,
         "chaine": tag, "outil": outil}
    for k, v in s.items():
        r[k] = f"{v:.2f}" if isinstance(v, float) else v
    return r


def line(label, s):
    return f"    {label:<10} " + _j("j.matin.ligne_score", a=f"{s['exactes']:>2}", b=f"{s['limites']:<2}",
                                      c=f"{s['a_1s']:>2}", d=f"{s['ecart_median']:5.2f}",
                                      e=f"{s['ecart_max']:6.1f}", f=s["manquees"], g=s["en_trop"])


# ----------------------------------------------------------- calibration
KINDS = ("aucun", "délai", "délai+modèles", "durées")
PROFIL_CHAINE_MIN = 3    # révisions dépendant du profil de chaîne pour en décider
EMPREINTES_AUTO = True   # récolte des empreintes à chaque calibration
EPHEMERES = True         # bibliothèque des pubs déjà entendues (30 jours)


def build_durations(files):
    """Mode « durées » : durées de pause observées + fenêtres de recherche
    (avance du logo sur le début, retard du logo sur la fin)."""
    durs, leads, lags = [], [], []
    for f in files:
        total, pre, post = f["total"], f["pre"], f["post"]
        for rs, re_ in f["ref"]:
            # Seules les pauses qui vont jusqu'au bout du fichier sont
            # écartées (un enregistrement plus court que prévu place de
            # vraies pauses dans la marge de fin).
            if re_ > total - 1.0:
                continue
            run = [(a, b) for a, b in f["raw"] if min(b, re_) > max(a, rs)]
            if not run:
                continue
            lags.append(run[-1][1] - re_)
            if rs > pre:
                durs.append(re_ - rs)
                leads.append(rs - run[0][0])
    if not durs:
        return None
    durs.sort()
    groups = [[durs[0]]]
    for x in durs[1:]:
        if x - groups[-1][-1] <= 0.1:
            groups[-1].append(x)
        else:
            groups.append([x])
    return {"durees": [round(float(np.mean(g)), 3) for g in groups],
            # Marge large : l'avance du logo varie beaucoup d'une émission
            # à l'autre (CBFT : 0 à 29 s) ; plateau en validation croisée
            # dès +20 s.
            "fen_debut": float(min(max(max(leads, default=0) + 25, 10), 75)),
            "fen_fin": float(min(max(max(lags, default=0) + 5, 10), 90))}


def build(kind, files):
    """Profil d'un type donné, appris sur une liste de révisions."""
    if kind == "aucun":
        return None
    if kind == "durées":
        return build_durations(files)
    delays = [v for f in files for v in f["delays"]]
    if not delays:
        return None
    p = {"logo_delay": float(np.median(delays))}
    if kind == "délai+modèles":
        for k in ("start", "end"):
            ps = [x for f in files for x in f[k]]
            # Révisions de cadences différentes (29,97 et 59,94 i/s) :
            # modèles de longueurs différentes ; on garde la cadence la plus
            # fréquente (detect.py ignore un modèle d'une autre cadence).
            if ps:
                n = max(set(map(len, ps)), key=[len(x) for x in ps].count)
                ps = [x for x in ps if len(x) == n]
            if len(ps) < 2:
                return None
            m = np.median(np.array(ps), axis=0)
            m -= m.mean()
            p["tpl_" + k] = (m / np.linalg.norm(m)).tolist()
    return p


def prepare(items, pre, post):
    """Charge les révisions d'une chaîne et ce qu'il faut pour apprendre."""
    files = []
    defaut = (pre, post)
    for name, meta in items:
        d = load_npz(name, meta)
        ref = detect.read_vprj(os.path.join(VER, name + ".VPrj"))
        # marges réelles de CET enregistrement (minuterie d'Emby), sinon
        # celles par défaut
        pre, post = marges(meta, defaut)
        _, raw, _, total = quiet(detect.run_detection, d, None, None,
                                 None, 0.0, pre, post)
        f = Revision(meta, d, ref=ref, total=total, raw=raw,
                     pre=pre, post=post, name=name,
                     groupe=detect.group_of(meta.get("video", "")),
                     tag=meta.get("channel", ""),
                     delays=detect.calibrate_delay(raw, ref, total),
                     start=[], end=[])
        for s, e in ref:
            for k, t in (("start", s), ("end", e)):
                if pre < t < total - post:
                    p = detect.diff_profile(d, detect.fps_of(d), t)
                    if p is not None:
                        f[k].append(p)
        files.append(f)
    return files


def evaluate(targets, pool, pre, post, cross=True, les_deux=False):
    """Note chaque type de profil sur `targets`, chaque révision étant notée
    avec un profil appris sur `pool` privé d'elle (validation croisée) et
    SANS les repères découpés dans cette révision (voir reperes_pour).
    Renvoie {type: [exactes, limites, manquées, en trop]} ; un type
    impossible à apprendre pour une révision n'est pas compté pour elle.
    `les_deux=True` : renvoie aussi le même tableau AVEC tous les repères
    (ce que fait la production sur des enregistrements déjà connus : sert
    à vérifier qu'un changement ne fait rien reculer)."""
    res = {k: [0, 0, 0, 0] for k in KINDS}
    avec = {k: [0, 0, 0, 0] for k in KINDS}
    notes = []        # (révision, type, profil, [(compteur, repères, note)])
    cas = {}          # (révision, type) -> détection sans la règle du bumper
    for f in targets:
        train = [g for g in pool if g is not f] if cross else pool
        if not train:
            continue
        tous = detect.load_reperes(f["tag"], f["groupe"])
        sans = reperes_pour(f["tag"], f["groupe"], f["name"])
        jeux = [(res, sans)]
        if les_deux:
            jeux.append((avec, tous))
        for k in KINDS:
            p = build(k, train)
            if k != "aucun" and p is None:
                continue
            s, faits = None, []
            for acc, reps in jeux:
                if s is None or len(reps) != len(sans):
                    inf = {}
                    br, _, cuts, _ = quiet(
                        detect.run_detection, f["d"], None, p, None, None,
                        f["pre"], f["post"], reperes=reps,
                        grille=f["tag"] in detect.GRI_CHAINES, infos=inf)
                    s = detect.score(br, f["ref"], f["total"], cuts=cuts,
                                     fps=detect.fps_of(f["d"]))
                    if acc is res and bumper_admis(f):
                        cas[(id(f), k)] = _cas_bumper(f, br, inf, cuts)
                faits.append((acc, reps, s))
            notes.append((f, k, p, faits))
    # Bumper de durée fixe (detect.bumper_apprendre) : appris, pour chaque
    # révision, sur les AUTRES épisodes de son émission (même type de profil,
    # sans repères tirés d'eux), comme en production sur un épisode jamais vu.
    for f, k, p, faits in notes:
        if (id(f), k) not in cas:
            continue
        autres = [cas[(id(g), k)] for g in targets
                  if g is not f and g["groupe"] == f["groupe"] and (id(g), k) in cas]
        b = detect.bumper_apprendre(autres) if autres else None
        if not b:
            continue
        for i, (acc, reps, _) in enumerate(faits):
            br, _, cuts, _ = quiet(
                detect.run_detection, f["d"], None, p, None, None,
                f["pre"], f["post"], reperes=reps,
                grille=f["tag"] in detect.GRI_CHAINES, bumper=b)
            faits[i] = (acc, reps, detect.score(br, f["ref"], f["total"], cuts=cuts,
                                                fps=detect.fps_of(f["d"])))
    for f, k, p, faits in notes:
        for acc, reps, s in faits:
            acc[k][0] += s["exactes"]
            acc[k][1] += s["limites"]
            acc[k][2] += s["manquees"]
            acc[k][3] += s["en_trop"]
    return (res, avec) if les_deux else res


def _bumper_en_service(f, tag=None, groupe=None, meta=None):
    """Bumper fixe du gabarit de l'émission (celui que la production utilise)."""
    try:
        import emissions
        if f is not None:
            tag, groupe, meta = f["tag"], f["groupe"], getattr(f, "_meta", None)
        return emissions.bumper_pour(tag, groupe, meta)
    except Exception:
        return None


def bumper_admis(f):
    """Révision d'une émission régulière, hors épisode spécial : seule une
    telle émission peut avoir un bumper de durée fixe."""
    g = f["groupe"]
    meta = getattr(f, "_meta", None) or {}
    if not g or g == "films" or meta.get("special"):
        return False
    try:
        import emissions
        return emissions.format_de(f["tag"], g, meta)[0] == emissions.REGULIERE
    except Exception:
        return False


def _cas_bumper(f, br, inf, cuts):
    return {"br": br, "src": inf.get("src", {}), "ref": f["ref"], "f": f,
            "fps": detect.fps_of(f["d"]), "total": f["total"], "cuts": cuts}


def bumper_emissions(tag, files):
    """Apprend le bumper fixe de chaque émission régulière de la chaîne, sur
    tous ses épisodes validés, avec le profil qui sert (émission, sinon
    chaîne) et sans les repères tirés de chaque épisode ; le range dans le
    gabarit de l'émission. Rend les lignes du journal."""
    import emissions
    lignes = []
    for g in sorted({f["groupe"] for f in files if bumper_admis(f)}):
        prof = load_profile(f"{tag} - {g}") or load_profile(tag)
        cas = []
        for f in files:
            if f["groupe"] != g or not bumper_admis(f):
                continue
            inf = {}
            br, _, cuts, _ = quiet(
                detect.run_detection, f["d"], None, prof, None, None,
                f["pre"], f["post"], reperes=reperes_pour(tag, g, f["name"]),
                grille=tag in detect.GRI_CHAINES, infos=inf)
            cas.append(_cas_bumper(f, br, inf, cuts))
        b = detect.bumper_apprendre(cas)
        emissions.noter_bumper(tag, g, b)
        if b:
            lignes.append("    " + _j("j.matin.bumper_fixe", a=g, b=", ".join(
                _j("j.matin.bumper_debut" if c == "debut" else "j.matin.bumper_fin", a=f"{v:.2f}")
                for c, v in b.items()), c=len(cas)))
    return lignes


def save_profile(name, kind, files, ex, lim, methode, extra=None):
    prof = build(kind, files) or {}
    prof.update({"choix": kind, "n_fichiers": len(files),
                 "methode": methode, "perf_exactes": ex,
                 "perf_limites": lim,
                 "date": datetime.date.today().isoformat()})
    prof.update(extra or {})
    os.makedirs(PROF, exist_ok=True)
    save_json(os.path.join(PROF, name + ".json"), prof)
    return prof


def calibrate(tag, items, pre, post):
    """Profil de la chaîne, puis profils d'émission (ou « films »).

    Chaîne : le type de profil est choisi en validation croisée (chaque
    révision notée avec un profil appris sur les AUTRES) ; avec une seule
    révision, sur elle-même (optimiste).
    Émission : à partir de 2 révisions, on compare, sur les révisions de
    l'émission, un profil appris sur l'émission seule et un profil appris
    sur toute la chaîne (toujours sans la révision notée). Le profil
    d'émission n'est gardé que s'il fait strictement mieux ; sinon
    l'émission utilise le profil de la chaîne. Un type plus simple
    l'emporte en cas d'égalité."""
    lines = []
    # Empreintes automatiques (empreintes.py) : refaites d'abord, à partir
    # des révisions de la chaîne, pour que les profils soient choisis avec.
    if EMPREINTES_AUTO:
        try:
            import empreintes
            empreintes.recolter(tag, journal=lines.append)
        except Exception as ex:           # ne bloque jamais la calibration
            lines.append("  " + _j("j.matin.empreintes_recolte_impossible", a=tag, b=ex))
    # Pubs déjà entendues (ephemeres.py) : le son des pauses validées, gardé
    # 30 jours, mis d'accord avec les révisions actives de toutes les chaînes.
    if EPHEMERES:
        try:
            import ephemeres
            lines.append(ephemeres.synchroniser())
        except Exception as ex:
            lines.append("  " + _j("j.matin.pubs_deja_entendues_mise", a=ex))
    files = prepare(items, pre, post)
    # Bornes de temps des pauses de la chaîne (pauses suspectes, .edl)
    b = bornes_chaine(tag, files, pre, post)
    lines.append("  " + (_j("j.matin.bornes", a=tag, b=f"{b['pause_min']:.0f}", c=f"{b['segment_min']:.0f}",
                            d=b["pauses"]) if b else _j("j.matin.bornes_insuffisantes", a=tag)))
    # Gabarits des émissions régulières (emissions.py : pauses suspectes)
    try:
        import emissions
        lines += emissions.gabarits_chaine(tag, files, dict(items))
    except Exception as ex:               # ne bloque jamais la calibration
        lines.append("  " + _j("j.matin.gabarits_emissions_calcul_impossible", a=tag, b=ex))

    cross = len(files) >= 2
    # Notes par émission : profil de chaîne (chaque type, appris sur toute
    # la chaîne) et, à partir de 2 révisions, profil d'émission.
    groups = sorted({f["groupe"] for f in files if f["groupe"]})
    r_cs, r_gs = {}, {}
    for g in groups:
        gf = [f for f in files if f["groupe"] == g]
        r_cs[g] = evaluate(gf, files, pre, post, cross)
        if len(gf) >= 2:
            r_gs[g] = evaluate(gf, gf, pre, post)
    sans = [f for f in files if not f["groupe"]]
    r_sans = evaluate(sans, files, pre, post, cross) if sans else None
    res = {k: [sum(r_cs[g][k][i] for g in groups)
               + (r_sans[k][i] if r_sans else 0) for i in range(4)]
           for k in KINDS}
    valid = [k for k in KINDS if res[k][1] > 0 or k == "aucun"]

    def g_own(g):
        vg = [k for k in KINDS if r_gs[g][k][1] > 0 or k == "aucun"]
        kk = max(vg, key=lambda k: (note(r_gs[g][k]), -KINDS.index(k)))
        return kk, r_gs[g][kk]

    def effectif(k):
        """Résultat réellement obtenu si la chaîne prend le type k : une
        émission à profil propre ne dépend pas du type de chaîne. Ainsi,
        les émissions souvent révisées (Téléjournaux) n'imposent pas leur
        type aux émissions qui n'ont que le profil de chaîne."""
        t = list(r_sans[k]) if r_sans else [0, 0, 0, 0]
        for g in groups:
            c = r_cs[g][k]
            if g in r_gs and note(g_own(g)[1]) > note(c):
                c = g_own(g)[1]
            t = [a + b for a, b in zip(t, c)]
        return t

    best = max(valid, key=lambda k: (note(effectif(k)), note(res[k]),
                                     -KINDS.index(k)))
    # Minimum de révisions (décision de l'utilisateur, 2026-12-07) : le
    # choix ci-dessus ne repose que sur les émissions qui dépendent du
    # profil de chaîne. S'il en reste moins de PROFIL_CHAINE_MIN révisions
    # (TVA : 2 épisodes de séries, les films ayant leur propre profil), un
    # épisode atypique déciderait pour toute la chaîne, donc pour chaque
    # émission nouvelle : le type est alors choisi sur TOUTES les révisions.
    dep = len(sans) + sum(
        len([f for f in files if f["groupe"] == g]) for g in groups
        if not (g in r_gs and note(g_own(g)[1]) > note(r_cs[g][best])))
    if dep < PROFIL_CHAINE_MIN:
        large = max(valid, key=lambda k: (note(res[k]), -KINDS.index(k)))
        if large != best:
            lines.append("  " + _j("j.matin.profil_seulement_revision_dependent", a=tag, b=dep, c=PROFIL_CHAINE_MIN, d=large, e=best))
            best = large
    methode = ("validation croisée, sans les repères tirés de la révision "
               "notée" if cross else "sur la seule révision (optimiste)")
    prof = save_profile(tag, best, files, res[best][0], res[best][1],
                        methode, {"perf_manquees": res[best][2],
                                  "perf_en_trop": res[best][3]})
    detail = ", ".join(f"{k} {res[k][0]}/{res[k][1]}{fautes(res[k])}"
                       for k in valid)
    lines.append("  " + _j("j.matin.profil_chaine", a=tag, b=len(files), c=best)
                 + (_j("j.matin.profil_delai", a=f"{prof['logo_delay']:.1f}")
                    if "logo_delay" in prof else "")
                 + _j("j.matin.profil_methode", a=_j("j.matin.methode_croisee" if cross else "j.matin.methode_seule"),
                      b=detail))

    eff = {}       # performance effective par émission (ce qui sert)
    for g in groups:
        gf = [f for f in files if f["groupe"] == g]
        path = os.path.join(PROF, f"{tag} - {g}.json")
        # Référence : le profil de chaîne tel qu'il sera utilisé (type
        # `best`), appris sans la révision notée.
        c = r_cs[g][best]
        c_ex, lim = c[0], c[1]
        eff[g] = {"n": len(gf), "profil": "chaîne", "ex": c_ex, "lim": lim,
                  "manq": c[2], "trop": c[3]}
        if len(gf) < 2:
            if os.path.exists(path):
                os.remove(path)
            lines.append("    " + _j("j.matin.revision_profil_chaine_2", a=g, b=len(gf), c=c_ex, d=lim, e=fautes(c)))
            continue
        r_g = r_gs[g]
        kind = g_own(g)[0]
        o = r_g[kind]
        ex = o[0]
        # Gardé seulement s'il fait strictement mieux : moins de pauses
        # manquées ou en trop, ou autant et plus de limites exactes.
        if note(o) > note(c):
            save_profile(f"{tag} - {g}", kind, gf, ex, o[1],
                         methode, {"groupe": g, "perf_manquees": o[2],
                                   "perf_en_trop": o[3]})
            eff[g] = {"n": len(gf), "profil": f"émission ({kind})",
                      "ex": ex, "lim": o[1], "manq": o[2], "trop": o[3]}
            lines.append("    " + _j("j.matin.revisions_profil_emission_contre", a=g, b=len(gf), c=kind, d=ex, e=o[1], f=fautes(o), g=c_ex, h=lim, i=fautes(c)))
        else:
            if os.path.exists(path):
                os.remove(path)
            lines.append("    " + _j("j.matin.revisions_profil_chaine_profil", a=g, b=len(gf), c=c_ex, d=lim, e=fautes(c), f=kind, g=ex, h=o[1], i=fautes(o)))
    prof["groupes"] = eff
    prof["eff_exactes"] = sum(v["ex"] for v in eff.values())
    prof["eff_limites"] = sum(v["lim"] for v in eff.values())
    prof["eff_manquees"] = sum(v["manq"] for v in eff.values())
    prof["eff_en_trop"] = sum(v["trop"] for v in eff.values())
    save_json(os.path.join(PROF, tag + ".json"), prof)
    # Bumper de durée fixe des émissions régulières (gabarit, detect.py)
    try:
        lines += bumper_emissions(tag, files)
    except Exception as ex:               # ne bloque jamais la calibration
        lines.append("  " + _j("j.matin.bumpers_fixes_calcul_impossible", a=tag, b=ex))
    # Confiance par limite : exactitude de chaque origine avec ces profils
    if hasattr(detect, "CONFIANCE"):
        st = confiance_chaine(tag, files, pre, post)
        lines.append("    " + _j("j.matin.confiance_limites_exactes_par", a=", ".join(
            f"{_nom_origine(o)} {a}/{n} ({_nom_niveau(niveau_limite(tag, o)[0])})"
            for o, (a, n) in sorted(st.items()))))
    return "\n".join(lines)


def renoter_comskip(metas, pre, post):
    """Recalcule les notes de Comskip de toutes les révisions archivées
    (après un changement de règle de notation). Le .edl.comskip est pris
    dans l'archive, sinon à côté de la vidéo (et archivé au passage)."""
    rows = []
    for name, meta in metas.items():
        if not meta.get("verite"):
            continue
        arch = os.path.join(VER, name + ".edl.comskip")
        video = meta.get("video", "")
        src = video[:-3] + ".edl.comskip"
        if not os.path.exists(arch) and os.path.exists(src):
            shutil.copy2(src, arch)
        if not os.path.exists(arch):
            continue
        d = load_npz(name, meta)
        fps = detect.fps_of(d)
        cuts = quiet(detect.find_cuts, d, fps,
                     float(d.get("audio_offset", 0.0)))
        total = len(d["mean"]) / fps
        ref = detect.read_vprj(os.path.join(VER, name + ".VPrj"))
        s = detect.score(detect.read_edl(arch), ref, total, cuts=cuts,
                         fps=fps)
        rows.append(row(name, meta.get("channel", ""), "comskip", s))
    if rows:
        write_rows(rows)
        print("\n  " + _j("j.matin.notes_comskip_recalculees_pour", a=len(rows)))


# ------------------------------------------------------------------ main
def main():
    pre, post = paddings()
    os.makedirs(VER, exist_ok=True)
    state = load_json(STATE, {})
    metas = {}
    for fn in os.listdir(MES):
        if fn.endswith(".json"):
            metas[fn[:-5]] = load_json(os.path.join(MES, fn), {})

    print("=" * 70)
    print(_j("j.matin.bilan_detecteur_periode_test"))
    rows, touched = [], set()
    for name, meta in sorted(metas.items()):
        video = meta.get("video", "")
        base = video[:-3] if video.lower().endswith(".ts") else video
        vprj = projet_valide(name, video)
        if not vprj:
            continue
        mt = os.path.getmtime(vprj)
        if state.get(name) == mt:
            continue
        if not os.path.exists(os.path.join(MES, name + ".npz")):
            continue
        tag = meta.get("channel", "")
        d = load_npz(name, meta)
        ref = detect.read_vprj(vprj)
        # Même choix qu'en production : profil d'émission, sinon chaîne
        prof = next((p for p in (load_profile(n) for n in
                                 detect.profile_names(tag, video)) if p),
                    None) or detect.profil_defaut()
        # (une révision corrigée et renotée ne profite pas des repères
        # découpés en elle : la note reste celle d'une première vue)
        m_pre, m_post = marges(meta, (pre, post))
        br, _, cuts, total = quiet(detect.run_detection, d, None, prof,
                                   None, None, m_pre, m_post,
                                   reperes=reperes_pour(tag, detect.group_of(video), name),
                                   grille=tag in detect.GRI_CHAINES,
                                   bumper=_bumper_en_service(None, tag, detect.group_of(video), meta))
        fps = detect.fps_of(d)
        s_det = detect.score(br, ref, total, cuts=cuts, fps=fps)
        print("\n  " + _j("j.matin.coupures_validees", a=name, b=tag, c=len(ref)))
        print(line(_j("j.matin.detecteur"), s_det))
        rows.append(row(name, tag, "detecteur", s_det))
        rows.append(row(name, tag, "sans",
                        sans_apprentissage(tag, d, ref, m_pre, m_post)))
        cs = base + ".edl.comskip"
        if os.path.exists(cs):
            s_com = detect.score(detect.read_edl(cs), ref, total, cuts=cuts,
                                 fps=fps)
            print(line("Comskip", s_com))
            rows.append(row(name, tag, "comskip", s_com))
            shutil.copy2(cs, os.path.join(VER, name + ".edl.comskip"))
        shutil.copy2(vprj, os.path.join(VER, name + ".VPrj"))
        meta["verite"] = True
        save_json(os.path.join(MES, name + ".json"), meta)
        state[name] = mt
        touched.add(tag)

    if not rows:
        print("\n  " + _j("j.matin.aucun_nouvel_enregistrement_valide"))
    write_rows(rows) if rows else None
    save_json(STATE, state)

    if "--recalibrer-tout" in sys.argv:
        touched |= {m.get("channel", "") for m in metas.values()
                    if m.get("verite")}
        renoter_comskip(metas, pre, post)
    import time
    import recalcul                    # un seul recalcul à la fois (outil compris)
    with recalcul.verrou_calcul(attendre=True):
        for tag in sorted(t for t in touched if t):
            items = [(n, m) for n, m in metas.items()
                     if m.get("channel") == tag and m.get("verite")
                     and os.path.exists(os.path.join(VER, n + ".VPrj"))]
            debut = time.time()
            print("\n" + calibrate(tag, items, pre, post))
            recalcul.fait(tag, debut)

    tableau(metas)
    print("=" * 70)


MIN_REVISIONS = 3      # révisions par chaîne avant de juger un profil
SEUIL_PRET = 90.0      # % de limites exactes à la première vue
N_VUES = 10            # « première vue » : les N derniers enregistrements


def premiere_vue(allr, tag, outil="detecteur", n=N_VUES):
    """Résultat réel sur les n derniers enregistrements de la chaîne, tel
    que noté le jour de leur validation, AVANT tout apprentissage sur eux
    (bilan.csv). C'est ce que l'utilisateur a vraiment eu à corriger.
    Renvoie [exactes, limites, manquées, en trop, nombre de fichiers]."""
    # Les n derniers d'après la date de la note du détecteur (tri stable) ;
    # Comskip est compté sur les mêmes enregistrements.
    rs = [r for r in allr if r["chaine"] == tag and r["outil"] == "detecteur"]
    rs = sorted(rs, key=lambda r: r["date"])[-n:]
    if outil != "detecteur":
        noms = {r["fichier"] for r in rs}
        rs = [r for r in allr if r["chaine"] == tag and r["outil"] == outil
              and r["fichier"] in noms]
    return [sum(int(r[k]) for r in rs)
            for k in ("exactes", "limites", "manquees", "en_trop")] + [len(rs)]


def tableau(metas):
    """État des profils : où en est chaque chaîne, et quoi faire."""
    allr = []
    if os.path.exists(BILAN):
        with open(BILAN, encoding="utf-8-sig", newline="") as f:
            allr = list(csv.DictReader(f, delimiter=";"))

    def aff(r):
        if not r[1]:
            return None, "-"
        p = 100.0 * r[0] / r[1]
        return p, f"{p:.0f} % ({r[0]}/{r[1]}) {r[2]}m {r[3]}t"

    tags = sorted({m.get("channel", "") for m in metas.values()} - {""})
    print("\n  " + _j("j.matin.etat_profils_limites_pause"))
    print(f"    {_j('j.matin.col_chaine'):<7}{_j('j.matin.col_revisions'):>7}{_j('j.matin.col_attente'):>9}  "
          f"{_j('j.matin.col_premiere_vue'):<24}{_j('j.matin.col_estimation'):<24}{'Comskip¹':<24}{_j('j.matin.col_etat')}")
    for tag in tags:
        ms = {n: m for n, m in metas.items() if m.get("channel") == tag}
        nver = sum(1 for m in ms.values() if m.get("verite"))
        att = sum(1 for m in ms.values() if not m.get("verite")
                  and os.path.exists(m.get("video", "")))
        prof = load_profile(tag) or {}
        est = [prof.get("eff_exactes", prof.get("perf_exactes")) or 0,
               prof.get("eff_limites", prof.get("perf_limites")) or 0,
               prof.get("eff_manquees", prof.get("perf_manquees", 0)),
               prof.get("eff_en_trop", prof.get("perf_en_trop", 0))]
        pv = premiere_vue(allr, tag)
        dp, det = aff(pv)
        cp, com = aff(premiere_vue(allr, tag, "comskip"))
        if nver == 0:
            etat = _j("j.matin.etat_a_valider")
        elif nver < MIN_REVISIONS:
            etat = _j("j.matin.etat_apprentissage", a=MIN_REVISIONS - nver)
        elif dp is None:
            etat = "-"
        elif pv[2] or pv[3]:
            etat = _j("j.matin.etat_pauses", a=pv[2], b=pv[3], c=pv[4])
        elif dp < SEUIL_PRET:
            etat = _j("j.matin.etat_limites", a=f"{SEUIL_PRET:.0f}")
        elif cp is not None and dp < cp:
            etat = _j("j.matin.etat_comskip")
        else:
            etat = _j("j.matin.etat_pret")
        print(f"    {tag:<7}{nver:>7}{att:>9}  {det:<24}{aff(est)[1]:<24}"
              f"{com:<24}{etat}")
        for g, v in sorted(prof.get("groupes", {}).items()):
            gp = f"{100 * v['ex'] / v['lim']:.0f} %" if v["lim"] else "-"
            fa = (f" {v.get('manq', 0)}m {v.get('trop', 0)}t"
                  if v.get("manq") or v.get("trop") else "")
            print("      " + _j("j.matin.rev_profil", a=f"{g[:34]:<34}", b=f"{v['n']:>2}", c=f"{gp:>5}", d=v['ex'], e=v['lim'], f=fa, g=_nom_profil(v["profil"])))
    print("    " + _j("j.matin.1re_vue_resultat_reel", a=N_VUES))


if __name__ == "__main__":
    main()
