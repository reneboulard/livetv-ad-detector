"""Commandes de l'assistant Claude pour tester les candidats repères.

Usage : python outil\\assistant_outils.py <commande> [arguments]

  candidats                 liste les candidats (outil\\candidats) : nouveau,
                            déjà installé (même contenu qu'un reperes\\*.source.*)
                            ou écarté (outil\\claude\\candidats_ecartes.json)
  preparer                  copie de travail du code et des repères dans
                            outil\\claude\\travail\\exp (remplace la précédente)
  mesurer <clip.mp4> <NOM>  mesure le clip -> travail\\exp\\reperes\\<NOM>.npz
                            (NOM = INDICATIF-nom, ex. CFTM-bumper-cinematva)
  regler <NOM> cle=valeur…  réglages du repère de travail (mode=image,
                            seuil_image=0.99, role=pauses, serie=…, ecart_max=15)
  chercher <NOM> [seuil]    outils\\repere.py sur le repère de travail
  cv                        validation croisée, production et copie de travail
                            en parallèle, puis tableau avant -> après (3 à 8 min)
  ecarter <clip> <raison>   note un candidat comme écarté
  expliquer <enregistrement> détection comme en production, avec son journal,
                            comparée limite par limite à la validation intégrée
  installer <NOM> <clip>    copie le repère et sa source dans reperes\\
                            (accord de l'utilisateur demandé par l'outil)
Toutes les commandes sauf « installer » n'écrivent que dans outil\\claude\\travail.
"""
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import datetime

ICI = os.path.dirname(os.path.abspath(__file__))
PROJET = os.path.dirname(ICI)
sys.path.insert(0, PROJET)
import reglages  # noqa: E402
# Marques et candidats : là où l'outil les écrit (edition.py). En mode essai
# (OUTIL_ESSAI, hérité de l'outil par la session Claude), dans le dossier d'essai.
ESSAI = os.environ.get("OUTIL_ESSAI", "")
CAND = os.path.join(ESSAI, "candidats") if ESSAI else reglages.donnees_outil("candidats")
ANNOT = os.path.join(ESSAI, "annotations") if ESSAI else reglages.donnees_outil("annotations")
TRAVAIL = reglages.donnees_outil("claude", "travail")
EXP = os.path.join(TRAVAIL, "exp")
REP = reglages.donnees("reperes")
ECARTES = reglages.donnees_outil("claude", "candidats_ecartes.json")
# numpy : copie locale du projet (lib\). Celle du profil Python n'est visible que depuis l'app
# Claude (AppData\Roaming virtualisé), pas depuis l'outil lancé par lancer.cmd. PYTHONPATH la
# transmet aussi aux sous-processus (cv.py et repere.py, y compris dans la copie de travail sans lib\).
LIB = os.path.join(PROJET, "lib")
sys.path.insert(0, LIB)
os.environ["PYTHONPATH"] = os.pathsep.join(p for p in (LIB, os.environ.get("PYTHONPATH")) if p)
PY = sys.executable
FFMPEG = reglages.ffmpeg()
CHAINES = "|".join(re.escape(c) for c in reglages.get("chaines")) or r"[A-Za-z0-9._]+"
# Copie de travail : tous les modules du projet (detect.py et matin.py en importent
# d'autres : langues, emissions, xds…) et les fichiers de langue. Une liste fixe
# devenait fausse à chaque nouveau module (copie qui plantait : cv « IMPOSSIBLE »).
DOSSIERS_CODE = ["langues"]


def _hash(p):
    h = hashlib.sha1()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _ecartes():
    try:
        with open(ECARTES, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _dans_candidats(clip):
    p = os.path.abspath(clip if os.path.isabs(clip) else os.path.join(CAND, clip))
    if not p.lower().startswith(CAND.lower() + os.sep) or not os.path.isfile(p):
        sys.exit(f"candidat introuvable dans outil\\candidats : {clip}")
    return p


def _nom(nom):
    if not re.fullmatch(r"(" + CHAINES + r")-[a-z0-9]+(-[a-z0-9]+)*", nom):
        sys.exit("NOM attendu : INDICATIF-nom en minuscules, ex. CFTM-bumper-cinematva")
    return nom


def _noter_origine(dossier, nom, clip):
    """Note dans <dossier>\\origines.json l'enregistrement d'où le clip a été
    découpé (d'après outil\\annotations). La validation croisée écarte un
    repère quand elle note son enregistrement d'origine (matin.reperes_pour)."""
    enreg = ""
    for a in glob.glob(os.path.join(ANNOT, "*.json")):
        try:
            d = json.load(open(a, encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if any(os.path.normcase(m.get("fichier") or "") == os.path.normcase(clip)
               for m in d.get("marques", [])):
            enreg = d.get("nom", "")
    if not enreg:
        print("(origine du clip inconnue : repère compté pour tous les enregistrements)")
        return
    p = os.path.join(dossier, "origines.json")
    try:
        with open(p, encoding="utf-8") as f:
            o = json.load(f)
    except (OSError, ValueError):
        o = {}
    o[nom] = enreg
    with open(p, "w", encoding="utf-8") as f:
        json.dump(o, f, ensure_ascii=False, indent=1, sort_keys=True)
    print(f"origine : {nom} <- {enreg}")


def candidats():
    sources = {}
    for s in glob.glob(os.path.join(REP, "*.source.*")) + glob.glob(os.path.join(REP, "desactives", "*.source.*")):
        sources[_hash(s)] = os.path.basename(s).split(".source.")[0]
    ec = _ecartes()
    ann = {}
    for a in glob.glob(os.path.join(ANNOT, "*.json")):
        try:
            d = json.load(open(a, encoding="utf-8"))
            for m in d.get("marques", []):
                if m.get("fichier"):
                    ann[os.path.normcase(m["fichier"])] = (d.get("nom", ""), m)
        except (OSError, ValueError):
            pass
    for p in sorted(glob.glob(os.path.join(CAND, "*", "*"))):
        rel = os.path.relpath(p, CAND)
        if p.endswith("_zone.jpg"):
            continue
        h = _hash(p)
        if h in sources:
            etat = f"installé ({sources[h]})"
        elif rel in ec:
            etat = f"écarté : {ec[rel]['raison']}"
        else:
            etat = "NOUVEAU"
        nom, m = ann.get(os.path.normcase(p), ("", {}))
        info = f"{m.get('type', '')} images {m.get('debut')}-{m.get('fin')} ({m.get('temps', 0):.1f} s)" if m else ""
        print(f"{etat:<45} {rel}\n{'':<45} enregistrement : {nom}  {info}")


def preparer():
    if os.path.isdir(EXP):
        shutil.rmtree(EXP)
    os.makedirs(EXP)
    for f in glob.glob(os.path.join(PROJET, "*.py")):
        shutil.copy2(f, EXP)
    for d in DOSSIERS_CODE:
        if os.path.isdir(os.path.join(PROJET, d)):
            shutil.copytree(os.path.join(PROJET, d), os.path.join(EXP, d),
                            ignore=shutil.ignore_patterns("*.bak*"))
    if os.path.exists(os.path.join(PROJET, "config.json")):
        shutil.copy2(os.path.join(PROJET, "config.json"), EXP)
    if os.path.isdir(os.path.join(PROJET, "lib")):
        print("(lib : utilisée depuis la production)")
    if os.path.isdir(REP):
        shutil.copytree(REP, os.path.join(EXP, "reperes"), ignore=shutil.ignore_patterns("desactives", "*.bak*"))
    else:                                   # installation neuve : aucun repère encore
        os.makedirs(os.path.join(EXP, "reperes"))
        print("(aucun repère installé : installation neuve, base vide)")
    ver = reglages.donnees("verites")
    n_ver = len(glob.glob(os.path.join(ver, "*.VPrj"))) if os.path.isdir(ver) else 0
    if n_ver == 0:
        print("ATTENTION : aucune révision intégrée (« ✓ Valider ») : `cv` n'a rien à "
              "comparer et ne peut pas juger un repère. Il faut d'abord valider des "
              "enregistrements de la chaîne. `chercher` reste possible.")
    else:
        print(f"révisions intégrées : {n_ver}")
    print("copie de travail prête :", EXP)


def mesurer(clip, nom):
    clip, nom = _dans_candidats(clip), _nom(nom)
    if not os.path.isdir(EXP):
        sys.exit("lancez d'abord : preparer")
    out = os.path.join(EXP, "reperes", nom + ".npz")
    r = subprocess.run([PY, os.path.join(PROJET, "measure.py"), clip, out, FFMPEG],
                       capture_output=True, text=True)
    print((r.stdout + r.stderr).strip().splitlines()[-1] if (r.stdout + r.stderr).strip() else "")
    with open(os.path.join(EXP, "reperes", nom + ".clip.txt"), "w", encoding="utf-8") as f:
        f.write(clip)
    _noter_origine(os.path.join(EXP, "reperes"), nom, clip)


def regler(nom, *paires):
    import numpy as np
    p = os.path.join(EXP, "reperes", _nom(nom) + ".npz")
    d = dict(np.load(p))
    permis = {"mode", "seuil_image", "role", "serie", "serie_debut", "ecart_max"}
    for kv in paires:
        k, _, v = kv.partition("=")
        if k not in permis:
            sys.exit(f"réglage inconnu : {k} (permis : {', '.join(sorted(permis))})")
        if v == "":
            d.pop(k, None)
            continue
        try:
            v = float(v) if k in ("seuil_image", "ecart_max") else v
        except ValueError:
            sys.exit(f"valeur numérique attendue pour {k}")
        d[k] = np.array(v)
    np.savez(p, **d)
    print(nom, {k: (d[k].item() if hasattr(d[k], "item") else d[k]) for k in permis if k in d})


def chercher(nom, seuil="0.85"):
    p = os.path.join(EXP, "reperes", _nom(nom) + ".npz")
    r = subprocess.run([PY, os.path.join(PROJET, "outils", "repere.py"), p, nom.split("-")[0], seuil],
                       capture_output=True, text=True)
    print(r.stdout[-12000:], r.stderr[-2000:])


def _lire_cv(txt):
    res, det = {}, {}
    chaine = None
    for l in txt.splitlines():
        m = re.match(r"^(" + CHAINES + r")\s+(.*)$", l)
        if m:
            chaine = m.group(1)
            res[chaine] = dict((k, (int(a), int(b))) for k, a, b in re.findall(r"(\S+) (\d+)/(\d+)", m.group(2)))
            continue
        m = re.match(r"^\s+(\S+)\s+(.{1,50}?)\s+(\d+)/(\d+)", l)
        if m and chaine:
            det[(chaine, m.group(2).strip())] = (int(m.group(3)), int(m.group(4)))
    return res, det


def _lire_sans(txt):
    """Lignes « # sans fuite CBFT aucun 120/195 4m 4t | … » de cv.py."""
    out = {}
    for l in txt.splitlines():
        m = re.match(r"^# sans fuite (\S+) (.*)$", l)
        if m:
            out[m.group(1)] = dict((k, (int(a), int(b), int(c), int(d))) for k, a, b, c, d in
                                   re.findall(r"(\S+) (\d+)/(\d+) (\d+)m (\d+)t", m.group(2)))
    return out


class _Double:
    """Écrit à l'écran et dans un fichier (résultat de cv relu par Claude)."""
    def __init__(self, ecran, fichier):
        self.ecran, self.fichier = ecran, fichier

    def write(self, t):
        self.ecran.write(t)
        self.fichier.write(t)
        self.fichier.flush()

    def flush(self):
        self.ecran.flush()
        self.fichier.flush()


def cv():
    if not os.path.isdir(EXP):
        sys.exit("lancez d'abord : preparer")
    # La validation croisée peut dépasser le délai des commandes de Claude (10 min) ;
    # sa sortie part alors dans un fichier temporaire qu'il ne peut pas lire. Le
    # résultat complet, verdict compris, est donc aussi écrit dans TRAVAIL.
    res = os.path.join(TRAVAIL, "cv_resultat.txt")
    fr = open(res, "w", encoding="utf-8")
    sys.stdout = _Double(sys.__stdout__, fr)
    print("Validation croisée commencée à", datetime.datetime.now().strftime("%H:%M:%S"),
          "(finie quand la ligne VERDICT est écrite)")
    outv = os.path.join(TRAVAIL, "cv_production.txt")
    oute = os.path.join(TRAVAIL, "cv_travail.txt")
    cvpy = os.path.join(PROJET, "outils", "cv.py")
    with open(outv, "w", encoding="utf-8") as fv, open(oute, "w", encoding="utf-8") as fe:
        a = subprocess.Popen([PY, cvpy, PROJET], stdout=fv, stderr=subprocess.STDOUT)
        b = subprocess.Popen([PY, cvpy, EXP], stdout=fe, stderr=subprocess.STDOUT)
        a.wait(); b.wait()
    rv, dv = _lire_cv(open(outv, encoding="utf-8", errors="replace").read())
    re_, de = _lire_cv(open(oute, encoding="utf-8", errors="replace").read())
    # Une validation croisée qui n'a jugé aucun enregistrement ne prouve rien :
    # jamais de verdict « aucun recul » dans ce cas (installation aux données séparées : cv.py ne
    # trouvait pas les données et ne disait rien).
    vides = [(nom, f, p.returncode) for nom, f, p, r in
             (("production", outv, a, rv), ("copie de travail", oute, b, re_))
             if p.returncode != 0 or not r]
    if vides:
        for nom, f, code in vides:
            fin = open(f, encoding="utf-8", errors="replace").read().strip().splitlines()[-5:]
            print(f"Validation croisée ({nom}) : rien de jugé (code {code}). Fin de la sortie :")
            print("\n".join("  " + l for l in fin) or "  (aucune sortie)")
        print("VERDICT : IMPOSSIBLE — la validation croisée n'a jugé aucun enregistrement ; "
              "ne pas installer sur cette base.")
        sys.exit(3)
    recul = False
    print("Validation croisée, production -> copie de travail (limites exactes) :")
    for ch in sorted(set(rv) | set(re_)):
        for k in sorted(set(rv.get(ch, {})) | set(re_.get(ch, {}))):
            a, b = rv.get(ch, {}).get(k), re_.get(ch, {}).get(k)
            if a and b:
                s = "=" if a[0] == b[0] else ("+" if b[0] > a[0] else "RECUL")
                recul |= b[0] < a[0]
                print(f"  {ch} {k:<16} {a[0]}/{a[1]} -> {b[0]}/{b[1]}  {s}")
    print("Enregistrements modifiés (profil actuel de la chaîne) :")
    n = 0
    for key in sorted(set(dv) | set(de)):
        a, b = dv.get(key), de.get(key)
        if a != b:
            n += 1
            recul |= bool(a and b and b[0] < a[0])
            print(f"  {key[0]} {key[1]:<50} {a[0] if a else '?'}/{a[1] if a else '?'} -> {b[0] if b else '?'}/{b[1] if b else '?'}")
    if not n:
        print("  aucun")
    # Estimation sur un enregistrement jamais vu : chaque révision notée sans
    # les repères découpés en elle. Un repère propre à un seul film n'y
    # change rien, c'est normal : il ne servira qu'à une rediffusion.
    sv, se = _lire_sans(open(outv, encoding="utf-8", errors="replace").read()), \
        _lire_sans(open(oute, encoding="utf-8", errors="replace").read())
    if sv and se:
        print("Sans fuite (enregistrement jamais vu) : exactes, pauses manquées (m) et en trop (t) :")
        for ch in sorted(set(sv) & set(se)):
            for k in sorted(set(sv[ch]) & set(se[ch])):
                a, b = sv[ch][k], se[ch][k]
                pire = b[2] + b[3] > a[2] + a[3]
                recul |= pire
                s = "PLUS DE FAUTES" if pire else ("=" if a == b else ("+" if b[0] >= a[0] else "-"))
                print(f"  {ch} {k:<16} {a[0]}/{a[1]} {a[2]}m {a[3]}t -> {b[0]}/{b[1]} {b[2]}m {b[3]}t  {s}")
    print("VERDICT :", "RECUL — ne pas installer" if recul else "aucun recul")


def ecarter(clip, *raison):
    p = _dans_candidats(clip)
    ec = _ecartes()
    ec[os.path.relpath(p, CAND)] = {"raison": " ".join(raison) or "écarté", "date": datetime.date.today().isoformat()}
    os.makedirs(os.path.dirname(ECARTES), exist_ok=True)
    with open(ECARTES, "w", encoding="utf-8") as f:
        json.dump(ec, f, ensure_ascii=False, indent=1)
    print("écarté :", os.path.relpath(p, CAND))


def installer(nom, clip):
    nom, clip = _nom(nom), _dans_candidats(clip)
    src = os.path.join(EXP, "reperes", nom + ".npz")
    if not os.path.isfile(src):
        sys.exit("repère de travail introuvable : mesurer d'abord")
    os.makedirs(REP, exist_ok=True)
    dst = os.path.join(REP, nom + ".npz")
    for p in (dst, os.path.join(REP, nom + ".source" + os.path.splitext(clip)[1])):
        if os.path.exists(p):
            b = f"{p}.bak-{datetime.datetime.now():%Y-%m-%d-%H%M%S}-assistant"
            shutil.copy2(p, b)
            print("sauvegarde :", b)
    shutil.copy2(src, dst)
    shutil.copy2(clip, os.path.join(REP, nom + ".source" + os.path.splitext(clip)[1]))
    _noter_origine(REP, nom, clip)
    print("installé :", dst, "\nÉtape suivante : matin.py --recalibrer-tout")


def expliquer(*mots):
    """Détection comme en production (avec son journal) comparée à la validation."""
    import io, contextlib
    import numpy as np
    sys.path.insert(0, PROJET)
    import detect, matin
    nom = " ".join(mots)
    npz, js = (os.path.join(reglages.donnees("mesures"), nom + e) for e in (".npz", ".json"))
    if not os.path.isfile(npz):
        sys.exit(f"mesures introuvables pour « {nom} »")
    meta = matin.load_json(js, {})
    vprj = os.path.join(reglages.donnees("verites"), nom + ".VPrj")
    if not os.path.isfile(vprj):
        sys.exit("pas de validation intégrée (verites) pour cet enregistrement")
    d = dict(np.load(npz))
    fps = detect.fps_of(d)
    tag, vorig = meta.get("channel", ""), meta.get("video", "")
    pre, post = matin.marges(meta)     # marges de la minuterie d'Emby
    noms_prof = detect.profile_names(tag, vorig)
    prof = next((p for p in (matin.load_profile(n) for n in noms_prof) if p), None)
    reperes = detect.load_reperes(tag, detect.group_of(vorig)) if tag else []
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        br, _, cuts, total = detect.run_detection(d, fps, prof, None, None, pre, post,
                                                  reperes=reperes, grille=tag in detect.GRI_CHAINES,
                                                  bumper=matin._bumper_en_service(None, tag, detect.group_of(vorig), meta))
    ref = detect.read_vprj(vprj)
    s = detect.score(br, ref, total, cuts=cuts, fps=fps)
    print(f"{nom} | chaîne {tag} | groupe « {detect.group_of(vorig)} » | profil « {(prof or {}).get('choix', 'aucun')} » "
          f"| repères : {', '.join(str(r.get('_nom', '?')) for r in reperes) or 'aucun'}")
    print(f"score : {s['exactes']}/{s['limites']} exactes, manquées {s['manquees']}, en trop {s['en_trop']}, écart max {s['ecart_max']:.2f} s")
    def lim(ps):
        return [(round(a, 3), "début") for a, b in ps] + [(round(b, 3), "fin") for a, b in ps]
    L_ref, L_det = sorted(lim(ref)), sorted(lim(br))
    print("\nLimites validées -> détecteur la plus proche (écart en s ; en images) :")
    for t, k in L_ref:
        c = min(L_det, key=lambda x: abs(x[0] - t)) if L_det else None
        e = (c[0] - t) if c else float("nan")
        mark = "exact" if c and abs(e) * fps < 1.5 else ("≈" if c and abs(e) < 1 else "ÉCART")
        print(f"  {k:<5} {t:9.2f} s -> {c[0] if c else '—':>9} ({e:+.2f} s ; {e * fps:+.0f} im)  {mark}")
    nd = [x for x in L_det if all(abs(x[0] - t) > 5 for t, _ in L_ref)]
    if nd:
        print("Limites du détecteur sans validée à moins de 5 s :", nd)
    print("\nPauses validées :", [(round(a, 2), round(b, 2)) for a, b in ref])
    print("Pauses détectées :", [(round(a, 2), round(b, 2)) for a, b in br])
    print("\nNoirs (s) :", [round(float(c[0]), 2) for c in cuts][:80])
    print("\nJournal de la détection :")
    print(buf.getvalue()[-8000:])


COMMANDES = {"candidats": candidats, "preparer": preparer, "mesurer": mesurer, "regler": regler,
             "chercher": chercher, "cv": cv, "ecarter": ecarter, "installer": installer,
             "expliquer": expliquer}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDES:
        sys.exit(__doc__)
    COMMANDES[sys.argv[1]](*sys.argv[2:])
