"""Accès à l'outil web (étape 6 du plan Docker) : mot de passe, sessions,
jeton d'API, limite des essais.

Fichier `acces.json` (réglage « acces », à côté du détecteur par défaut) :
nom d'utilisateur, mot de passe PBKDF2-SHA256 salé, jetons d'API hachés.
Jamais de mot de passe en clair sur le disque.

  python outil\\acces.py definir [utilisateur]   demande le mot de passe (2 fois)
  python outil\\acces.py definir --depuis-env    lit DETECTEUR_MOT_DE_PASSE (conteneur)
  python outil\\acces.py jeton [nom] [--portee analyser,lecture]
                                                 crée un jeton d'API (voir API.md), affiché
                                                 une seule fois ; portée par défaut : analyser
  python outil\\acces.py jetons                   liste les jetons (nom, date, portées)
  python outil\\acces.py retirer <nom>            retire les jetons de ce nom
  python outil\\acces.py etat
"""
import getpass
import hashlib
import hmac
import json
import os
import secrets
import sys
import threading
import time

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(ICI))
import reglages  # noqa: E402

ITERATIONS = 600_000
MOT_DE_PASSE_MIN = 10


def chemin():
    p = reglages.get("acces")
    return os.path.abspath(p) if p else reglages.donnees("acces.json")


def charger():
    """Le fichier d'accès, ou None."""
    try:
        with open(chemin(), encoding="utf-8-sig") as f:
            a = json.load(f)
    except (OSError, ValueError):
        return None
    return a if a.get("utilisateur") and a.get("hash") and a.get("sel") else None


def _sauver(a):
    # installation neuve hors Docker : le dossier des données peut ne pas exister encore
    os.makedirs(os.path.dirname(chemin()), exist_ok=True)
    with reglages.ecriture(chemin(), encoding="utf-8") as f:
        json.dump(a, f, indent=1)
    try:
        os.chmod(chemin(), 0o600)
    except OSError:
        pass


def _hacher(mot_de_passe, sel, iterations):
    return hashlib.pbkdf2_hmac("sha256", mot_de_passe.encode("utf-8"), sel, iterations)


def definir(utilisateur, mot_de_passe):
    utilisateur = utilisateur.strip()
    if not utilisateur or len(utilisateur) > 64 or any(c in utilisateur for c in '\r\n\t"\\'):
        raise ValueError("nom d'utilisateur invalide")
    if len(mot_de_passe) < MOT_DE_PASSE_MIN:
        raise ValueError(f"mot de passe trop court ({MOT_DE_PASSE_MIN} caractères au moins)")
    sel = secrets.token_bytes(16)
    a = charger() or {}
    a.update(utilisateur=utilisateur, sel=sel.hex(), iterations=ITERATIONS,
             hash=_hacher(mot_de_passe, sel, ITERATIONS).hex())
    _sauver(a)


def verifier(acces, utilisateur, mot_de_passe):
    """Vrai si le couple est bon. Le hachage est toujours calculé, même si
    l'utilisateur est faux : même durée dans les deux cas."""
    sel = bytes.fromhex(acces["sel"])
    h = _hacher(mot_de_passe, sel, int(acces.get("iterations", ITERATIONS)))
    bon_h = hmac.compare_digest(h, bytes.fromhex(acces["hash"]))
    bon_u = hmac.compare_digest(utilisateur.encode("utf-8"), acces["utilisateur"].encode("utf-8"))
    return bon_h and bon_u


# Portées d'un jeton d'API (voir API.md). Aucune ne permet de valider, d'effacer
# ou d'installer : ces actions restent à la session de l'outil web.
PORTEES = ("analyser", "lecture")
PORTEES_DEFAUT = ["analyser"]          # jetons créés avant les portées


def _portees(texte):
    p = [x.strip() for x in (texte or "").split(",") if x.strip()]
    inconnues = [x for x in p if x not in PORTEES]
    if inconnues:
        raise ValueError(f"portée inconnue : {', '.join(inconnues)} (permises : {', '.join(PORTEES)})")
    return p or list(PORTEES_DEFAUT)


def creer_jeton(nom="emby", portees=None):
    jeton = secrets.token_urlsafe(32)
    a = charger()
    if a is None:
        raise ValueError("définissez d'abord un mot de passe : acces.py definir")
    portees = list(portees or PORTEES_DEFAUT)
    a.setdefault("jetons", []).append({"nom": nom, "hash": hashlib.sha256(jeton.encode()).hexdigest(),
                                       "cree": time.strftime("%Y-%m-%d"), "portees": portees})
    _sauver(a)
    return jeton


def portees_jeton(j):
    return list(j.get("portees") or PORTEES_DEFAUT)


def jeton_valide(acces, jeton):
    """L'entrée du jeton (nom, portées…), ou None."""
    h = hashlib.sha256(jeton.encode("utf-8")).hexdigest()
    trouve = None
    for j in acces.get("jetons", []):
        if hmac.compare_digest(h, j["hash"]):      # toutes comparées : même durée
            trouve = j
    return trouve


def verifier_jeton(acces, jeton, portee="analyser"):
    """Vrai si le jeton existe et porte `portee` (« * » : n'importe laquelle)."""
    j = jeton_valide(acces, jeton)
    return bool(j) and (portee == "*" or portee in portees_jeton(j))


def retirer_jeton(nom):
    a = charger()
    if a is None:
        raise ValueError("aucun accès défini")
    avant = len(a.get("jetons", []))
    a["jetons"] = [j for j in a.get("jetons", []) if j.get("nom") != nom]
    _sauver(a)
    return avant - len(a["jetons"])


class Sessions:
    """Sessions gardées en mémoire (un redémarrage déconnecte tout le monde)."""
    MAX_JOURS = 7

    def __init__(self, heures):
        self.duree = max(0.1, heures) * 3600
        self._s, self._v = {}, threading.Lock()

    def creer(self, utilisateur):
        t = secrets.token_urlsafe(32)
        maintenant = time.time()
        with self._v:
            self._purger(maintenant)
            self._s[t] = {"u": utilisateur, "fin": maintenant + self.duree,
                          "max": maintenant + self.MAX_JOURS * 86400}
        return t

    def utilisateur(self, t):
        if not t:
            return None
        maintenant = time.time()
        with self._v:
            s = self._s.get(t)
            if not s or s["fin"] < maintenant or s["max"] < maintenant:
                self._s.pop(t, None)
                return None
            s["fin"] = min(maintenant + self.duree, s["max"])       # prolongée à l'usage
            return s["u"]

    def fermer(self, t):
        with self._v:
            self._s.pop(t, None)

    def _purger(self, maintenant):
        for k in [k for k, s in self._s.items() if s["fin"] < maintenant or s["max"] < maintenant]:
            del self._s[k]


class Limiteur:
    """Après 5 échecs de suite depuis une adresse : blocage de 30 s qui double
    à chaque échec de plus (15 min au plus). Au total, 60 échecs en 10 min
    bloquent toute connexion 60 s (serveur derrière un relais : même adresse)."""
    def __init__(self):
        self._e, self._g, self._v = {}, [], threading.Lock()

    def restant(self, ip):
        maintenant = time.time()
        with self._v:
            self._g = [t for t in self._g if t > maintenant - 600]
            r = 0.0
            e = self._e.get(ip)
            if e:
                r = max(r, e["jusqua"] - maintenant)
            if len(self._g) >= 60:
                r = max(r, self._g[-1] + 60 - maintenant)
            return max(0.0, r)

    def echec(self, ip):
        maintenant = time.time()
        with self._v:
            e = self._e.setdefault(ip, {"n": 0, "jusqua": 0.0})
            e["n"] += 1
            if e["n"] >= 5:
                e["jusqua"] = maintenant + min(900, 30 * 2 ** (e["n"] - 5))
            self._g.append(maintenant)
            if len(self._e) > 1000:                     # mémoire bornée
                self._e = {k: v for k, v in self._e.items() if v["jusqua"] > maintenant}

    def succes(self, ip):
        with self._v:
            self._e.pop(ip, None)


def _cli(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 1
    if argv[0] == "definir":
        resto = [a for a in argv[1:] if not a.startswith("--")]
        utilisateur = resto[0] if resto else "admin"
        if "--depuis-env" in argv:
            mdp = os.environ.get("DETECTEUR_MOT_DE_PASSE", "")
        else:
            mdp = getpass.getpass(f"Mot de passe de « {utilisateur} » : ")
            if mdp != getpass.getpass("Encore une fois : "):
                print("Les deux mots de passe diffèrent.")
                return 1
        try:
            definir(utilisateur, mdp)
        except ValueError as ex:
            print(ex)
            return 1
        print(f"Accès enregistré dans {chemin()}")
    elif argv[0] == "jeton":
        noms = [x for x in argv[1:] if not x.startswith("--")]
        texte = next((x.split("=", 1)[1] for x in argv[1:] if x.startswith("--portee=")), "")
        if "--portee" in argv:
            i = argv.index("--portee")
            texte = argv[i + 1] if i + 1 < len(argv) else ""
            noms = [x for x in noms if x != texte]
        try:
            portees = _portees(texte)
            j = creer_jeton(noms[0] if noms else "emby", portees)
        except ValueError as ex:
            print(ex)
            return 1
        print(f"Jeton « {noms[0] if noms else 'emby'} », portées : {', '.join(portees)}")
        print("(à copier maintenant, il ne sera plus affichable) :")
        print(j)
    elif argv[0] == "jetons":
        a = charger() or {}
        for j in a.get("jetons", []):
            print(f"{j.get('nom', '?'):20} {j.get('cree', '?'):10}  {', '.join(portees_jeton(j))}")
        if not a.get("jetons"):
            print("aucun jeton")
    elif argv[0] == "retirer" and len(argv) > 1:
        try:
            n = retirer_jeton(argv[1])
        except ValueError as ex:
            print(ex)
            return 1
        print(f"{n} jeton(s) « {argv[1]} » retiré(s)")
    elif argv[0] == "etat":
        a = charger()
        print("aucun accès défini" if not a else
              f"utilisateur « {a['utilisateur']} », {len(a.get('jetons', []))} jeton(s) : {chemin()}")
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
