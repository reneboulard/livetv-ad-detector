"""Chemins et réglages du détecteur (étape 1 du plan Docker).

Tout vient de `config.json`, à côté de ce fichier (ou du fichier désigné par
la variable DETECTEUR_CONFIG). Il est FACULTATIF : sans lui, les valeurs par
défaut sont celles de l'installation Windows d'origine, et un fichier
partiel ne remplace que les clés qu'il contient. Les variables
d'environnement (%APPDATA%, $HOME) sont développées. `config.exemple.json`
liste les clés.
"""
import contextlib
import json
import os
import re
import sys
import time


def _sans_fenetre():
    """Windows, lancé sans console (pythonw.exe : tâche planifiée, ou Emby réglé
    par l'assistant de configuration) : chaque ffmpeg ouvrirait sa propre fenêtre.
    Tout programme lancé l'est alors sans fenêtre, et par python.exe, dont la
    console cachée sert aussi à ses propres enfants. Sans effet dans un terminal."""
    if os.name != "nt":
        return
    import ctypes
    import subprocess
    dossier, nom = os.path.split(sys.executable or "")
    if nom.lower() == "pythonw.exe" and os.path.isfile(os.path.join(dossier, "python.exe")):
        sys.executable = os.path.join(dossier, "python.exe")
    ctypes.windll.kernel32.GetConsoleWindow.restype = ctypes.c_void_p
    if ctypes.windll.kernel32.GetConsoleWindow() or hasattr(subprocess.Popen, "sans_fenetre"):
        return
    init = subprocess.Popen.__init__

    def lancer(self, *a, **k):
        k["creationflags"] = k.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW
        init(self, *a, **k)
    subprocess.Popen.__init__ = lancer
    subprocess.Popen.sans_fenetre = True


_sans_fenetre()

ROOT = os.path.dirname(os.path.abspath(__file__))
FICHIER = os.environ.get("DETECTEUR_CONFIG") or os.path.join(ROOT, "config.json")

DEFAUTS = {
    "enregistrements": "",           # là où Emby enregistre (à régler ; installation : déduit d'Emby)
    "bibliotheque": "",              # destination des exports sans pubs (vide : bibliothèques d'Emby)
    # Bibliothèques proposées à l'export : [{"nom", "type": films|series|tous,
    # "dossiers": [...]}]. Vide : celles d'Emby (programdata\root\default),
    # sinon « bibliotheque » seule.
    "bibliotheques": [],
    # Dossiers où Emby enregistre (séries, films), lus par l'assistant de
    # configuration (⚙ Gestion -> Emby). Vide : déduits des minuteries.
    "enregistrements_emby": [],
    "emby_url": "http://localhost:8096",   # adresse d'Emby pour l'assistant de configuration
    # Langue de l'interface : "auto" (navigateur pour la page, système ailleurs ;
    # anglais si cette langue n'a pas de fichier dans langues/) ou un code fixe ("fr", "en").
    "langue": "auto",
    "archive": "",                   # vidéos mises de côté (facultatif)
    "emby": os.path.join(os.environ.get("APPDATA", ""), "Emby-Server"),
    "ffmpeg": "",                    # vide : celui d'Emby, sinon celui du PATH
    "ffprobe": "",                   # vide : à côté de ffmpeg
    "chaines": [],                   # indicatifs connus (assistant) ; vide : tout indicatif
    # Chaînes où la grille publicitaire de 15 s est validée (CBFT, Radio-Canada :
    # 166 limites exactes sur 252 avec, 144 sans). Ne s'applique qu'aux chaînes nommées.
    "grille_chaines": ["CBFT"],
    "dossiers_films": ["Films", "Movies"],
    "dossiers_series": ["Series"],
    # Options (true / false). Par défaut actives sous Windows, inactives ailleurs.
    "videoredo": os.name == "nt",    # export et réparation QSF par VideoReDo
    "assistant": os.name == "nt",    # panneau « Claude » de l'outil
    "vprj": os.name == "nt",         # écrire le .VPrj à côté de la vidéo
    # Dossier « à effacer ». Vide : corbeille de Windows ; hors de Windows,
    # <enregistrements>/_a_effacer. Vidé après `corbeille_jours` (0 : jamais).
    "corbeille": "",
    "corbeille_jours": 7,
    # Post-traitement (postprocess.py)
    "chemins": [],                   # [[chemin vu par Emby, chemin d'ici], ...]
    "demandes": "",                  # file des demandes ; vide : <détecteur>/demandes
    "journal": "",                   # vide : celui d'Emby, sinon <détecteur>/journaux
    "journal_nom": "detecteur",      # fichier AAAA-MM-JJ_<nom>.txt du journal
    # chaîne sans apprentissage (detect.profil_defaut, pauses_suspectes) : délai
    # du logo sans profil ; pause intérieure plus courte = hors du .edl tant que
    # la chaîne n'a pas de bornes apprises (0 : désactivé)
    "delai_logo_defaut": 4.0,
    "pause_min_defaut": 120.0,
    "reparation_auto": True,         # QSF d'un flux abîmé (si « videoredo »)
    # Dossier des scripts de l'utilisateur (scripts_usager.py) ; vide : <code>/scripts.
    # Jamais lu dans reglages-outil.json, que l'outil web peut écrire.
    "scripts": "",
    "synchro": False,                # copier affiches et .nfo vers la bibliothèque
    "synchro_exclusions": [],        # émissions jamais copiées vers la bibliothèque
    # Recalcul des profils après validation (recalcul.py)
    "recalcul_delai_min": 30,        # après la dernière validation de la chaîne
    "recalcul_avant": "17:00",       # au plus tard ; « jamais » : pas d'heure limite
    # Export par ffmpeg (conversion H.264) : qualité (plus petit = meilleur) et vitesse
    "export_crf": 21,                # profil « x264 »
    "export_preset": "veryfast",
    # Profils d'encodage de l'export par ffmpeg : {nom: {encodeur, options, description}}.
    # S'ajoutent à ceux du code (x264, nvenc, qsv) ou les remplacent. Une
    # modification faite dans l'outil n'est enregistrée qu'après un test réussi.
    "export_profils": {},
    "export_profil": "auto",         # profil par défaut ; « auto » : nvenc s'il marche, sinon x264
    "vaapi_peripherique": "/dev/dri/renderD128",   # profils VA-API (Linux, AMD ou Intel)
    # Coupure automatique des pubs après l'analyse (coupure.py) : « non » ;
    # « a_cote » : copie sans pubs à côté de l'original ; « remplacer » : la copie
    # vérifiée remplace l'original (qui part à la corbeille ou dans « à effacer ») ;
    # « chapitre » : rien n'est coupé, copie <nom> - chapitres.mkv sans réencodage avec un
    # chapitre au début de chaque segment d'émission (chapitres.py).
    "coupe_auto": "non",
    # Aide de Claude à la détection (aide_claude.py) : au plus 8 limites douteuses par
    # heure de vidéo soumises à Claude (Opus), avec l'abonnement Claude ou une clé API.
    "claude_detection": False,
    "coupe_suffixe": " - sans pub",  # mode « a_cote » : <nom><suffixe>.mp4
    "chapitre_suffixe": " - chapitres",  # mode « chapitre » : <nom><suffixe>.mkv
    "coupe_profil": "",              # profil d'encodage ; vide : celui de l'export
    # Accès à l'outil web (outil\acces.py)
    "ecoute": "127.0.0.1",           # adresse d'écoute ; « 0.0.0.0 » : tout le réseau
    "port": 8765,
    "authentification": "auto",      # « auto » : exigée hors de 127.0.0.1 ; « oui » ; « non »
    "acces": "",                     # fichier du mot de passe ; vide : <détecteur>/acces.json
    "session_heures": 12,
    "hotes_permis": [],              # noms d'hôte acceptés sans authentification (en plus de localhost)
    "tls_certificat": "",            # HTTPS direct ; sinon, mettre un relais (Caddy, nginx) devant
    "tls_cle": "",
    # Dossier des données du détecteur (mesures, verites, profils, reperes, pubs,
    # fiches, demandes, journaux, bilan.csv, acces.json…). Vide : le dossier du code.
    "donnees": "",
}



def _js(cle, **params):
    """Avis écrit pendant la lecture des réglages : langue du système (le
    réglage « langue » n'est pas encore lu). Import différé : langues importe
    reglages."""
    import langues
    return langues.j_systeme(cle, **params)

def _lire(fichier=None):
    fichier = fichier or FICHIER
    try:
        with open(fichier, encoding="utf-8-sig") as f:
            lu = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as ex:
        # Un fichier présent mais illisible ne doit pas passer inaperçu :
        # on le dit, puis on continue avec les valeurs par défaut.
        print(_js("j.reglages.reglages_illisible_valeurs_par", a=fichier, b=ex))
        return {}
    if not isinstance(lu, dict):
        print(_js("j.reglages.reglages_n_est_pas", a=fichier))
        return {}
    out = {}
    for k, v in lu.items():
        if k not in DEFAUTS or v in ("", None, [], {}):
            continue
        if isinstance(DEFAUTS[k], dict) and not isinstance(v, dict):
            print(_js("j.reglages.reglages_doit_etre_un", a=k, b=f"{v!r}"))
            continue
        if isinstance(DEFAUTS[k], (bool, int)) and type(v) is not type(DEFAUTS[k]):
            print(_js("j.reglages.doit_etre_booleen" if isinstance(DEFAUTS[k], bool) else "j.reglages.doit_etre_nombre",
                      a=k, b=repr(v)))
            continue
        out[k] = v
    return out


def _env():
    """Réglages donnés par l'environnement : DETECTEUR_<CLÉ EN MAJUSCULES>
    (ex. DETECTEUR_DONNEES, DETECTEUR_ECOUTE). Priment sur config.json. Une
    liste s'écrit en JSON ('["a","b"]') ou séparée par des virgules."""
    out = {}
    for cle, defaut in DEFAUTS.items():
        v = os.environ.get("DETECTEUR_" + cle.upper(), "")
        if v == "":
            continue
        try:
            if isinstance(defaut, bool):
                out[cle] = v.strip().lower() in ("1", "true", "vrai", "oui", "on")
            elif isinstance(defaut, int):
                out[cle] = int(v)
            elif isinstance(defaut, list):
                out[cle] = json.loads(v) if v.lstrip().startswith("[") else [x.strip() for x in v.split(",") if x.strip()]
            elif isinstance(defaut, dict):
                out[cle] = json.loads(v)
                if not isinstance(out[cle], dict):
                    raise ValueError("objet JSON attendu")
            else:
                out[cle] = v
        except ValueError as ex:
            print(_js("j.reglages.reglages_detecteur_illisible_ignoree", a=cle.upper(), b=ex))
    return out


def _fichier_outil(valeurs):
    """Réglages écrits par l'outil quand config.json n'est pas modifiable
    (installation où le code appartient à root, conteneur) : dans les données."""
    d = valeurs.get("donnees") or ""
    base = os.path.abspath(os.path.expandvars(d)) if d else ROOT
    return os.path.join(base, "reglages-outil.json")


# Ordre : défauts < config.json < reglages-outil.json (écrit par l'outil) < environnement.
# (dict(…, **a, **b) plantait quand une clé était à la fois dans les deux.)
_conf, _env_v = _lire(), _env()
FICHIER_OUTIL = _fichier_outil({**DEFAUTS, **_conf, **_env_v})
_VALEURS = {**DEFAUTS, **_conf, **{k: v for k, v in _lire(FICHIER_OUTIL).items() if k != "scripts"},
            **_env_v}


def fichier_modifiable():
    """Fichier où l'outil écrit ses réglages : reglages-outil.json s'il existe
    déjà, ou si config.json (ou son dossier) n'est pas modifiable ; sinon config.json."""
    if os.path.exists(FICHIER_OUTIL):
        return FICHIER_OUTIL
    dossier = os.path.dirname(os.path.abspath(FICHIER))
    if _ecrivable(dossier) and (not os.path.exists(FICHIER) or _ecrivable(FICHIER)):
        return FICHIER
    return FICHIER_OUTIL


def _ecrivable(chemin):
    """Vrai essai d'écriture. Sous Windows, os.access ne lit que l'attribut
    « lecture seule », pas les droits (ACL) : « Program Files » passait pour
    modifiable et l'outil échouait sur la sauvegarde de config.json."""
    try:
        if os.path.isdir(chemin):
            f = os.path.join(chemin, f".essai-ecriture-{os.getpid()}")
            with open(f, "w"):
                pass
            os.remove(f)
        else:
            with open(chemin, "a"):
                pass
        return True
    except OSError:
        return False


def get(cle):
    v = _VALEURS[cle]
    if isinstance(v, str):
        return os.path.expandvars(v)
    if isinstance(v, dict):
        return json.loads(json.dumps(v))            # copie : l'appelant ne modifie rien
    return list(v) if isinstance(v, list) else v


def modifier_config(changements, sujet):
    """Écrit des clés dans config.json, ou dans reglages-outil.json des données
    quand config.json n'est pas modifiable (fichier_modifiable), les autres
    clés gardées telles quelles, après une sauvegarde datée, puis les applique
    sans redémarrer. Une clé imposée par l'environnement reste imposée : refusé.
    Renvoie le fichier écrit."""
    FICHIER = fichier_modifiable()      # noqa: N806 (nom local, même rôle)
    os.makedirs(os.path.dirname(os.path.abspath(FICHIER)), exist_ok=True)
    imposees = [k for k in changements if os.environ.get("DETECTEUR_" + k.upper(), "")]
    if imposees:
        raise ValueError("réglage imposé par l'environnement : "
                         + ", ".join("DETECTEUR_" + k.upper() for k in imposees))
    try:
        with open(FICHIER, encoding="utf-8-sig") as f:
            brut = json.load(f)
    except FileNotFoundError:
        brut = {}
    if not isinstance(brut, dict):
        raise ValueError(f"{FICHIER} n'est pas un objet JSON")
    sauvegarde = f"{FICHIER}.bak-{time.strftime('%Y-%m-%d-%H%M%S')}-avant-{sujet}"
    if os.path.exists(FICHIER) and not os.path.exists(sauvegarde):
        import shutil
        shutil.copy2(FICHIER, sauvegarde)
    brut.update(changements)
    with ecriture(FICHIER, encoding="utf-8") as f:
        json.dump(brut, f, ensure_ascii=False, indent=2)
        f.write("\n")
    for k, v in changements.items():
        _VALEURS[k] = v if v not in ("", None, [], {}) else DEFAUTS[k]
    return FICHIER


def _convertir(p, de):
    """Remplace le début du chemin selon « chemins » (de : 0 = Emby -> ici)."""
    for paire in get("chemins"):
        source, cible = paire[de], paire[1 - de]
        s = source.replace("\\", "/").rstrip("/")
        q = p.replace("\\", "/")
        if q.lower().startswith(s.lower() + "/"):
            sep = "\\" if "\\" in cible or re.match(r"[A-Za-z]:", cible) else "/"
            return cible.rstrip("\\/") + sep + q[len(s) + 1:].replace("/", sep)
    return p


def vers_local(p):
    """Chemin vu par Emby -> chemin d'ici."""
    return _convertir(p, 0) if p else p


def vers_emby(p):
    """Chemin d'ici -> chemin vu par Emby (et par VideoReDo)."""
    return _convertir(p, 1) if p else p


def dossier_journal():
    if get("journal"):
        return get("journal")
    d = emby_data("logs")
    # Données d'Emby montées en lecture seule (conteneur) : le journal irait nulle part
    return d if os.path.isdir(d) and os.access(d, os.W_OK) else donnees("journaux")


@contextlib.contextmanager
def ecriture(chemin, mode="w", **options):
    """Écrit un fichier d'un seul coup (temporaire, puis renommage) : une
    analyse qui le lit pendant un recalcul voit l'ancien ou le nouveau."""
    tmp = f"{chemin}.tmp{os.getpid()}"
    try:
        with open(tmp, mode, **options) as f:
            yield f
        for essai in range(40):
            try:
                os.replace(tmp, chemin)
                break
            except PermissionError:          # Windows : lecture en cours
                if essai == 39:
                    raise
                time.sleep(0.25)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


@contextlib.contextmanager
def verrou(chemin, attendre=False):
    """Verrou entre processus, libéré par le système en cas d'arrêt brutal.
    Donne False s'il est pris et qu'on n'attend pas."""
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    with open(chemin, "a+") as f:
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                pris = True
                break
            except OSError:
                pris = False
                if not attendre:
                    break
                time.sleep(0.2)
        yield pris


def donnees(*parties):
    """Dossier ou fichier des données du détecteur (réglage « donnees »)."""
    base = os.path.abspath(os.path.expandvars(get("donnees"))) if get("donnees") else ROOT
    return os.path.join(base, *parties)


def donnees_outil(*parties):
    """Données propres à l'outil web : <données>/outil/…, ou outil/… à côté du
    code quand « donnees » est vide (comme avant)."""
    return donnees("outil", *parties)


def emby_data(*parties):
    """Fichier du dossier de données d'Emby. Sous Windows, <Emby-Server>\\programdata ;
    un Emby Linux (/var/lib/emby) ou la configuration de l'image Docker d'Emby
    (/config) n'ont pas ce sous-dossier : réglage « emby » pris tel quel."""
    base = get("emby")
    p = os.path.join(base, "programdata")
    if not os.path.isdir(p) and any(os.path.isdir(os.path.join(base, x)) for x in ("config", "data", "root")):
        p = base
    return os.path.join(p, *parties)


def ffmpeg():
    if get("ffmpeg"):
        return get("ffmpeg")
    p = os.path.join(get("emby"), "system", "ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    return p if os.path.exists(p) else "ffmpeg"


def ffprobe():
    if get("ffprobe"):
        return get("ffprobe")
    f = ffmpeg()
    p = os.path.join(os.path.dirname(f), "ffprobe" + os.path.splitext(f)[1])
    return p if os.path.dirname(f) and os.path.exists(p) else "ffprobe"
