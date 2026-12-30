"""Gestion du détecteur depuis l'outil : intégration d'une validation,
révisions (retirer / remettre), repères (désactiver / réactiver), ménage
des mesures devenues inutiles.

Une opération qui touche les révisions ou les repères ne fait que noter que
la chaîne a changé : son profil est recalculé en arrière-plan (recalcul.py).
Rien n'est effacé définitivement, sauf les mesures du ménage (après
confirmation dans la page) :
  - une révision retirée va dans verites\\retirees\\ ;
  - un repère désactivé va dans reperes\\desactives\\.
Une seule opération à la fois (verrou).
"""
import datetime
import glob
import os
import shutil
import threading

import donnees
from donnees import detect, matin
import recalcul
import scripts_usager
import progression

_verrou = threading.Lock()


def _ret_dir():
    p = os.path.join(matin.VER, "retirees")
    os.makedirs(p, exist_ok=True)
    return p


def _des_dir():
    p = os.path.join(detect.REPERES_DIR, "desactives")
    os.makedirs(p, exist_ok=True)
    return p


def _metas():
    out = {}
    for p in glob.glob(os.path.join(matin.MES, "*.json")):
        out[os.path.basename(p)[:-5]] = matin.load_json(p, {})
    return out


def _score_profil(tag):
    return recalcul._score(tag)


def _differer(tag):
    """Le profil de la chaîne sera recalculé en arrière-plan (recalcul.py)."""
    recalcul.demander(tag)
    recalcul.assurer()
    prevu = next((a["echeance"] for a in recalcul.etat()["attente"]
                  if a["chaine"] == tag), None)
    return {"chaine": tag, "echeance": prevu}


# ------------------------------------------------------------ validation
def integrer(nom, format_emission=None, special=None, copie=None, bumpers=None, generique=None):
    """Intègre la validation d'un enregistrement (comme matin.py) en
    prenant le .VPrj là où se trouve réellement la vidéo ; le profil de la
    chaîne est recalculé plus tard. À faire avant d'effacer la vidéo.
    `format_emission` (« reguliere » / « unique ») et `special` : choix de
    l'usager à la validation (emissions.py), enregistrés avant l'intégration.
    `copie` (« refaire » / « effacer » / « garder ») : que faire de la copie
    faite par le détecteur avant la validation (coupure.py), sans pubs ou à
    chapitres (choix de l'utilisateur dans la fenêtre « ✓ Valider »).
    `bumpers` et `generique` : règle de validation d'une émission régulière
    (emissions.regler_regle) ; aide à l'usager, sans effet sur la détection."""
    with _verrou:
        r = donnees.charger(nom)
        meta = matin.load_json(os.path.join(matin.MES, nom + ".json"), {})
        tag = meta.get("channel", "")
        groupe = detect.group_of(meta.get("video", ""))
        if format_emission and groupe and groupe != "films":
            import emissions
            emissions.regler(tag, groupe, format_emission)
        if (bumpers or generique) and groupe and groupe != "films":
            import emissions
            if emissions.format_de(tag, groupe, meta)[0] == emissions.REGULIERE:
                emissions.regler_regle(tag, groupe, bumpers or None, generique or None)
        if special is not None:
            if special:
                meta["special"] = True
            else:
                meta.pop("special", None)
        if not r["video"]:
            raise ValueError("vidéo introuvable")
        base = os.path.splitext(r["video"])[0]
        vprj = matin.projet_valide(nom, r["video"])
        if not vprj:
            raise ValueError("aucune validation enregistrée : "
                             "enregistrez d'abord les pauses")
        vorig = meta.get("video", "")
        d = matin.load_npz(nom, meta)
        ref = detect.read_vprj(vprj)
        prof = next((p for p in (matin.load_profile(n) for n in
                                 detect.profile_names(tag, vorig)) if p), None)
        pre, post = matin.marges(meta)     # marges de la minuterie d'Emby
        br, _, cuts, total = matin.quiet(
            detect.run_detection, d, None, prof or detect.profil_defaut(), None, None, pre, post,
            # sans les repères découpés dans cet enregistrement : une
            # révision corrigée et renotée garde une note de première vue
            reperes=matin.reperes_pour(tag, detect.group_of(vorig), nom),
            grille=tag in detect.GRI_CHAINES,
            bumper=matin._bumper_en_service(None, tag, detect.group_of(vorig), meta))
        fps = detect.fps_of(d)
        s_det = detect.score(br, ref, total, cuts=cuts, fps=fps)
        rows = [matin.row(nom, tag, "detecteur", s_det)]
        s_sans = matin.sans_apprentissage(tag, d, ref, pre, post)
        rows.append(matin.row(nom, tag, "sans", s_sans))
        s_com = None
        cs = base + ".edl.comskip"
        if os.path.exists(cs):
            s_com = detect.score(detect.read_edl(cs), ref, total, cuts=cuts,
                                 fps=fps)
            rows.append(matin.row(nom, tag, "comskip", s_com))
            shutil.copy2(cs, os.path.join(matin.VER, nom + ".edl.comskip"))
        matin.write_rows(rows)
        os.makedirs(matin.VER, exist_ok=True)
        # Une révision retirée puis revalidée redevient active
        for f in glob.glob(os.path.join(_ret_dir(), glob.escape(nom) + ".*")):
            os.remove(f)
        shutil.copy2(vprj, os.path.join(matin.VER, nom + ".VPrj"))
        meta["verite"] = True
        meta.pop("retiree", None)
        matin.save_json(os.path.join(matin.MES, nom + ".json"), meta)
        state = matin.load_json(matin.STATE, {})
        state[nom] = os.path.getmtime(vprj)
        matin.save_json(matin.STATE, state)
        res = _differer(tag)
        res["copie"] = _copie_apres_validation(nom, r["video"], copie)
        _exemple_claude(nom)
        donnees.oublier(nom)
        res.update({"nom": nom, "pauses": len(ref),
                    "detecteur": {k: s_det[k] for k in
                                  ("exactes", "limites", "manquees", "en_trop")},
                    # Chaîne sans profil : rien d'appris encore, rien à comparer
                    "corrections": None if prof is None else
                    {"avec": progression.corrections(s_det),
                     "sans": progression.corrections(s_sans)},
                    "comskip": None if s_com is None else
                    {k: s_com[k] for k in ("exactes", "limites")}})
        # Script « apres_validation.py » de l'utilisateur ; copie à refaire :
        # lancé par la file des copies, quand elle est finie.
        if (res["copie"] or {}).get("etat") != "en file":
            scripts_usager.declencher("validation", r["video"])
        return res


def _exemple_claude(nom):
    """Aide de Claude activée : planche d'exemples de cet enregistrement validé
    (aide_claude.py), faite à part pendant que la vidéo existe encore."""
    try:
        import aide_claude
        if not aide_claude.active():
            return
        import subprocess
        import sys
        opts = {"start_new_session": True} if os.name != "nt" else \
            {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
        subprocess.Popen([sys.executable, os.path.join(matin.ROOT, "aide_claude.py"),
                          "exemple", nom], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True, **opts)
    except Exception:
        pass


def _copie_apres_validation(nom, video, choix):
    """Copie du détecteur déjà faite (sans pubs ou à chapitres) : refaite
    (en file), effacée ou gardée, selon le choix de l'utilisateur. Sans choix (page
    d'avant le 2026-12-18) : une copie à chapitres est refaite, une copie sans
    pubs gardée. Une erreur ici n'annule pas la validation, elle est rendue à
    la page."""
    import coupure
    try:
        e = coupure.etat_copie(nom, video)
        if not e:
            return None
        mode = {"mode": e["mode"]} if e.get("mode") == "chapitre" else {}
        if choix is None and mode:
            choix = "refaire"
        if choix == "effacer":
            return dict(coupure.effacer_copie(nom), **mode)
        if choix != "refaire":
            return dict({"etat": "gardée"}, **mode)
        if e["a_jour"]:
            return dict({"etat": "à jour"}, **mode)
        return coupure.demander_refaire(nom, video, validation=True)
    except Exception as ex:
        return {"etat": "erreur", "raison": f"{type(ex).__name__} : {ex}"}


# ------------------------------------------------------------ révisions
def revisions():
    """Révisions par chaîne (actives et retirées), profils, repères."""
    metas = _metas()
    bilan, ordre = {}, {}
    if os.path.exists(matin.BILAN):
        import csv
        with open(matin.BILAN, encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f, delimiter=";"):
                if row.get("outil") == "detecteur":
                    bilan[row["fichier"]] = row
                    ordre[row["fichier"]] = len(ordre)
    archive = donnees._index_archive()
    ret = _ret_dir()
    chaines = {}
    for n, m in metas.items():
        actif = m.get("verite") and os.path.exists(os.path.join(matin.VER, n + ".VPrj"))
        retire = os.path.exists(os.path.join(ret, n + ".VPrj"))
        if not (actif or retire):
            continue
        tag = m.get("channel", "")
        b = bilan.get(n, {})
        v = donnees.trouver_video(n, m, archive)
        temps = None
        if b:
            try:
                temps = progression.temps(b, detect.read_vprj(
                    os.path.join(matin.VER if actif else ret, n + ".VPrj")))
            except Exception:             # projet illisible : colonne vide
                pass
        chaines.setdefault(tag, []).append({
            "nom": n, "groupe": detect.group_of(m.get("video", "")) or "",
            "etat": "active" if actif else "retirée",
            "retiree_le": m.get("retiree", ""),
            "integree_le": b.get("date", ""),
            "exactes": b.get("exactes"), "limites": b.get("limites"),
            "temps": temps,
            "video": bool(v)})
    out = []
    prog = progression.par_chaine()
    try:
        import emissions
    except Exception:
        emissions = None
    for tag in sorted(chaines):
        p = matin.load_profile(tag) or {}
        em = []
        if emissions:
            try:
                em = emissions.emissions_chaine(tag, metas)
            except Exception:
                em = []
        out.append({
            "chaine": tag, "profil": _score_profil(tag),
            "progression": prog.get(tag),
            "groupes": p.get("groupes", {}),
            "revisions": sorted(    # ordre des validations
                chaines[tag], key=lambda r: (r["integree_le"], ordre.get(r["nom"], 0), r["nom"])),
            "reperes": reperes(tag), "emissions": em})
    return out


def regler_emission(tag, groupe, fmt):
    """Écran Gestion : format d'une émission ; gabarit refait au prochain recalcul."""
    import emissions
    with _verrou:
        change = emissions.regler(tag, groupe, fmt)
    res = _differer(tag) if change else {"chaine": tag, "echeance": None}
    res["change"] = change
    for n in list(donnees._charges):           # l'outil rejuge les pauses suspectes
        donnees.oublier(n)
    return res


def regler_regle(tag, groupe, bumpers=None, generique=None):
    """Écran Gestion : règle de validation d'une émission (bumpers, générique).
    Aide à l'usager seulement : aucun recalcul."""
    import emissions
    with _verrou:
        change = emissions.regler_regle(tag, groupe, bumpers or None, generique or None)
    for n in list(donnees._charges):           # l'en-tête d'un enregistrement ouvert la montre
        donnees.oublier(n)
    return {"chaine": tag, "echeance": None, "change": change, "regle": True}


def regler_special(nom, special):
    """Écran Gestion ou page : épisode spécial (hors gabarit) ou non."""
    with _verrou:
        p = os.path.join(matin.MES, nom + ".json")
        meta = matin.load_json(p, {})
        if special:
            meta["special"] = True
        else:
            meta.pop("special", None)
        matin.save_json(p, meta)
    donnees.oublier(nom)
    return _differer(meta.get("channel", ""))


def retirer(nom):
    with _verrou:
        meta = matin.load_json(os.path.join(matin.MES, nom + ".json"), {})
        src = os.path.join(matin.VER, nom + ".VPrj")
        if not os.path.exists(src):
            raise ValueError("révision introuvable dans verites")
        for ext in (".VPrj", ".edl.comskip"):
            p = os.path.join(matin.VER, nom + ext)
            if os.path.exists(p):
                shutil.move(p, os.path.join(_ret_dir(), nom + ext))
        meta["verite"] = False
        meta["retiree"] = datetime.date.today().isoformat()
        matin.save_json(os.path.join(matin.MES, nom + ".json"), meta)
        return _differer(meta.get("channel", ""))


def remettre(nom):
    with _verrou:
        meta = matin.load_json(os.path.join(matin.MES, nom + ".json"), {})
        src = os.path.join(_ret_dir(), nom + ".VPrj")
        if not os.path.exists(src):
            raise ValueError("révision retirée introuvable")
        for ext in (".VPrj", ".edl.comskip"):
            p = os.path.join(_ret_dir(), nom + ext)
            if os.path.exists(p):
                shutil.move(p, os.path.join(matin.VER, nom + ext))
        meta["verite"] = True
        meta.pop("retiree", None)
        matin.save_json(os.path.join(matin.MES, nom + ".json"), meta)
        return _differer(meta.get("channel", ""))


# ------------------------------------------------------------ repères
REPERE_INUTILISE_JOURS = 60   # Gestion : repère signalé s'il n'a pas servi depuis


def reperes(tag):
    out = []
    # date de dernière utilisation (detect.noter_utilisation), notée à chaque détection
    util = matin.load_json(os.path.join(detect.REPERES_DIR, "utilisation.json"), {})
    aujourd = datetime.date.today()

    def jours(date):
        try:
            return (aujourd - datetime.date.fromisoformat(date)).days
        except (TypeError, ValueError):
            return None
    for etat, dossier in (("actif", detect.REPERES_DIR), ("désactivé", _des_dir())):
        for p in sorted(glob.glob(os.path.join(dossier, glob.escape(tag) + "-*.npz"))):
            import numpy as np
            z = np.load(p, allow_pickle=False)
            info = {k: str(z[k]) for k in ("type", "mode", "role", "serie",
                                            "serie_debut") if k in z.files}
            if "mean" in z.files:
                info["duree_s"] = round(len(z["mean"]) / float(z["fps"]) if "fps" in z.files
                                        else len(z["mean"]) / 29.97, 2)
            if "fps" in z.files:
                info["cadence"] = detect.cadence(float(z["fps"]))
            nom = os.path.basename(p)[len(tag) + 1:-4]
            vu = util.get(f"{tag}-{nom}")
            info["utilisation"] = None if nom.startswith("auto-") else {
                "vu": vu, "jours": jours(vu), "suivi": util.get("_debut"),
                "suivi_jours": jours(util.get("_debut")), "seuil": REPERE_INUTILISE_JOURS}
            out.append({"fichier": os.path.basename(p), "etat": etat, "nom": nom, **info})
    return out


def _bouger_repere(fichier, vers_desactives):
    with _verrou:
        if os.path.basename(fichier) != fichier or not fichier.endswith(".npz"):
            raise ValueError("nom de repère invalide")
        a, b = (detect.REPERES_DIR, _des_dir()) if vers_desactives else \
            (_des_dir(), detect.REPERES_DIR)
        src = os.path.join(a, fichier)
        if not os.path.exists(src):
            raise ValueError("repère introuvable")
        base = fichier[:-4]
        for p in glob.glob(os.path.join(a, glob.escape(base) + ".*")):
            shutil.move(p, os.path.join(b, os.path.basename(p)))
        tag = fichier.split("-", 1)[0]
    return _differer(tag)


def desactiver_repere(fichier):
    return _bouger_repere(fichier, True)


def activer_repere(fichier):
    return _bouger_repere(fichier, False)


# ------------------------------------------------------------ ménage
def menage():
    """Mesures d'enregistrements jamais validés (ni actifs ni retirés)
    dont la vidéo n'existe plus : elles ne servent plus à rien."""
    archive = donnees._index_archive()
    ret = _ret_dir()
    out = []
    for n, m in _metas().items():
        if m.get("verite") or os.path.exists(os.path.join(matin.VER, n + ".VPrj")) \
                or os.path.exists(os.path.join(ret, n + ".VPrj")):
            continue
        if donnees.trouver_video(n, m, archive):
            continue
        npz = os.path.join(matin.MES, n + ".npz")
        taille = os.path.getsize(npz) if os.path.exists(npz) else 0
        out.append({"nom": n, "chaine": m.get("channel", ""),
                    "taille_mo": round(taille / 1e6, 1),
                    "video": m.get("video", "")})
    return sorted(out, key=lambda r: r["nom"])


def effacer_mesures(noms):
    """Efface les mesures (.npz, .json) des enregistrements donnés, s'ils
    sont toujours dans la liste du ménage (jamais validés, vidéo absente)."""
    with _verrou:
        permis = {r["nom"] for r in menage()}
        faits, refuses = [], []
        for n in noms:
            if n not in permis:
                refuses.append(n)
                continue
            for ext in (".npz", ".json"):
                p = os.path.join(matin.MES, n + ext)
                if os.path.exists(p):
                    os.remove(p)
            shutil.rmtree(os.path.join(donnees.CACHE, donnees.nom_dossier(n)),
                          ignore_errors=True)
            donnees.oublier(n)
            faits.append(n)
        state = matin.load_json(matin.STATE, {})
        for n in faits:
            state.pop(n, None)
        matin.save_json(matin.STATE, state)
        return {"effaces": faits, "refuses": refuses}
