"""Post-traitement d'un enregistrement (étape 3 du plan Docker), sans
PowerShell ni Comskip : mesure, détection, .edl (et .VPrj si l'option est
active), avec une file de demandes traitées une à une.

Usage :
  python postprocess.py <video> [chaîne] [canal]   ajoute à la file et la traite
                                                   (appel direct par Emby)
  python postprocess.py ajouter <video> [chaîne] [canal]   ajoute seulement
  python postprocess.py traiter                    vide la file, puis s'arrête
  python postprocess.py surveiller                 service : traite sans cesse
Option : --sans-synchro

La file est le dossier « demandes » (réglage). Une demande est un petit fichier
.json {"video", "chaine", "canal"} ou un .txt de trois lignes (vidéo, chaîne,
canal), tel que le dépose un script côté Emby. Les chemins vus par Emby sont
convertis avec le réglage « chemins ».
"""
import fnmatch
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "lib"))
import reglages   # noqa: E402
import langues  # noqa: E402
from langues import j as _j, jr as _jr  # noqa: E402

# Limites par étape (min). Observé : mesure 2,7 min (max 6,9), détection : quelques secondes.
LIMITE_MESURE = 45
LIMITE_DETECTION = 15
LIMITE_REPARATION = 150          # reparer.py a sa propre surveillance
LIMITE_COUPURE = 180             # conversion et vérification d'un long film en x264
ESSAIS_MAX = 2                   # demande interrompue (arrêt brutal) : reprise une fois
PAUSE_SURVEILLANCE = 30          # s
# Fichiers jamais copiés par la synchronisation des métadonnées
SYNCHRO_IGNORES = ["*.txt", "*.mp4", "*.vprj", "*.edl", "*.edl.comskip", "*.bak", "*.bak-*",
                   "*.ts", "*.mkv", "*.srt", "*.csv", "*.ffmeta", "*_remux.nfo"]


# ---------------------------------------------------------------- journal
def journal(message, niveau="INFO"):
    ligne = f"{time.strftime('%Y-%m-%d %H:%M:%S')} [{niveau}] {message}"
    try:
        print(ligne, flush=True)
    except (OSError, UnicodeError, AttributeError):
        pass
    try:
        d = reglages.dossier_journal()
        os.makedirs(d, exist_ok=True)
        nom = reglages.get("journal_nom") or "detecteur"
        with open(os.path.join(d, time.strftime("%Y-%m-%d") + "_" + nom + ".txt"), "a",
                  encoding="utf-8") as f:
            f.write(ligne + "\n")
    except OSError:
        pass


# ---------------------------------------------------------------- processus
def _tuer(p):
    """Arrête un processus et ses enfants (ffmpeg)."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
    else:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            p.kill()


def _resume(lignes):
    """Lignes de résumé d'un sous-processus (étiquette « JOURNAL : » de
    langues.jr), sans l'étiquette."""
    n = len(langues.ETIQUETTE)
    return [l[n:] for l in lignes if l.startswith(langues.ETIQUETTE)]


def lancer(script, arguments, limite_min, etape):
    """(lignes de sortie, code, bloqué)"""
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    env[langues.ETIQUETER] = "1"      # lignes de résumé marquées « JOURNAL : » (langues.jr)
    with tempfile.TemporaryFile() as sortie:
        p = subprocess.Popen([sys.executable, os.path.join(ROOT, script)] + arguments,
                             stdout=sortie, stderr=subprocess.STDOUT, env=env,
                             start_new_session=os.name != "nt")
        bloque = False
        try:
            p.wait(timeout=limite_min * 60)
        except subprocess.TimeoutExpired:
            bloque = True
            _tuer(p)
            try:
                p.wait(timeout=30)
            except subprocess.TimeoutExpired:
                pass
            journal(_j("j.post.bloque_apres_min_arrete", a=etape, b=limite_min), "ERROR")
        sortie.seek(0)
        lignes = sortie.read().decode("utf-8", "replace").splitlines()
    return lignes, p.returncode, bloque


def _recent(chemin, depuis):
    return os.path.exists(chemin) and os.path.getmtime(chemin) >= depuis - 2


def _retirer(chemin, depuis):
    """Efface un fichier à moitié écrit par l'étape qui vient d'échouer."""
    if _recent(chemin, depuis):
        try:
            os.remove(chemin)
        except OSError:
            pass


# ---------------------------------------------------------------- traitement
def indicatif(chaine):
    """Indicatif de chaîne tel qu'il sert dans les noms de fichiers (profils,
    repères) : « CBFT-DT » -> « CBFT ». Emby donne parfois des noms avec des
    espaces ou des barres (« 5.1 ABC/HD ») : seuls lettres, chiffres, point,
    tiret et soulignement restent."""
    t = re.sub(r"-(DT|HD|SD)$", "", (chaine or "").strip())
    return re.sub(r"[^A-Za-z0-9._-]+", "_", t).strip("._")[:40]


def traiter_video(video, chaine="", canal="", synchro=True):
    """Analyse un enregistrement. Renvoie True si le .edl a été produit."""
    import detect
    import matin
    journal(_j("j.post.demarrage_traitement_pour", a=video))
    if not os.path.isfile(video):
        journal(_j("j.post.fichier_video_introuvable_reglage", a=video), "ERROR")
        return False
    base = os.path.splitext(video)[0]
    nom = os.path.basename(base)
    tag = indicatif(chaine)
    journal(_j("j.post.chaine_canal", a=chaine, b=canal))
    vprj, edl = base + ".VPrj", base + ".edl"

    # Un projet déjà validé n'est jamais écrasé
    valide = matin.projet_valide(nom, video)
    if valide:
        if os.path.normcase(valide) == os.path.normcase(vprj):
            try:
                shutil.copy2(vprj, vprj + ".bak")
            except OSError as ex:
                journal(_j("j.post.copie_projet_valide_impossible", a=ex), "WARNING")
        journal(_j("j.post.projet_deja_valide_conserve", a=valide))

    videoredo = os.name == "nt" and reglages.get("videoredo")
    if videoredo and reglages.get("reparation_auto") and not valide:
        sortie, code, _ = lancer(os.path.join("outil", "reparer.py"), ["auto", video],
                                 LIMITE_REPARATION, _j("j.post.etape_reparation"))
        for l in sortie:
            if l.startswith("REPARER : "):
                journal(_j("j.post.reparation", a=l[10:]))
        if code != 0:
            journal(_j("j.post.reparation_echec_code_traitement", a=code),
                    "WARNING")

    npz = os.path.join(reglages.donnees("mesures"), nom + ".npz")
    os.makedirs(os.path.dirname(npz), exist_ok=True)
    debut = time.time()
    journal(_j("j.post.detecteur_mesure_video"))
    sortie, code, bloque = lancer("measure.py", [video, npz, reglages.ffmpeg()],
                                  LIMITE_MESURE, _j("j.post.etape_mesure"))
    for l in _resume(sortie):
        journal(_j("j.post.detecteur", a=l))
    if bloque or code != 0 or not _recent(npz, debut):
        _retirer(npz, debut) if bloque else None
        journal(_j("j.post.mesure_echouee", a=_j("j.post.limite_temps") if bloque else f"code {code}"), "ERROR")
        for l in sortie[-8:]:
            journal(_j("j.post.detecteur_2", a=l[len(langues.ETIQUETTE):] if l.startswith(langues.ETIQUETTE) else l), "ERROR")
        return False

    # Fiche de l'enregistrement (bilan, calibration) ; garde ce qu'elle avait déjà
    fiche = npz[:-4] + ".json"
    meta = matin.load_json(fiche, {})
    meta.update(video=video, channel=tag, channel_number=str(canal or ""))
    matin.save_json(fiche, meta)

    args = [npz, edl, "--video", video]
    if tag:
        args += ["--profile", tag]
    if not valide:
        args += ["--vprj", vprj]          # ignoré si l'option « vprj » est désactivée
    debut = time.time()
    sortie, code, bloque = lancer("detect.py", args, LIMITE_DETECTION, _j("j.post.etape_detection"))
    for l in _resume(sortie):
        journal(_j("j.post.detecteur", a=l))
    ok = not bloque and code == 0 and _recent(edl, debut)
    if not ok:
        if bloque:
            _retirer(edl, debut)
            if not valide:
                _retirer(vprj, debut)
        journal(_j("j.post.detection_echouee", a=_j("j.post.limite_temps") if bloque else f"code {code}"), "ERROR")
        for l in sortie[-8:]:
            journal(_j("j.post.detecteur_2", a=l[len(langues.ETIQUETTE):] if l.startswith(langues.ETIQUETTE) else l), "ERROR")
    elif valide:
        with open(edl, "w", encoding="utf-8") as f:
            f.writelines(f"{s:.2f}\t{e:.2f}\t3\n" for s, e in detect.read_vprj(valide))
        journal(_j("j.post.detecteur_edl_aligne_sur"))
    if ok:
        journal(_j("j.post.fichiers_produits", a=edl, b=f' / {vprj}' if os.path.exists(vprj) else ''))

    # Coupure automatique des pubs (réglage « coupe_auto », coupure.py) : seulement
    # après une détection réussie ; l'original n'est remplacé que par une copie vérifiée.
    if ok and reglages.get("coupe_auto") in ("a_cote", "remplacer", "chapitre"):
        sortie, code, bloque = lancer("coupure.py", [video], LIMITE_COUPURE, _j("j.post.etape_coupure"))
        for l in sortie:
            # étiquettes fixes de coupure.py : « Coupure : » (info), « Coupure ! : » (avertissement)
            if l.startswith("Coupure : "):
                journal(_j("j.post.coupure_ligne", a=l[10:]))
            elif l.startswith("Coupure ! : "):
                journal(_j("j.post.coupure_ligne", a=l[12:]), "WARNING")
        if code != 0 and not bloque:
            for l in sortie[-6:]:
                journal(_j("j.post.coupure", a=l), "ERROR")

    if videoredo:
        sortie, _, _ = lancer(os.path.join("outil", "reparer.py"), ["menage"], 15, _j("j.post.etape_menage"))
        for l in sortie:
            if l.startswith("REPARER : "):
                journal(l[10:])
    if synchro and reglages.get("synchro"):
        try:
            n = synchroniser(video)
            journal(_j("j.post.synchronisation_metadonnees_fichier_copie", a=n))
        except OSError as ex:
            journal(_j("j.post.synchronisation_impossible", a=ex), "WARNING")
    return ok


def synchroniser(video):
    """Copie vers la bibliothèque les fichiers d'accompagnement (affiches,
    .nfo…) plus récents, comme le faisait robocopy : tout le dossier des séries
    (sans les émissions exclues) ou le seul dossier du film."""
    if not reglages.get("enregistrements") or not reglages.get("bibliotheque"):
        return 0
    src = os.path.abspath(reglages.get("enregistrements"))
    dst = os.path.abspath(reglages.get("bibliotheque"))
    dossier = os.path.dirname(os.path.abspath(video))
    rel = os.path.relpath(dossier, src)
    if rel == "." or rel.startswith(".."):
        return 0
    exclues = [e.lower() for e in reglages.get("synchro_exclusions")]
    exclue = lambda n: any(e in n.lower() for e in exclues)
    premier = rel.split(os.sep)[0]
    series = premier.lower() in [d.lower() for d in reglages.get("dossiers_series")]
    ignores = SYNCHRO_IGNORES + (["*thumb.jpg"] if series else [])
    # fiches et vignettes qu'Emby écrit pour les copies du détecteur (« - sans pub », « - chapitres »)
    ignores += ["*" + x.lower() + e for x in (reglages.get("coupe_suffixe"), reglages.get("chapitre_suffixe"))
                if x for e in (".*", "-*")]
    if series:
        if any(exclue(p) for p in rel.split(os.sep)[1:]):
            return 0
        dossier = os.path.join(src, premier)
    n = 0
    for racine, sous, fichiers in os.walk(dossier):
        if series:
            sous[:] = [s for s in sous if not exclue(s)]
        for f in fichiers:
            if any(fnmatch.fnmatch(f.lower(), m) for m in ignores):
                continue
            a = os.path.join(racine, f)
            b = os.path.join(dst, os.path.relpath(a, src))
            if os.path.exists(b) and os.path.getmtime(b) + 2 >= os.path.getmtime(a):
                continue
            os.makedirs(os.path.dirname(b), exist_ok=True)
            shutil.copy2(a, b)
            n += 1
    return n


# ---------------------------------------------------------------- file
def dossier_demandes():
    return reglages.get("demandes") or reglages.donnees("demandes")


DOUBLON_MIN = 10                 # même vidéo redemandée moins de 10 min après la fin : ignorée
HISTORIQUE_MAX = 1000            # lignes gardées dans demandes/historique.jsonl


def _cle(video):
    """Vidéo comparable d'une demande à l'autre (chemin d'Emby converti, casse)."""
    try:
        v = reglages.vers_local(str(video))
    except Exception:                       # noqa: BLE001
        v = str(video)
    return os.path.normcase(os.path.abspath(v))


def _historique():
    return os.path.join(dossier_demandes(), "historique.jsonl")


def noter(evenement, **champs):
    """Ajoute une ligne à l'historique des demandes (jamais bloquant)."""
    try:
        p = _historique()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        ligne = dict(evenement=evenement, date=time.strftime("%Y-%m-%dT%H:%M:%S"), **champs)
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(ligne, ensure_ascii=False) + "\n")
        if os.path.getsize(p) > 400 * HISTORIQUE_MAX:            # environ 2 fois la limite
            with open(p, encoding="utf-8") as f:
                lignes = f.readlines()[-HISTORIQUE_MAX:]
            with reglages.ecriture(p, encoding="utf-8") as f:
                f.writelines(lignes)
    except OSError:
        pass


def historique(n=200):
    """Les n dernières lignes de l'historique (les plus récentes à la fin)."""
    try:
        with open(_historique(), encoding="utf-8") as f:
            lignes = f.readlines()[-n:]
    except OSError:
        return []
    out = []
    for l in lignes:
        try:
            out.append(json.loads(l))
        except ValueError:
            pass
    return out


def doublon(video):
    """Demande déjà en file, en cours, ou terminée depuis moins de DOUBLON_MIN
    minutes pour cette vidéo : {"etat", "id"} ; sinon None. Évite un double
    traitement quand deux déclencheurs (post-traitement d'Emby et plugin)
    signalent le même enregistrement."""
    cle = _cle(video)
    d = dossier_demandes()
    for etat, chemins in (("en attente", en_attente()),
                          ("en cours", [os.path.join(d, "en_cours", n) for n in
                                        _lister(os.path.join(d, "en_cours"))])):
        for c in chemins:
            try:
                if _cle(lire_demande(c)["video"]) == cle:
                    return {"etat": etat, "id": os.path.splitext(os.path.basename(c))[0]}
            except (OSError, ValueError, KeyError):
                continue
    limite = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - DOUBLON_MIN * 60))
    for h in reversed(historique()):
        if h.get("date", "") < limite:
            break
        if h.get("evenement") == "fin" and h.get("resultat") == "ok" and _cle(h.get("video", "")) == cle:
            return {"etat": "terminée", "id": h.get("id")}
    return None


def _lister(d):
    try:
        return [n for n in os.listdir(d) if n.lower().endswith((".json", ".txt"))]
    except OSError:
        return []


def deposer(video, chaine="", canal="", forcer=False, source=""):
    """Ajoute une demande à la file (écrite d'un seul coup). Une demande en
    double (voir doublon) n'est pas ajoutée, sauf `forcer` : renvoie alors None."""
    if not forcer:
        dbl = doublon(video)
        if dbl:
            journal(_j("j.post.demande_double_ignoree", a=dbl['etat'], b=video))
            noter("doublon", id=dbl.get("id"), video=str(video), source=source)
            return None
    d = dossier_demandes()
    os.makedirs(d, exist_ok=True)
    nom = f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}.json"
    chemin = os.path.join(d, nom)
    with reglages.ecriture(chemin, encoding="utf-8") as f:
        json.dump({"video": video, "chaine": chaine, "canal": str(canal or ""),
                   "source": source}, f, ensure_ascii=False)
    noter("recue", id=nom[:-5], video=str(video), chaine=chaine, source=source)
    return chemin


def lancer_traitement():
    """Vide la file dans un processus à part (outil web, API). Sans effet si un
    traitement tourne déjà : il prendra la nouvelle demande (verrou de la file)."""
    opts = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                cwd=ROOT, close_fds=True)
    if os.name == "nt":
        opts["creationflags"] = 0x00000008 | 0x00000200 | 0x08000000  # détaché, sans fenêtre
    else:
        opts["start_new_session"] = True
    subprocess.Popen([sys.executable, os.path.join(ROOT, "postprocess.py"), "traiter"], **opts)


def lire_demande(chemin):
    with open(chemin, "rb") as f:
        brut = f.read()
    try:
        texte = brut.decode("utf-8-sig")
    except UnicodeDecodeError:
        texte = brut.decode("cp1252", "replace")
    if chemin.lower().endswith(".json"):
        q = json.loads(texte)
    else:
        l = [x.strip() for x in texte.splitlines()] + ["", "", ""]
        q = {"video": l[0], "chaine": l[1], "canal": l[2]}
    if not q.get("video"):
        raise ValueError("demande sans vidéo")
    return q


def en_attente():
    d = dossier_demandes()
    try:
        noms = [n for n in os.listdir(d) if n.lower().endswith((".json", ".txt"))]
    except OSError:
        return []
    chemins = [os.path.join(d, n) for n in noms]
    chemins = [c for c in chemins if os.path.isfile(c)]
    # un .txt déposé par un script peut être en cours d'écriture : 2 s de repos
    chemins = [c for c in chemins
               if c.lower().endswith(".json") or time.time() - os.path.getmtime(c) >= 2]
    return sorted(chemins, key=lambda c: (os.path.getmtime(c), c))


class Verrou:
    """Un seul traitement à la fois ; libéré par le système en cas d'arrêt brutal."""

    def __enter__(self):
        os.makedirs(dossier_demandes(), exist_ok=True)
        self.f = open(os.path.join(dossier_demandes(), ".verrou"), "a+")
        try:
            if os.name == "nt":
                import msvcrt
                self.f.seek(0)
                msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def __exit__(self, *a):
        self.f.close()                      # libère le verrou


def _ranger(chemin, sous_dossier):
    d = os.path.join(dossier_demandes(), sous_dossier)
    os.makedirs(d, exist_ok=True)
    cible = os.path.join(d, os.path.basename(chemin))
    os.replace(chemin, cible)
    return cible


def _reprendre_interrompues():
    d = os.path.join(dossier_demandes(), "en_cours")
    if not os.path.isdir(d):
        return
    for n in os.listdir(d):
        c = os.path.join(d, n)
        try:
            q = lire_demande(c)
        except (OSError, ValueError):
            _ranger(c, "echecs")
            continue
        if q.get("essais", 0) >= ESSAIS_MAX:
            journal(_j("j.post.demande_abandonnee_apres_essais", a=ESSAIS_MAX, b=q['video']), "ERROR")
            _ranger(c, "echecs")
        else:
            journal(_j("j.post.demande_interrompue_reprise", a=q['video']), "WARNING")
            os.replace(c, os.path.join(dossier_demandes(), n))


def traiter_demande(chemin, synchro=True):
    c = _ranger(chemin, "en_cours")
    try:
        q = lire_demande(c)
    except (OSError, ValueError) as ex:
        journal(_j("j.post.demande_illisible", a=ex, b=os.path.basename(c)), "ERROR")
        _ranger(c, "echecs")
        return False
    q["essais"] = q.get("essais", 0) + 1
    ident = os.path.splitext(os.path.basename(c))[0]
    noter("debut", id=ident, video=str(q["video"]), essai=q["essais"])
    c2 = os.path.splitext(c)[0] + ".json"
    with reglages.ecriture(c2, encoding="utf-8") as f:
        json.dump(q, f, ensure_ascii=False)
    if c2 != c:
        os.remove(c)
    try:
        ok = traiter_video(reglages.vers_local(q["video"]), q.get("chaine", ""),
                           q.get("canal", ""), synchro)
    except Exception as ex:                 # une demande ne doit pas arrêter la file
        journal(_j("j.post.erreur_traitement", a=type(ex).__name__, b=ex), "ERROR")
        ok = False
    if ok:
        os.remove(c2)
    else:
        _ranger(c2, "echecs")
    noter("fin", id=ident, video=str(q["video"]), resultat="ok" if ok else "echec")
    journal(_j("j.post.traitement_termine"))
    import scripts_usager                   # script « apres_analyse.py » de l'utilisateur, s'il existe
    # Chaîne et canal de la demande : pas encore dans la fiche si la mesure a échoué
    connus = {"chaine": indicatif(q.get("chaine", "")), "canal": str(q.get("canal") or "")}
    scripts_usager.declencher("analyse", reglages.vers_local(q["video"]), resultat="reussi" if ok else "echec",
                              **{k: v for k, v in connus.items() if v})
    return ok


def reprendre_si_libre(synchro=True):
    """Demande restée dans en_cours (arrêt brutal, conteneur ou machine
    redémarrés) sans autre demande en attente : vider() ne serait jamais
    appelé par le service. Si aucun traitement ne tient le verrou, elle est
    remise dans la file (ou abandonnée après ESSAIS_MAX), puis traitée."""
    if not _lister(os.path.join(dossier_demandes(), "en_cours")):
        return
    with Verrou() as libre:
        if not libre:                       # un traitement est en cours : rien d'interrompu
            return
        _reprendre_interrompues()
    if en_attente():
        vider(synchro)


def relancer_interrompues():
    """Pour le service de l'outil (Ubuntu, Windows, sans `surveiller`) : une
    demande restée dans en_cours sans aucun traitement en cours (post-traitement
    arrêté avec Emby qui redémarre, machine éteinte) est reprise tout de suite
    par un traitement détaché, lancé depuis le service de l'outil, donc hors
    du groupe de processus d'Emby. Rend True si un traitement a été lancé."""
    if not _lister(os.path.join(dossier_demandes(), "en_cours")):
        return False
    with Verrou() as libre:
        if not libre:                       # un traitement tourne : rien d'interrompu
            return False
    lancer_traitement()                     # vider() la remet dans la file (ESSAIS_MAX)
    return True


def vider(synchro=True):
    """Traite toutes les demandes en attente, sauf si un autre le fait déjà."""
    while True:
        with Verrou() as libre:
            if not libre:
                journal(_j("j.post.un_traitement_est_cours"))
                return
            _reprendre_interrompues()
            while True:
                f = en_attente()
                if not f:
                    break
                traiter_demande(f[0], synchro)
        if not en_attente():                # arrivée pendant la libération du verrou
            return


def main(argv):
    for flux in (sys.stdout, sys.stderr):
        try:
            flux.reconfigure(errors="replace")
        except (AttributeError, OSError):
            pass
    synchro = "--sans-synchro" not in argv
    a = [x for x in argv if x != "--sans-synchro"]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__)
        return 1
    if a[0] == "traiter":
        vider(synchro)
    elif a[0] == "surveiller":
        journal(_j("j.post.service_post_traitement_surveille", a=dossier_demandes()))
        import recalcul
        while True:
            reprendre_si_libre(synchro)     # demande interrompue, sans autre en attente
            if en_attente():
                vider(synchro)
            recalcul.assurer()              # recalculs en attente (redémarrage compris)
            time.sleep(PAUSE_SURVEILLANCE)
    elif a[0] == "ajouter":
        print(deposer(*a[1:4], source="ligne de commande") or _j("j.post.demande_double_ligne"))
    else:
        deposer(*a[0:3], source="post-traitement")
        vider(synchro)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
