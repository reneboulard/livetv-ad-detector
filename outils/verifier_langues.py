"""Vérifie les fichiers de langue (langues/*.json) et les clés employées par la page.

Usage : python outils\\verifier_langues.py        (code de sortie 1 s'il y a un problème)

Contrôles :
  - chaque fichier est un JSON valide, sans valeur vide ;
  - fr.json et en.json sont complets : mêmes clés (l'anglais sert de repli à
    toutes les autres langues, langues.py) ;
  - les autres langues : clés manquantes signalées (information seulement),
    clés inconnues refusées ;
  - mêmes paramètres {nom} dans toutes les langues pour une même clé ;
  - chaque clé employée par la page (T("…"), data-t="…", chaînes « espace.clé »
    des espaces connus) existe dans fr.json et en.json ;
  - journal : chaque clé employée par le code Python (_j, _jr, _js,
    langues.t/j/jr) existe, avec exactement les paramètres passés.
Règles de rédaction : langues/glossaire.md.
"""
import ast
import json
import os
import re
import sys

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANGUES = os.path.join(RACINE, "langues")
SOURCES = [os.path.join(RACINE, "outil", "web", f) for f in ("index.html", "app.js", "claude.js")]
OBLIGATOIRES = ("fr", "en")
PARAM = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


def charger():
    out, erreurs = {}, []
    for f in sorted(os.listdir(LANGUES)):
        if not f.endswith(".json"):
            continue
        try:
            with open(os.path.join(LANGUES, f), encoding="utf-8-sig") as h:
                d = json.load(h)
        except (OSError, ValueError) as ex:
            erreurs.append(f"{f} : illisible ({ex})")
            continue
        if not isinstance(d, dict):
            erreurs.append(f"{f} : doit être un dictionnaire")
            continue
        for k, v in d.items():
            if not isinstance(v, str) or not v.strip():
                erreurs.append(f"{f} : « {k} » vide ou pas un texte")
        out[f[:-5]] = d
    return out, erreurs


def cles_employees(espaces):
    """Clés littérales employées par la page."""
    motifs = [re.compile(r"""\bTH?\(\s*["']([^"']+)["']\s*[,)]"""),
              re.compile(r"""data-t(?:-title|-ph)?="([^"]+)\"""")]
    esp = "|".join(re.escape(e) for e in sorted(espaces))
    motifs.append(re.compile(r"""["']((?:%s)\.[A-Za-z_][A-Za-z0-9_.]*)["']""" % esp))
    out = {}
    for f in SOURCES:
        if not os.path.exists(f):
            continue
        with open(f, encoding="utf-8") as h:
            for n, ligne in enumerate(h, 1):
                for m in motifs:
                    for k in m.findall(ligne):
                        if not k.endswith("."):
                            out.setdefault(k, f"{os.path.basename(f)}:{n}")
    return out


PY_IGNORES = {"lib", "lib_sdk", "claude", "cache", "outils", "docker", ".git"}
FONCTIONS_J = {"_j", "_jr", "_js"}


def appels_python():
    """[(fichier:ligne, clé ou préfixe, paramètres passés ou None, préfixe ?)]
    des appels de traduction du code Python. Préfixe : clé formée à
    l'exécution (« "j.x." + valeur ») ; paramètres None : non vérifiables (**p)."""
    out = []
    for dossier, sous, fichiers in os.walk(RACINE):
        sous[:] = [s for s in sous if s not in PY_IGNORES and not s.startswith(".")]
        for f in fichiers:
            if not f.endswith(".py"):
                continue
            chemin = os.path.join(dossier, f)
            try:
                arbre = ast.parse(open(chemin, encoding="utf-8").read())
            except (OSError, SyntaxError, ValueError):
                continue
            rel = os.path.relpath(chemin, RACINE)
            for n in ast.walk(arbre):
                if not isinstance(n, ast.Call) or not n.args:
                    continue
                fn = n.func
                if not ((isinstance(fn, ast.Name) and fn.id in FONCTIONS_J) or
                        (isinstance(fn, ast.Attribute) and fn.attr in ("j", "jr", "j_systeme")
                         and isinstance(fn.value, ast.Name) and fn.value.id == "langues")):
                    continue
                a0 = n.args[0]
                cles, prefixe = [], False
                if isinstance(a0, ast.Constant) and isinstance(a0.value, str):
                    cles = [a0.value]
                elif isinstance(a0, ast.IfExp):
                    cles = [x.value for x in (a0.body, a0.orelse)
                            if isinstance(x, ast.Constant) and isinstance(x.value, str)]
                elif isinstance(a0, ast.BinOp) and isinstance(a0.left, ast.Constant):
                    cles, prefixe = [a0.left.value], True          # préfixe + valeur
                if not cles:
                    continue
                params = None if any(k.arg is None for k in n.keywords) else {k.arg for k in n.keywords}
                for c in cles:
                    out.append((f"{rel}:{n.lineno}", c, params, prefixe))
    return out


def main():
    langues, erreurs = charger()
    infos = []
    for code in OBLIGATOIRES:
        if code not in langues:
            erreurs.append(f"{code}.json absent")
    if erreurs:
        print("\n".join("✗ " + e for e in erreurs))
        return 1
    fr, en = langues["fr"], langues["en"]
    for a, b, na, nb in ((fr, en, "fr", "en"), (en, fr, "en", "fr")):
        for k in sorted(set(a) - set(b)):
            erreurs.append(f"« {k} » est dans {na}.json mais pas dans {nb}.json")
    for code, d in langues.items():
        if code in OBLIGATOIRES:
            continue
        inconnues = sorted(set(d) - set(en))
        manquantes = sorted(set(en) - set(d))
        erreurs += [f"{code}.json : clé inconnue « {k} »" for k in inconnues]
        if manquantes:
            infos.append(f"{code}.json : {len(manquantes)} clé(s) absente(s), affichées en anglais")
    for k in en:
        if k.startswith("_"):
            continue
        ref = set(PARAM.findall(en[k]))
        for code, d in langues.items():
            if k in d and set(PARAM.findall(d[k])) != ref:
                erreurs.append(f"« {k} » : paramètres {sorted(set(PARAM.findall(d[k])))} dans {code}.json, "
                               f"{sorted(ref)} en anglais")
    espaces = {k.split(".")[0] for k in en if "." in k}
    for k, ou in sorted(cles_employees(espaces).items()):
        if k.endswith("_"):
            # Clé dynamique : « marque.fin_ » + g. Le préfixe doit exister dans
            # les deux langues (marque.fin_bumper, marque.fin_generique…).
            for code, d in (("fr", fr), ("en", en)):
                if not any(x.startswith(k) for x in d):
                    erreurs.append(f"« {k}… » employée ({ou}) : aucune clé ne commence par ce préfixe dans {code}.json")
            continue
        if k not in en or k not in fr:
            erreurs.append(f"« {k} » employée ({ou}) mais absente de " +
                           " et ".join(c + ".json" for c in OBLIGATOIRES if k not in langues[c]))
    # Table des messages serveur (langues.ERREURS) : chaque préfixe doit être
    # la valeur française de sa clé (avec {x} si paramètre), et la clé doit
    # exister dans les deux langues — sinon la traduction ne se fera pas.
    sys.path.insert(0, RACINE)
    import langues as _langues
    for pre, suf, cle, param in _langues.ERREURS:
        if cle not in fr or cle not in en:
            erreurs.append(f"« {cle} » (table des messages serveur) absente de fr.json ou en.json")
            continue
        attendu = pre + ("{x}" if param else "") + suf
        if fr[cle] != attendu:
            erreurs.append(f"« {cle} » : la valeur française ({fr[cle]!r}) ne correspond plus au "
                           f"message du serveur ({attendu!r}) — la traduction ne se fera pas")
    # Motifs (messages à plusieurs valeurs) : les groupes nommés du motif sont
    # exactement les paramètres de la clé, dans chaque langue.
    for motif, cle in _langues.MOTIFS:
        groupes = set(motif.groupindex)
        for code, d in (("fr", fr), ("en", en)):
            if cle not in d:
                erreurs.append(f"« {cle} » (motif de message serveur) absente de {code}.json")
            elif set(PARAM.findall(d[cle])) != groupes:
                erreurs.append(f"« {cle} » : paramètres {sorted(set(PARAM.findall(d[cle])))} dans {code}.json, "
                               f"{sorted(groupes)} dans le motif")
    # Journal : clés et paramètres des appels du code Python
    for ou, cle, params, prefixe in appels_python():
        if prefixe:
            for code, d in (("fr", fr), ("en", en)):
                if not any(k.startswith(cle) for k in d):
                    erreurs.append(f"« {cle}… » employée ({ou}) : aucune clé de ce préfixe dans {code}.json")
            continue
        for code, d in (("fr", fr), ("en", en)):
            if cle not in d:
                erreurs.append(f"« {cle} » employée ({ou}) mais absente de {code}.json")
            elif params is not None and set(PARAM.findall(d[cle])) != params:
                erreurs.append(f"« {cle} » ({ou}) : paramètres passés {sorted(params)}, "
                               f"{sorted(set(PARAM.findall(d[cle])))} dans {code}.json")
    for i in infos:
        print("ℹ " + i)
    for e in erreurs:
        print("✗ " + e)
    print(f"{'✓' if not erreurs else '✗'} {len(en)} clés ; langues : {', '.join(sorted(langues))} ; "
          f"problèmes : {len(erreurs)}")
    return 1 if erreurs else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
