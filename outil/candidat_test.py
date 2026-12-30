"""Test automatique d'un candidat repère (bouton « Tester » d'une marque),
sans l'assistant Claude.

Les étapes sont celles de l'assistant (assistant_outils.py), faites à la suite
dans un processus détaché (fermer la page n'arrête pas le test) :

1. vérifier la marque et la règle de l'émission : un bumper ne devient un
   repère de pause que si l'usager le met « dans la pause » (emissions.py) ;
   un générique ou un identifiant borne le programme (pas de rôle) ;
2. copie de travail du code et des repères (tests_candidats\\copie), puis
   mesure du clip (measure.py) ;
3. recherche dans les enregistrements validés de la chaîne, par le son puis
   par l'image : où le clip revient (limites validées) et où il serait faux ;
   réglages choisis par des règles (son s'il ne se trompe nulle part ; sinon
   image avec un seuil au-dessus du meilleur faux résultat ; émission si on ne
   le retrouve que dans une émission) ; arrêt expliqué quand rien n'est sûr
   (nulle part ailleurs, image fixe, ambigu, doublon d'un repère installé) ;
4. validation croisée, code en service contre copie avec le repère ;
5. pour un générique ou un identifiant : écart du début (ou de la fin) du
   programme, avant et après, dans les enregistrements où il revient.

Le résultat est dans tests_candidats\\etat.json, lu par l'outil. « Installer »
copie le repère testé dans reperes\\ (sauvegarde si un fichier existe), sans
recalibrage : la détection le lit au prochain enregistrement.

Usage interne : python outil\\candidat_test.py tester
"""
import datetime
import glob
import json
import os
import shutil
import subprocess
import sys
import time
import unicodedata

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ICI)
import assistant_outils as ao  # noqa: E402  (chemins, numpy, lecture de cv.py)
import reglages  # noqa: E402

DOSSIER = reglages.donnees_outil("tests_candidats")
COPIE = os.path.join(DOSSIER, "copie")
ETAT = os.path.join(DOSSIER, "etat.json")
TYPES = ("bumper", "generique", "identifiant")
SEUIL_IMAGE_MIN = 0.98      # seuil d'image par défaut du détecteur
ECART_MAX = 15.0            # écart moyen de luminance toléré (même niveau)
MARGE_SEUIL = 0.002         # seuil d'image au-dessus du meilleur faux résultat
FIXE_MAX = 0.05             # variation de luminosité (écart-type) d'une image fixe
TOL_BUMPER = 0.5            # s : durée du clip et bumper appris de l'émission
TOL_PAUSE = 0.5             # s : clip sur une limite de pause
TOL_PROGRAMME = 2.0         # s : clip au début ou à la fin du programme


# ------------------------------------------------------------------ état
def etat():
    try:
        with open(ETAT, encoding="utf-8") as f:
            e = json.load(f)
    except (OSError, ValueError):
        return {"etat": "aucun"}
    if e.get("etat") in ("attente", "en cours"):
        with reglages.verrou(os.path.join(DOSSIER, ".traitement")) as libre:
            if libre and time.time() - e.get("debut", 0) > 60:   # processus disparu
                e.update(etat="echec", echec="interrompu")
    return e


def _ecrire(e):
    os.makedirs(DOSSIER, exist_ok=True)
    with reglages.ecriture(ETAT, encoding="utf-8") as f:
        json.dump(e, f, ensure_ascii=False, indent=1)


def _marque(nom, ident):
    for a in glob.glob(os.path.join(ao.ANNOT, "*.json")):
        try:
            with open(a, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            continue
        if d.get("nom") == nom:
            for m in d.get("marques", []):
                if m.get("id") == ident:
                    return m
    return None


def demarrer(nom, ident):
    """Route POST /api/candidat/tester : vérifie la marque et lance le test."""
    e = etat()
    if e.get("etat") in ("attente", "en cours"):
        raise RuntimeError("un test de candidat est déjà en cours")
    m = _marque(nom, ident)
    if not m:
        raise ValueError("marque introuvable")
    if m.get("type") not in TYPES or not m.get("fichier") or not os.path.isfile(m["fichier"]):
        raise ValueError("cette marque n'a pas de clip à tester")
    _ecrire({"etat": "attente", "nom": nom, "id": ident, "type": m["type"],
             "debut": time.time(), "etape": "attente"})
    options = {"start_new_session": True} if os.name != "nt" else \
        {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
    with open(os.path.join(DOSSIER, "journal.txt"), "a", encoding="utf-8") as f:
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "tester"],
                         stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                         env=dict(os.environ, PYTHONIOENCODING="utf-8"), close_fds=True, **options)
    return etat()


# ------------------------------------------------------------------ recherche
def _slug(texte):
    t = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode().lower()
    t = "".join(c for c in t if c.isalnum())
    return t[:28] or "clip"


def _nom_repere(tag, typ, base):
    nom = f"{tag}-{typ}-{_slug(base)}"
    n, k = nom, 2
    while glob.glob(os.path.join(ao.REP, n + ".*")) or glob.glob(os.path.join(ao.REP, "desactives", n + ".*")):
        n, k = f"{nom}-{k}", k + 1
    return n


def _pics(r, seuil, sep):
    out, r = [], r.copy()
    while len(r):
        i = int(r.argmax())
        if r[i] < seuil:
            break
        out.append((i, float(r[i])))
        r[max(0, i - sep):i + sep] = -2
    return out


def _place(t0, t1, ref, total, role, pre):
    """Où tombe le clip [t0, t1] par rapport aux pauses validées :
    « bord » (là où le repère doit agir), « pause » (dans une pause, sans
    effet), « sans effet » (hors de la zone où le repère est cherché) ou
    « faux » (dans le programme, là où il déplacerait une limite)."""
    if role == "pauses":
        for s, e in ref:
            if (s > 1.0 and abs(t0 - s) <= TOL_PAUSE) or (e < total - 1.0 and abs(t1 - e) <= TOL_PAUSE):
                return "bord"
        if any(t0 >= s - TOL_PAUSE and t1 <= e + TOL_PAUSE for s, e in ref):
            return "pause"
        return "faux"
    debut = ref[0][1] if ref and ref[0][0] <= 1.0 else 0.0
    fin = ref[-1][0] if ref and ref[-1][1] >= total - 1.0 else total
    if min(abs(t0 - debut), abs(t1 - debut), abs(t0 - fin), abs(t1 - fin)) <= TOL_PROGRAMME:
        return "bord"
    if any(t0 >= s - TOL_PAUSE and t1 <= e + TOL_PAUSE for s, e in ref):
        return "pause"
    # un clip de début ou de fin n'est cherché que près des bords du fichier
    if t0 > pre + 300 and t1 < total - 720:
        return "sans effet"
    return "faux"


def _chercher(tag, clip, role):
    """Occurrences du clip dans les enregistrements validés de la chaîne, par
    le son (calées à l'image comme le fait le détecteur) et par l'image."""
    import numpy as np
    import detect
    import matin
    rep = dict(clip)
    qa = detect._fpn(clip["audio_fp"]) if "audio_fp" in clip else None
    brut = clip["mean"].astype(np.float32)
    n = len(brut)
    qv = (brut - brut.mean()) / (brut.std() + 1e-6)
    son, image = [], []
    for v in sorted(glob.glob(os.path.join(matin.VER, "*.VPrj"))):
        enr = os.path.splitext(os.path.basename(v))[0]
        meta = matin.load_json(os.path.join(matin.MES, enr + ".json"), {})
        if meta.get("channel") != tag:
            continue
        try:
            d = matin.load_npz(enr, meta)
        except Exception:
            continue
        fps = detect.fps_of(d)
        if not detect.meme_cadence(clip, fps):      # le repère n'y servirait pas
            continue
        total = len(d["mean"]) / fps
        ref = detect.read_vprj(v)
        pre, _ = matin.marges(meta)
        groupe = detect.group_of(meta.get("video", "")) or ""
        info = {"enreg": enr, "groupe": groupe}
        if qa is not None and "audio_fp" in d and len(d["audio_fp"]) > len(qa):
            hop = float(d["audio_fp_hop_s"])
            F = detect._fpn(d["audio_fp"])
            q = qa.ravel()
            q = (q - q.mean()) / (q.std() + 1e-6)
            W = np.lib.stride_tricks.sliding_window_view(F, (len(qa), F.shape[1]))[:, 0]
            W = W.reshape(W.shape[0], -1)
            r = ((W @ q) / len(q) - W.mean(1) * q.mean()) / (W.std(1) + 1e-6)
            for i, rr in _pics(r, detect.REPERE_R, int(5 / hop)):
                t = i * hop - float(d.get("audio_offset", 0.0)) + float(clip.get("audio_offset", 0.0))
                bt, ri, ec = detect.cale_image(d, fps, rep, t, journal=False)
                son.append(dict(info, t0=round(bt, 2), t1=round(bt + n / fps, 2), r=round(rr, 3),
                                r_image=round(ri, 3), ecart=round(ec, 1),
                                ou=_place(bt, bt + n / fps, ref, total, role, pre)))
        if len(d["mean"]) > n:
            w = np.lib.stride_tricks.sliding_window_view(d["mean"].astype(np.float32), n)
            r = ((w @ qv) / n) / (w.std(axis=1) + 1e-6)
            mad = np.abs(w - brut).mean(axis=1)
            r = np.where(mad <= ECART_MAX, r, -1.0)
            for i, rr in _pics(r, 0.95, int(5 * fps)):
                t0 = i / fps
                image.append(dict(info, t0=round(t0, 2), t1=round(t0 + n / fps, 2), r=round(rr, 4),
                                  ecart=round(float(mad[i]), 1),
                                  ou=_place(t0, t0 + n / fps, ref, total, role, pre)))
    return son, image


def _choisir(son, image, origine):
    """Réglages d'après les occurrences. Rend (réglages, None, occurrences
    retenues) ou (None, arrêt, None)."""
    def ailleurs(liste):
        return [x for x in liste if x["ou"] == "bord" and x["enreg"] != origine]
    faux_son = [x for x in son if x["ou"] == "faux"]
    if ailleurs(son) and not faux_son:
        retenus, regl = [x for x in son if x["ou"] == "bord"], {"mode": "son"}
    else:
        bons = ailleurs(image)
        faux = [x["r"] for x in image if x["ou"] == "faux"]
        seuil = max([SEUIL_IMAGE_MIN] + [f + MARGE_SEUIL for f in faux])
        bons = [x for x in bons if x["r"] >= seuil]
        if not bons:
            if ailleurs(son) or ailleurs(image):
                return None, {"cle": "ambigu", "n": len(faux_son) + len(faux)}, None
            return None, {"cle": "nulle_part"}, None
        retenus = [x for x in image if x["ou"] == "bord" and x["r"] >= seuil]
        regl = {"mode": "image", "seuil_image": round(min(0.999, seuil), 4), "ecart_max": ECART_MAX}
    groupes = {x["groupe"] for x in retenus}
    if len(groupes) == 1 and next(iter(groupes)) not in ("", "films"):
        regl["serie"] = next(iter(groupes))
    return regl, None, retenus


def _image_fixe(typ, tag, groupe, meta, clip, fps):
    """Arrêt d'un clip retrouvé nulle part dont l'image ne varie pas (carton
    fixe), ou None. Un repère se reconnaît aux variations de luminosité : ce
    clip ne peut pas l'être, même s'il revient à chaque pause. La durée du
    bumper de l'émission, elle, s'apprend seule (detect.bumper_apprendre)."""
    import emissions
    if float(clip["mean"].std()) > FIXE_MAX:
        return None
    if typ != "bumper":
        return {"cle": "image_fixe", "e": groupe}
    duree = len(clip["mean"]) / fps
    appris = [float(v) for v in (emissions.bumper_pour(tag, groupe, meta) or {}).values()
              if v and abs(float(v) - duree) <= TOL_BUMPER]
    if appris:
        return {"cle": "image_fixe_appris", "e": groupe, "s": round(sum(appris) / len(appris), 2)}
    if emissions.format_de(tag, groupe, meta)[0] != emissions.REGULIERE:
        return {"cle": "image_fixe", "e": groupe}      # film : rien ne s'apprend
    return {"cle": "image_fixe_bumper", "e": groupe}


def _doublon(tag, retenus, role):
    """Repère installé qui trouve déjà le clip partout où il revient."""
    import detect
    import matin
    par_rep = {}
    for x in retenus:
        meta = matin.load_json(os.path.join(matin.MES, x["enreg"] + ".json"), {})
        d = matin.load_npz(x["enreg"], meta)
        fps = detect.fps_of(d)
        for rp in detect.load_reperes(tag, x["groupe"]):
            if rp.get("type") == "logo" or (str(rp.get("role", "")) == "pauses") != (role == "pauses"):
                continue
            t = detect.find_repere(d, fps, rp, x["t0"] - 3, x["t1"] + 3)
            if t and min(t[1], x["t1"]) - max(t[0], x["t0"]) > 0.5 * (x["t1"] - x["t0"]):
                par_rep.setdefault(rp["_nom"], set()).add((x["enreg"], x["t0"]))
    tous = {(x["enreg"], x["t0"]) for x in retenus}
    return next((f"{tag}-{k}" for k, v in par_rep.items() if v >= tous), None)


# ------------------------------------------------------------------ validation croisée
def _cv():
    cvpy = os.path.join(ao.PROJET, "outils", "cv.py")
    sorties = {}
    with open(os.path.join(DOSSIER, "cv_avant.txt"), "w", encoding="utf-8") as fa, \
            open(os.path.join(DOSSIER, "cv_apres.txt"), "w", encoding="utf-8") as fb:
        a = subprocess.Popen([ao.PY, cvpy, ao.PROJET], stdout=fa, stderr=subprocess.STDOUT)
        b = subprocess.Popen([ao.PY, cvpy, COPIE], stdout=fb, stderr=subprocess.STDOUT)
        a.wait(); b.wait()
    for k, p in (("avant", a), ("apres", b)):
        txt = open(os.path.join(DOSSIER, f"cv_{k}.txt"), encoding="utf-8", errors="replace").read()
        sorties[k] = (p.returncode, txt)
    (ca, ta), (cb, tb) = sorties["avant"], sorties["apres"]
    rv, dv = ao._lire_cv(ta)
    re_, de = ao._lire_cv(tb)
    if ca or cb or not rv or not re_:
        return {"verdict": "IMPOSSIBLE"}
    sv, se = ao._lire_sans(ta), ao._lire_sans(tb)
    import matin
    recul, gain, lignes = False, False, []
    for ch in sorted(set(rv) & set(re_)):
        choix = (matin.load_profile(ch) or {}).get("choix")
        for k in sorted(set(rv[ch]) & set(re_[ch])):
            a, b = rv[ch][k], re_[ch][k]
            x, y = sv.get(ch, {}).get(k), se.get(ch, {}).get(k)
            recul |= b[0] < a[0] or bool(x and y and y[2] + y[3] > x[2] + x[3])
            gain |= b[0] > a[0] or bool(x and y and y[0] > x[0])
            lignes.append({"chaine": ch, "type": k, "service": k == choix, "avant": list(a), "apres": list(b),
                           "sans_avant": list(x) if x else None, "sans_apres": list(y) if y else None})
    modifies = []
    for key in sorted(set(dv) | set(de)):
        a, b = dv.get(key), de.get(key)
        if a != b:
            recul |= bool(a and b and b[0] < a[0])
            gain |= bool(a and b and b[0] > a[0])
            modifies.append({"chaine": key[0], "enreg": key[1], "avant": list(a) if a else None,
                             "apres": list(b) if b else None})
    return {"verdict": "RECUL" if recul else "aucun recul", "gain": gain, "lignes": lignes, "modifies": modifies}


DEBUT_CODE = r'''
import io, contextlib, json, os, sys
code, noms = sys.argv[1], json.loads(sys.argv[2])
sys.path.insert(0, code)
import detect, matin
if os.path.isdir(os.path.join(code, "reperes")):
    detect.REPERES_DIR = os.path.join(code, "reperes")
out = {}
for nom in noms:
    meta = matin.load_json(os.path.join(matin.MES, nom + ".json"), {})
    tag, vid = meta.get("channel", ""), meta.get("video", "")
    g = detect.group_of(vid)
    d = matin.load_npz(nom, meta)
    prof = next((p for p in (matin.load_profile(n) for n in detect.profile_names(tag, vid)) if p), None)
    pre, post = matin.marges(meta)
    with contextlib.redirect_stdout(io.StringIO()):
        br, _, _, total = detect.run_detection(d, None, prof, None, None, pre, post,
            reperes=matin.reperes_pour(tag, g, nom), grille=tag in detect.GRI_CHAINES)
    out[nom] = [br[0][1] if br and br[0][0] <= 1.0 else 0.0,
                br[-1][0] if br and br[-1][1] >= total - 1.0 else total]
print(json.dumps(out))
'''


def _bords(noms):
    """Début et fin du programme détectés, avant et après, et validés."""
    import detect
    import matin
    res = {}
    for k, code in (("avant", ao.PROJET), ("apres", COPIE)):
        # données de cette installation, imposées au code jugé (comme outils\cadre.py)
        r = subprocess.run([ao.PY, "-c", DEBUT_CODE, code, json.dumps(noms)], capture_output=True,
                           text=True, encoding="utf-8", errors="replace",
                           env=dict(os.environ, DETECTEUR_DONNEES=reglages.donnees()))
        res[k] = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 and r.stdout.strip() else {}
    out = []
    for nom in noms:
        meta = matin.load_json(os.path.join(matin.MES, nom + ".json"), {})
        ref = detect.read_vprj(os.path.join(matin.VER, nom + ".VPrj"))
        d = matin.load_npz(nom, meta)
        total = len(d["mean"]) / detect.fps_of(d)
        val = [ref[0][1] if ref and ref[0][0] <= 1.0 else 0.0,
               ref[-1][0] if ref and ref[-1][1] >= total - 1.0 else total]
        a, b = res["avant"].get(nom), res["apres"].get(nom)
        if a and b:
            out.append({"enreg": nom, "valide": [round(v, 2) for v in val],
                        "avant": [round(v, 2) for v in a], "apres": [round(v, 2) for v in b]})
    return out


# ------------------------------------------------------------------ test
def tester():
    with reglages.verrou(os.path.join(DOSSIER, ".traitement")) as libre:
        if not libre:
            return
        e = etat()
        if e.get("etat") != "attente":
            return
        try:
            import measure
            measure.priorite_basse()
        except Exception:
            pass

        def etape(nom):
            e.update(etat="en cours", etape=nom, maj=time.time())
            _ecrire(e)
        try:
            _tester(e, etape)
        except Exception as ex:                      # jamais de test qui reste « en cours »
            e.update(etat="echec", echec=f"{type(ex).__name__} : {ex}")
        e["fin"] = time.time()
        _ecrire(e)


def _tester(e, etape):
    import numpy as np
    sys.path.insert(0, ao.PROJET)
    import detect
    import emissions
    import matin
    m = _marque(e["nom"], e["id"])
    if not m or not os.path.isfile(m.get("fichier", "")):
        raise ValueError("marque ou clip introuvable")
    meta = matin.load_json(os.path.join(matin.MES, e["nom"] + ".json"), {})
    tag = meta.get("channel", "")
    groupe = detect.group_of(meta.get("video", "")) or ""
    e.update(chaine=tag, groupe=groupe, clip=os.path.basename(m["fichier"]))
    # 1. règle de l'émission (bumper) ; déjà installé ?
    etape("regle")
    role = ""
    if m["type"] == "bumper":
        unique = emissions.format_de(tag, groupe, meta)[0] != emissions.REGULIERE
        b = None if unique else emissions.regle_de(tag, groupe).get("bumpers")
        if not unique and b != "pause":
            e.update(etat="arret", arret={"cle": "bumper_" + (b or "sans_regle"), "e": groupe})
            return
        role = "pauses"
        e["regle"] = "film" if unique else "pause"
    h = ao._hash(m["fichier"])
    for s in glob.glob(os.path.join(ao.REP, "*.source.*")):
        if ao._hash(s) == h:
            e.update(etat="arret", arret={"cle": "deja", "r": os.path.basename(s).split(".source.")[0]})
            return
    # 2. copie de travail et mesure du clip
    etape("copie")
    if os.path.isdir(COPIE):
        shutil.rmtree(COPIE)
    os.makedirs(COPIE)
    for f in glob.glob(os.path.join(ao.PROJET, "*.py")):
        shutil.copy2(f, COPIE)
    for dd in ao.DOSSIERS_CODE:
        if os.path.isdir(os.path.join(ao.PROJET, dd)):
            shutil.copytree(os.path.join(ao.PROJET, dd), os.path.join(COPIE, dd),
                            ignore=shutil.ignore_patterns("*.bak*"))
    if os.path.exists(os.path.join(ao.PROJET, "config.json")):
        shutil.copy2(os.path.join(ao.PROJET, "config.json"), COPIE)
    if os.path.isdir(ao.REP):
        shutil.copytree(ao.REP, os.path.join(COPIE, "reperes"),
                        ignore=shutil.ignore_patterns("desactives", "*.bak*"))
    else:
        os.makedirs(os.path.join(COPIE, "reperes"))
    nom = _nom_repere(tag, m["type"], groupe if groupe and groupe != "films" else e["nom"])
    e["repere"] = nom
    etape("mesure")
    npz = os.path.join(COPIE, "reperes", nom + ".npz")
    r = subprocess.run([ao.PY, os.path.join(ao.PROJET, "measure.py"), m["fichier"], npz, ao.FFMPEG],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode or not os.path.isfile(npz):
        raise RuntimeError("mesure du clip impossible : " + (r.stdout + r.stderr).strip()[-300:])
    clip = dict(np.load(npz))
    # 3. recherche et réglages
    etape("recherche")
    son, image = _chercher(tag, clip, role)
    e["occurrences"] = {"son": son, "image": [x for x in image if x["r"] >= SEUIL_IMAGE_MIN or x["ou"] == "bord"]}
    choix = _choisir(son, image, e["nom"])
    if choix[0] is None:
        arret = choix[1]
        if arret["cle"] == "nulle_part":
            arret = _image_fixe(m["type"], tag, groupe, meta, clip, detect.fps_of(clip)) or arret
        e.update(etat="arret", arret=arret)
        return
    regl, _, retenus = choix
    if role:
        regl["role"] = role
    d = _doublon(tag, retenus, role)
    if d:
        e.update(etat="arret", arret={"cle": "doublon", "r": d})
        return
    for k, v in regl.items():
        if (k, v) != ("mode", "son"):          # le son est le mode par défaut du détecteur
            clip[k] = np.array(v)
    np.savez(npz, **clip)
    o = os.path.join(COPIE, "reperes", "origines.json")
    orig = matin.load_json(o, {})
    orig[nom] = e["nom"]
    with open(o, "w", encoding="utf-8") as f:
        json.dump(orig, f, ensure_ascii=False, indent=1, sort_keys=True)
    e["reglages"] = regl
    e["retenus"] = retenus
    # 4. validation croisée
    etape("cv")
    e["cv"] = _cv()
    # 5. bords du programme (générique, identifiant)
    gain_bords = False
    if not role and e["cv"]["verdict"] != "IMPOSSIBLE":
        etape("bords")
        e["bords"] = _bords(sorted({x["enreg"] for x in retenus}))
        for b in e["bords"]:
            for i in (0, 1):
                if abs(b["apres"][i] - b["valide"][i]) + 1.0 < abs(b["avant"][i] - b["valide"][i]):
                    gain_bords = True
    e["gain"] = bool(e["cv"].get("gain")) or gain_bords
    e["etat"] = "fini"


# ------------------------------------------------------------------ installer, écarter
def installer():
    """Route POST /api/candidat/installer : repère du dernier test, s'il n'a pas reculé."""
    e = etat()
    if e.get("etat") != "fini" or (e.get("cv") or {}).get("verdict") != "aucun recul":
        raise ValueError("aucun test réussi à installer")
    if e.get("installe"):
        raise ValueError("déjà installé")
    m = _marque(e["nom"], e["id"])
    src = os.path.join(COPIE, "reperes", e["repere"] + ".npz")
    if not m or not os.path.isfile(src):
        raise ValueError("repère testé introuvable : refaites le test")
    os.makedirs(ao.REP, exist_ok=True)
    ext = os.path.splitext(m["fichier"])[1]
    cibles = [(src, os.path.join(ao.REP, e["repere"] + ".npz")),
              (m["fichier"], os.path.join(ao.REP, e["repere"] + ".source" + ext))]
    for _, p in cibles:
        if os.path.exists(p):
            shutil.copy2(p, f"{p}.bak-{datetime.datetime.now():%Y-%m-%d-%H%M%S}-test")
    for a, b in cibles:
        shutil.copy2(a, b)
    o = os.path.join(ao.REP, "origines.json")
    import matin
    orig = matin.load_json(o, {})
    orig[e["repere"]] = e["nom"]
    with reglages.ecriture(o, encoding="utf-8") as f:
        json.dump(orig, f, ensure_ascii=False, indent=1, sort_keys=True)
    e["installe"] = datetime.datetime.now().isoformat(timespec="seconds")
    _ecrire(e)
    try:                                      # la détection relit les repères
        import detect
        detect._REP_CACHE.clear()
    except Exception:
        pass
    return e


def ecarter(raison=""):
    """Route POST /api/candidat/ecarter : le candidat testé est noté écarté."""
    e = etat()
    m = _marque(e.get("nom"), e.get("id")) if e.get("nom") else None
    if not m or e.get("etat") not in ("fini", "arret"):
        raise ValueError("aucun test terminé")
    ec = ao._ecartes()
    cle = os.path.relpath(m["fichier"], ao.CAND)
    ec[cle] = {"raison": raison or "écarté après le test automatique",
               "date": datetime.date.today().isoformat()}
    os.makedirs(os.path.dirname(ao.ECARTES), exist_ok=True)
    with open(ao.ECARTES, "w", encoding="utf-8") as f:
        json.dump(ec, f, ensure_ascii=False, indent=1)
    e["ecarte"] = True
    _ecrire(e)
    return e


if __name__ == "__main__":
    if sys.argv[1:] == ["tester"]:
        tester()
    else:
        sys.exit(__doc__)
