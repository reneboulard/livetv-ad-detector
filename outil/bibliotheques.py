"""Bibliothèques de destination des exports, et ce qui accompagne la vidéo.

- Bibliothèques : réglage « bibliotheques » s'il est rempli, sinon celles
  d'Emby (base data/library.db, lue en lecture seule ; à défaut, ancien
  emplacement root/default/<nom>/options.xml), sinon la seule « bibliotheque ». Les dossiers d'enregistrement (réglage
  « enregistrements », dossiers d'enregistrement d'Emby dans livetv.xml) ne
  sont jamais proposés : on exporterait à côté de l'original.
- Chemin dans la bibliothèque : celui qu'Emby a donné à l'enregistrement,
  sans le dossier de type (« Series », « Films ») :
      <Série (année)>/Season N/<épisode>.mp4   ou   <Film (année)>/<film>.mp4
- Vérification d'une destination avant l'export : disque, dossier, écriture,
  espace libre, dossier manquant.
- Fichiers d'accompagnement (.nfo, affiches, vignettes) copiés après un
  export vérifié, sans jamais écraser. Jamais : .edl (ses temps ne valent
  plus sans les pubs), .srt (même raison), .VPrj, sauvegardes, vidéo.
"""
import os
import re
import shutil
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import reglages  # noqa: E402
import langues   # noqa: E402

ESSAI = os.environ.get("OUTIL_ESSAI", "")
IMAGES = (".jpg", ".jpeg", ".png", ".webp")
# Images et fiches d'un dossier de série, de saison ou de film (convention Emby/Kodi)
NOMS_DOSSIER = {"poster", "folder", "cover", "fanart", "backdrop", "banner", "logo", "clearlogo",
                "clearart", "landscape", "thumb", "disc", "discart"}
FICHES_DOSSIER = {"tvshow.nfo", "movie.nfo", "season.nfo"}
CONTENUS = {"movies": "films", "tvshows": "series", "": "tous", "mixed": "tous", "homevideos": "tous"}
SEP = re.compile(r"[\\/]+")


def _parties(p):
    return [x for x in SEP.split(p or "") if x]


def _norm(p):
    return os.path.normcase(os.path.normpath(os.path.abspath(p))) if p else ""


def _dans(parent, p):
    a, b = _norm(parent), _norm(p)
    return bool(a) and (b == a or b.startswith(a.rstrip("\\/") + os.sep))


# ---------------------------------------------------------------- Emby
def _livetv():
    """Dossiers d'enregistrement d'Emby (livetv.xml), vus d'ici."""
    out = []
    try:
        x = ET.parse(reglages.emby_data("config", "livetv.xml")).getroot()
        for tag in ("RecordingPath", "MovieRecordingPath", "SeriesRecordingPath"):
            e = x.find(tag)
            if e is not None and (e.text or "").strip():
                out.append((tag, reglages.vers_local(e.text.strip())))
    except (OSError, ET.ParseError):
        pass
    return out


def _minuteries():
    """Dossiers où Emby a réellement enregistré : au-dessus du dossier de
    l'émission (et de « Season N ») de chaque fichier des minuteries."""
    out = set()
    try:
        import emby
        idx, _ = emby._charger()
    except Exception:
        return []
    for k in idx:
        p = _parties(k)
        if len(p) < 3:
            continue
        n = 3 if re.fullmatch(r"(?i)season \d+|saison \d+|specials", p[-2]) and len(p) >= 4 else 2
        racine = k[:len(k) - len(os.sep.join(p[-n:]))].rstrip("\\/")
        if racine:
            out.add(racine)
    return sorted(out)


def dossiers_enregistrement():
    """Réglage « enregistrements », « archive », puis les dossiers d'Emby :
    ceux lus par l'assistant de configuration, sinon ceux des minuteries
    (livetv.xml n'est plus tenu à jour par Emby 4.10 : seulement à défaut)."""
    emby_d = reglages.get("enregistrements_emby") or _minuteries() or [p for _, p in _livetv()]
    d = [reglages.get("enregistrements"), reglages.get("archive")] + list(emby_d)
    if ESSAI:
        d.append(ESSAI)
    return [x for x in d if x]


def _emby_db():
    """Bibliothèques lues dans la base d'Emby (data/library.db, lecture seule) :
    dossiers de collection (MediaItems.type 4) et leurs LibraryOptions (JSON :
    ContentType, PathInfos). C'est là qu'Emby 4.10 les garde ; le dossier
    root/default peut être un reste périmé (constaté sous Windows). None si la
    base est absente ou illisible."""
    import json
    import sqlite3
    f = reglages.emby_data("data", "library.db")
    if not os.path.isfile(f):
        return None
    uri = "file:" + ("/" if os.name == "nt" else "") + os.path.abspath(f).replace("\\", "/")
    for mode in ("?mode=ro", "?mode=ro&immutable=1"):      # immutable : volume en lecture seule
        try:
            c = sqlite3.connect(uri + mode, uri=True, timeout=5)
            try:
                lignes = c.execute(
                    "select m.Name, x.Value from MediaItems m join ItemExtradata x on x.ItemId = m.Id "
                    "join ItemExtradataTypes t on t.ExtradataTypeId = x.ExtradataTypeId "
                    "where m.type = 4 and t.Name = 'LibraryOptions' order by m.Name").fetchall()
            finally:
                c.close()
            break
        except sqlite3.Error:
            lignes = None
    if lignes is None:
        return None
    out = []
    for n, v in lignes:
        try:
            o = json.loads(v.decode("utf-8") if isinstance(v, bytes) else v)
        except (ValueError, AttributeError):
            continue
        ct = (o.get("ContentType") or "").strip().lower()
        if ct not in CONTENUS:              # collections, listes de lecture, musique…
            continue
        dossiers = [reglages.vers_local(p["Path"].strip()) for p in o.get("PathInfos") or []
                    if (p.get("Path") or "").strip() and "%" not in p["Path"]]   # %AppDataPath% : interne
        out.append({"nom": n, "type": CONTENUS[ct], "dossiers": dossiers, "source": "Emby"})
    return out


def _emby():
    base = _emby_db()
    if base:
        return base
    racine = reglages.emby_data("root", "default")
    out = []
    try:
        noms = sorted(os.listdir(racine))
    except OSError:
        return out
    for n in noms:
        f = os.path.join(racine, n, "options.xml")
        try:
            x = ET.parse(f).getroot()
        except (OSError, ET.ParseError):
            continue
        ct = (x.findtext("ContentType") or "").strip().lower()
        if ct not in CONTENUS:              # collections, musique, livres, photos…
            continue
        dossiers = [reglages.vers_local(e.text.strip()) for e in x.iter("Path")
                    if (e.text or "").strip() and e.text.strip() != "/"]
        out.append({"nom": n, "type": CONTENUS[ct], "dossiers": dossiers, "source": "Emby"})
    return out


def liste():
    """Bibliothèques proposées : [{nom, type, dossiers, source}], dossiers
    d'enregistrement retirés. En mode essai, jamais celles d'Emby (vraies)."""
    conf = reglages.get("bibliotheques")
    if conf:
        libs = [{"nom": b.get("nom") or b["dossiers"][0], "type": b.get("type") or "tous",
                 "dossiers": list(b.get("dossiers") or []), "source": "config.json"} for b in conf]
    elif ESSAI:
        libs = [{"nom": "Essai", "type": "tous", "dossiers": [os.path.join(ESSAI, "export")],
                 "source": "mode essai"}]
    else:
        libs = _emby()
    if not libs and reglages.get("bibliotheque"):
        libs = [{"nom": "Bibliothèque", "type": "tous", "dossiers": [reglages.get("bibliotheque")],
                 "source": "réglage « bibliotheque »"}]
    enr = dossiers_enregistrement()
    out = []
    for b in libs:
        b["dossiers"] = [d for d in b["dossiers"]
                         if not any(_dans(e, d) or _dans(d, e) for e in enr)]
        if b["dossiers"]:
            out.append(b)
    return out


# ---------------------------------------------------------------- chemin relatif
def type_enregistrement(video, meta=None):
    """« films » ou « series » : minuterie d'Emby, sinon dossier d'enregistrement,
    sinon le chemin."""
    m = (meta or {}).get("emby") or {}
    if m.get("film"):
        return "films"
    if m.get("serie") or m.get("nouvelles"):
        return "series"
    for tag, d in _livetv():
        if tag != "RecordingPath" and _dans(d, video):
            return "films" if tag == "MovieRecordingPath" else "series"
    p = [x.lower() for x in _parties(video)]
    if any(f.lower() in p for f in reglages.get("dossiers_films")):
        return "films"
    if any(s.lower() in p for s in reglages.get("dossiers_series")) or \
            any(re.fullmatch(r"season \d+|saison \d+|specials", x) for x in p):
        return "series"
    return "series" if re.search(r"(?i)\bS\d{1,2}E\d{1,3}\b", os.path.basename(video)) else "films"


def relatif(video):
    """Parties du chemin de l'enregistrement sous sa bibliothèque, sans le
    dossier de type : ['Série (2014)', 'Season 9', 'x.ts']."""
    p = _parties(video)
    for d in sorted(dossiers_enregistrement(), key=len, reverse=True):
        if _dans(d, video):
            p = _parties(os.path.relpath(os.path.abspath(video), os.path.abspath(d)))
            break
    else:
        # Hors des dossiers d'enregistrement (vidéo déplacée) : Emby range
        # toujours un enregistrement dans le dossier de son émission.
        k = 3 if len(p) >= 3 and re.fullmatch(r"(?i)season \d+|saison \d+|specials", p[-2]) else 2
        p = p[-k:]
    types = {x.lower() for x in reglages.get("dossiers_films") + reglages.get("dossiers_series")}
    while len(p) > 1 and p[0].lower() in types:
        p = p[1:]
    return p


def destination(dossier_biblio, rel, ext=".mp4"):
    rel = list(rel)
    rel[-1] = os.path.splitext(rel[-1])[0] + ext
    return os.path.join(dossier_biblio, *rel)


def choix(video, orig, meta, ancienne):
    """Choix de bibliothèque pour cet enregistrement : [{nom, type, dossier,
    destination, disponible, existe_emission}], et l'indice proposé.
    Proposée : celle qui donne l'ancienne destination (enregistrements -> bibliotheque), sinon une
    du bon type qui a déjà le dossier de l'émission, sinon la première du bon type."""
    rel = relatif(orig or video)
    t = type_enregistrement(orig or video, meta)
    out = []
    for b in liste():
        for d in b["dossiers"]:
            dest = destination(d, rel)
            out.append({"nom": b["nom"], "type": b["type"], "source": b["source"], "dossier": d,
                        "destination": dest, "disponible": os.path.isdir(d),
                        "bon_type": b["type"] in (t, "tous"),
                        "existe_emission": len(rel) > 1 and os.path.isdir(os.path.join(d, rel[0]))})
    if not out:
        return [], -1, rel, t
    interne = reglages.emby_data()          # dossiers d'Emby lui-même (ai-suggestions…) : en dernier
    def rang(i):
        c = out[i]
        return (_norm(c["destination"]) != _norm(ancienne or ""), not c["disponible"],
                not c["bon_type"], not c["existe_emission"], _dans(interne, c["dossier"]),
                c["type"] == "tous", i)
    return out, min(range(len(out)), key=rang), rel, t


# ---------------------------------------------------------------- vérification
def _premier_existant(p):
    p = os.path.abspath(p)
    while not os.path.isdir(p):
        q = os.path.dirname(p)
        if q == p:
            return None
        p = q
    return p


def verifier(dest, proposees=(), estimation=0, langue="fr"):
    """État d'une destination avant l'export (aucune écriture, sauf un essai
    d'écriture dans le premier dossier existant, effacé aussitôt). Les messages
    sont traduits dans `langue` (clés export.err.* de langues/)."""
    tr = lambda cle, **p: langues.t(cle, langue, **p)
    dest = os.path.abspath(dest.strip().strip('"')) if dest.strip() else ""
    r = {"destination": dest, "ok": False, "erreurs": [], "avis": []}
    if not dest:
        r["erreurs"].append(tr("export.err.destination_vide"))
        return r
    dossier = os.path.dirname(dest)
    exist = _premier_existant(dossier)
    racine = os.path.splitdrive(dest)[0] + os.sep if os.name == "nt" else "/"
    if exist is None or (os.name == "nt" and not os.path.isdir(racine)):
        r["erreurs"].append(tr("export.err.disque", d=racine))
        return r
    # Bibliothèque connue mais absente (disque débranché, volume non monté dans
    # un conteneur) : sous Linux le premier dossier existant serait « / ».
    for b in liste():
        for d in b["dossiers"]:
            if _dans(d, dest) and not os.path.isdir(d):
                r["erreurs"].append(tr("export.err.bibliotheque", b=b["nom"], d=d))
                return r
    if os.name != "nt" and exist == "/":
        r["erreurs"].append(tr("export.err.dossier", d=dossier))
        return r
    r["dossier_existe"] = exist == os.path.abspath(dossier)
    r["existe"] = os.path.exists(dest)
    if r["existe"]:
        r["erreurs"].append(tr("export.err.fichier_existant"))
    if not r["dossier_existe"]:
        manque = os.path.join(exist, os.path.relpath(dossier, exist).split(os.sep)[0])
        r["manque"] = manque
        r["conforme"] = any(_norm(dest) == _norm(p) for p in proposees)
    try:
        essai = os.path.join(exist, ".detecteur-essai-ecriture")
        with open(essai, "w"):
            pass
        os.remove(essai)
        r["ecriture"] = True
    except OSError as ex:
        r["ecriture"] = False
        r["erreurs"].append(tr("export.err.ecriture", d=exist, e=ex.strerror or ex))
    try:
        r["libre"] = shutil.disk_usage(exist).free
    except OSError:
        r["libre"] = None
    r["estimation"] = int(estimation or 0)
    if r["libre"] is not None and estimation:
        if r["libre"] < estimation * 1.1 + 200e6:
            r["erreurs"].append(tr("export.err.espace", g=f"{r['libre'] / 1e9:.1f}", e=f"{estimation / 1e9:.1f}"))
        elif r["libre"] < estimation * 2:
            r["avis"].append(tr("export.av.peu_espace", g=f"{r['libre'] / 1e9:.1f}", e=f"{estimation / 1e9:.1f}"))
    r["dans_bibliotheque"] = any(_dans(d, dest) for b in liste() for d in b["dossiers"])
    if any(_dans(e, dest) for e in dossiers_enregistrement()):
        r["avis"].append(tr("export.av.enregistrement"))
    r["ok"] = not r["erreurs"]
    return r


# ---------------------------------------------------------------- accompagnement
def _image_dossier(n):
    s, e = os.path.splitext(n.lower())
    return e in IMAGES and (s in NOMS_DOSSIER or re.fullmatch(r"(backdrop|fanart)\d+", s)
                            or re.fullmatch(r"season(\d+|-specials|-all)(-[a-z]+)?", s))


def _suffixe_episode(suffixe):
    """Ce qui suit le nom de la vidéo : « .nfo », « -thumb.jpg », « -poster.png »…"""
    s = suffixe.lower()
    return s == ".nfo" or (re.fullmatch(r"(-[a-z]+)?\.(jpg|jpeg|png|webp)", s) is not None)


def _copier(a, b, copies, gardes):
    if os.path.exists(b):
        gardes.append(b)
        return
    os.makedirs(os.path.dirname(b), exist_ok=True)
    shutil.copy2(a, b)
    copies.append(b)


def accompagnement(video, dest, rel):
    """Copie ce qui accompagne la vidéo vers la bibliothèque, sans écraser.
    rel : parties du chemin d'Emby (relatif()) ; les fichiers de l'émission
    (tvshow.nfo, affiches) et de la saison ne sont copiés que si la
    destination suit ce chemin."""
    copies, gardes, ecartes = [], [], []
    src_dir, dst_dir = os.path.dirname(os.path.abspath(video)), os.path.dirname(os.path.abspath(dest))
    base = os.path.splitext(os.path.basename(video))[0]
    dbase = os.path.splitext(os.path.basename(dest))[0]
    try:
        fichiers = sorted(os.listdir(src_dir))
    except OSError:
        fichiers = []
    for f in fichiers:
        a = os.path.join(src_dir, f)
        if not os.path.isfile(a) or not f.startswith(base) or f == os.path.basename(video):
            continue
        suf = f[len(base):]
        if _suffixe_episode(suf):
            _copier(a, os.path.join(dst_dir, dbase + suf), copies, gardes)
        elif suf.lower().endswith(".srt"):
            ecartes.append(f + " (temps faux une fois les pubs retirées)")
    # Dossiers au-dessus : saison, émission ou film, seulement s'ils suivent le chemin d'Emby
    dossiers = rel[:-1]
    sp, dp = _parties(src_dir), _parties(dst_dir)
    if dossiers and [x.lower() for x in sp[-len(dossiers):]] == [x.lower() for x in dossiers] \
            and [x.lower() for x in dp[-len(dossiers):]] == [x.lower() for x in dossiers]:
        s, d = src_dir, dst_dir
        for _ in dossiers:
            try:
                noms = sorted(os.listdir(s))
            except OSError:
                noms = []
            for f in noms:
                a = os.path.join(s, f)
                if os.path.isfile(a) and (f.lower() in FICHES_DOSSIER or _image_dossier(f)):
                    _copier(a, os.path.join(d, f), copies, gardes)
            s, d = os.path.dirname(s), os.path.dirname(d)
    return {"copies": copies, "gardes": gardes, "ecartes": ecartes}
