"""Ce qu'Emby sait d'un enregistrement : sa minuterie (timers.json).

Emby garde chaque minuterie, même terminée, avec le chemin du fichier
enregistré. On y lit, pour CET enregistrement :
  - ses marges réelles (avant / après), qui varient d'une minuterie à l'autre
    (180/120, 180/300, 0/60, 60/60...) alors que livetv.xml ne donne que la
    valeur par défaut ;
  - l'horaire prévu de l'émission, donc sa durée prévue ;
  - son type (film, nouvelles, jeunesse, série, direct, reprise).

Les marges sont rangées dans la fiche mesures\\<nom>.json (clé « emby »)
au moment de la détection, pour que le bilan et l'outil utilisent les mêmes
même si la minuterie disparaît un jour.

Usage : python emby.py <video>        affiche la minuterie
        python emby.py --completer    complète les fiches de mesures\\ existantes
"""
import datetime
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import reglages  # noqa: E402

_CACHE = {"mtime": None, "idx": {}, "noms": {}}


def chemin():
    return reglages.emby_data("data", "livetv", "timers.json")


def _date(s):
    try:
        return datetime.datetime.strptime(str(s)[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None


def _charger():
    p = chemin()
    try:
        mt = os.path.getmtime(p)
    except OSError:
        return {}, {}
    if _CACHE["mtime"] != mt:
        try:
            with open(p, encoding="utf-8-sig") as f:
                timers = json.load(f)
        except (OSError, ValueError):
            return {}, {}
        idx, noms = {}, {}
        for t in timers:
            rp = t.get("RecordingPath")
            if not rp:
                continue
            rp = reglages.vers_local(rp)          # chemin vu d'ici
            if os.name != "nt":
                rp = rp.replace("\\", "/")
            k = os.path.normcase(os.path.normpath(rp))
            # même fichier enregistré deux fois : la minuterie la plus récente
            if k not in idx or str(t.get("StartDate")) > str(idx[k].get("StartDate")):
                idx[k] = t
            noms.setdefault(os.path.basename(k), []).append(k)
        _CACHE.update(mtime=mt, idx=idx, noms=noms)
    return _CACHE["idx"], _CACHE["noms"]


def minuterie(video):
    """Minuterie de l'enregistrement `video`, ou None. Cherchée par le
    chemin exact, sinon par le nom de fichier s'il est unique (vidéo
    déplacée)."""
    if not video:
        return None
    idx, noms = _charger()
    k = os.path.normcase(os.path.normpath(video))
    t = idx.get(k)
    if t is None:
        c = sorted(set(noms.get(os.path.basename(k), [])))
        t = idx[c[0]] if len(c) == 1 else None
    if t is None:
        return None
    d0, d1 = _date(t.get("StartDate")), _date(t.get("EndDate"))
    return {"pre": float(t.get("PrePaddingSeconds") or 0),
            "post": float(t.get("PostPaddingSeconds") or 0),
            "debut": str(t.get("StartDate") or ""), "fin": str(t.get("EndDate") or ""),
            "duree": (d1 - d0).total_seconds() if d0 and d1 else None,
            "nom": t.get("Name") or "",
            "film": bool(t.get("IsMovie")), "nouvelles": bool(t.get("IsNews")),
            "jeunesse": bool(t.get("IsKids")), "serie": bool(t.get("IsSeries")),
            "direct": bool(t.get("IsLive")), "reprise": bool(t.get("IsRepeat"))}


def noter_fiche(fiche, video):
    """Range la minuterie dans la fiche mesures\\<nom>.json (clé « emby »).
    Ne touche à rien si la fiche n'existe pas ou si la minuterie est
    introuvable. Renvoie la minuterie."""
    m = minuterie(video)
    if m is None or not os.path.exists(fiche):
        return m
    try:
        with open(fiche, encoding="utf-8-sig") as f:
            meta = json.load(f)
    except (OSError, ValueError):
        return m
    if meta.get("emby") != m:
        meta["emby"] = m
        with reglages.ecriture(fiche, encoding="utf-8") as f:
            json.dump(meta, f, indent=1, ensure_ascii=False)
    return m


def completer(dossier):
    """Complète toutes les fiches de `dossier` (mesures\\)."""
    n = trouve = 0
    par = {}
    for p in sorted(glob.glob(os.path.join(dossier, "*.json"))):
        try:
            with open(p, encoding="utf-8-sig") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            continue
        if "video" not in meta or not os.path.exists(p[:-5] + ".npz"):
            continue
        n += 1
        m = noter_fiche(p, meta["video"])
        if m:
            trouve += 1
            k = f"{m['pre']:.0f} / {m['post']:.0f}"
            par[k] = par.get(k, 0) + 1
    print(f"{trouve} fiche(s) complétée(s) sur {n} ; marges avant / après : "
          + ", ".join(f"{k} s x{v}" for k, v in sorted(par.items())))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--completer":
        completer(reglages.donnees("mesures"))
    elif len(sys.argv) > 1:
        print(json.dumps(minuterie(" ".join(sys.argv[1:])), ensure_ascii=False, indent=1))
    else:
        print(__doc__)
