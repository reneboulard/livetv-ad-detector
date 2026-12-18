"""Émissions régulières ou uniques, et gabarit des pauses des régulières
(une émission régulière a toujours le même format).

- Format d'une émission (« reguliere » : même format à chaque épisode ;
  « unique » : film, émission spéciale, format variable). Choisi par l'utilisateur
  à la validation, sinon déduit : série d'Emby (dossier Series, minuterie non
  marquée film) -> régulière ; film -> unique. Fichier profils\\emissions.json :
  {"<CHAÎNE> - <émission>": {"format", "date"}}.
- Épisode spécial d'une émission régulière : clé « special » de la fiche
  mesures\\<nom>.json ; gardé hors du gabarit.
- Gabarit d'une émission régulière, appris sur ses épisodes validés (matin.
  calibrate) : début et fin habituels du programme, durée des pauses
  intérieures, nombre, programme minimal entre deux pauses. Fichier
  profils\\gabarits.json. detect.pauses_suspectes s'en sert pour juger les
  pauses, y compris dans les dernières minutes (pauses en trop d'un magazine).

Mesure du 2026-12-10 (outil\\claude\\travail\\bords_suspects\\gabarit_essai.py,
8 émissions de 2 épisodes ou plus, chaque épisode jugé avec un gabarit appris
sur les autres) : pauses en trop hors du .edl 10/14 -> 14/14, vraies pauses
hors du .edl 1/67 -> 1/67 (la même).
"""
import datetime
import json
import os

import reglages

REGULIERE, UNIQUE = "reguliere", "unique"


def _fichier(nom):
    # dossier des profils de matin.py (que le mode d'essai de l'outil déplace)
    try:
        import matin
        return os.path.join(matin.PROF, nom)
    except Exception:
        return reglages.donnees("profils", nom)


def _lire(nom):
    try:
        with open(_fichier(nom), encoding="utf-8-sig") as f:
            v = json.load(f)
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def _ecrire(nom, v):
    os.makedirs(os.path.dirname(_fichier(nom)), exist_ok=True)
    with reglages.ecriture(_fichier(nom), encoding="utf-8") as f:
        json.dump(v, f, ensure_ascii=False, indent=1)


def cle(tag, groupe):
    return f"{tag} - {groupe}"


def format_auto(groupe, meta=None):
    """Format déduit : une émission rangée comme série est régulière, un film unique."""
    if not groupe or groupe == "films":
        return UNIQUE
    if ((meta or {}).get("emby") or {}).get("film"):
        return UNIQUE
    return REGULIERE


def format_de(tag, groupe, meta=None):
    """(format, origine) ; origine « vous » (choisi à la validation) ou « auto »."""
    if groupe and groupe != "films":
        x = _lire("emissions.json").get(cle(tag, groupe))
        if x and x.get("format") in (REGULIERE, UNIQUE):
            return x["format"], "vous"
    return format_auto(groupe, meta), "auto"


def regler(tag, groupe, fmt):
    """Enregistre le format choisi pour l'émission. Rend True s'il a changé."""
    if fmt not in (REGULIERE, UNIQUE):
        raise ValueError(f"format inconnu : {fmt}")
    if not groupe or groupe == "films":
        return False
    tout = _lire("emissions.json")
    avant = (tout.get(cle(tag, groupe)) or {}).get("format")
    tout[cle(tag, groupe)] = {"format": fmt, "date": datetime.date.today().isoformat()}
    _ecrire("emissions.json", tout)
    return avant != fmt


def gabarit_calcul(files):
    """Gabarit appris sur des révisions (dicts de matin.prepare : ref, total)."""
    deb, fin, dur, seg, nb = [], [], [], [], []
    for f in files:
        r = sorted(f["ref"])
        t = f["total"]
        dedans = [(a, b) for a, b in r if a > 1.0 and b < t - 1.0]
        nb.append(len(dedans))
        dur += [b - a for a, b in dedans]
        seg += [r[i + 1][0] - r[i][1] for i in range(len(r) - 1)]
        if r and r[0][0] <= 1.0:
            deb.append(r[0][1])
        if r and r[-1][1] >= t - 1.0:
            fin.append(r[-1][0])
    if not dur or not seg:
        return None
    return {"debut": round(max(deb), 2) if deb else None, "fin": round(min(fin), 2) if fin else None,
            "pause_min": round(min(dur), 2), "pause_max": round(max(dur), 2),
            "segment_min": round(min(seg), 2), "nombre": [min(nb), max(nb)], "episodes": len(files)}


def gabarits_chaine(tag, files, metas):
    """Refait les gabarits des émissions régulières de la chaîne (matin.calibrate).
    `metas` : {nom: fiche}. Rend les lignes du journal."""
    tout = {k: v for k, v in _lire("gabarits.json").items() if not k.startswith(tag + " - ")}
    lignes = []
    for g in sorted({f["groupe"] for f in files if f["groupe"] and f["groupe"] != "films"}):
        eps = [f for f in files if f["groupe"] == g]
        fmt, _ = format_de(tag, g, metas.get(eps[0]["name"]))
        if fmt != REGULIERE:
            continue
        eps = [f for f in eps if not (metas.get(f["name"]) or {}).get("special")]
        gab = gabarit_calcul(eps)
        if not gab:
            continue
        gab["date"] = datetime.date.today().isoformat()
        tout[cle(tag, g)] = gab
        from langues import j as _j
        lignes.append("  " + _j("j.emissions.gabarit", a=g, b=gab["episodes"], c=f"{gab['pause_min']:.0f}",
                                d=f"{gab['pause_max']:.0f}", e=gab["nombre"][0], f=gab["nombre"][1],
                                g=f"{gab['segment_min']:.0f}"))
    _ecrire("gabarits.json", tout)
    return lignes


def gabarit_pour(tag, groupe, meta=None):
    """Gabarit à utiliser pour un enregistrement, ou None (émission unique,
    épisode spécial, pas encore d'épisode validé)."""
    if not tag or not groupe or groupe == "films" or (meta or {}).get("special"):
        return None
    if format_de(tag, groupe, meta)[0] != REGULIERE:
        return None
    return _lire("gabarits.json").get(cle(tag, groupe))


def bumper_pour(tag, groupe, meta=None):
    """Durée du bumper fixe de l'émission ({"debut", "fin"} en s), apprise par
    matin.calibrate (detect.bumper_apprendre), ou None."""
    return (gabarit_pour(tag, groupe, meta) or {}).get("bumper")


def noter_bumper(tag, groupe, bumper):
    """Range (ou retire) le bumper appris dans le gabarit de l'émission."""
    tout = _lire("gabarits.json")
    g = tout.get(cle(tag, groupe))
    if g is None:
        return
    if bumper:
        g["bumper"] = bumper
    else:
        g.pop("bumper", None)
    _ecrire("gabarits.json", tout)


def emissions_chaine(tag, metas):
    """Pour l'écran Gestion : émissions de la chaîne vues dans les fiches."""
    import detect
    vus = {}
    for n, m in metas.items():
        if m.get("channel") != tag:
            continue
        g = detect.group_of(m.get("video", ""))
        if not g or g == "films":
            continue
        x = vus.setdefault(g, {"groupe": g, "episodes": 0, "speciaux": 0, "meta": m})
        if m.get("verite"):
            x["episodes"] += 1
            x["speciaux"] += bool(m.get("special"))
    gabs = _lire("gabarits.json")
    out = []
    for g, x in sorted(vus.items()):
        fmt, orig = format_de(tag, g, x.pop("meta"))
        x.update(format=fmt, origine=orig, gabarit=gabs.get(cle(tag, g)) if fmt == REGULIERE else None)
        out.append(x)
    return out
