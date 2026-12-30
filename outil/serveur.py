"""Serveur local de l'outil de validation.

Usage : python outil\\serveur.py [port]   puis http://localhost:8765
N'écoute que sur cette machine (127.0.0.1).

API :
  GET  /api/options                       options actives (VideoReDo, assistant…)
  GET  /api/recalcul                      recalculs des profils : attente, cours, résultats
  POST /api/recalcul/maintenant           ne pas attendre l'échéance
  GET  /api/liste                         enregistrements mesurés et état
  GET  /api/enreg?nom=...                 détection, coupures validées, signaux, marques
  GET  /api/bande?nom=...&debut=k&fin=k   images n° debut..fin (URL + temps)
  GET  /img/<dossier>/<n°>.jpg            une image du cache
  GET  /cand/<dossier>/<fichier>          un fichier candidat (clip, logo)
  POST /api/analyser {video, chaine, canal}  ajoute une demande à la file (postprocess.py)
  GET  /api/version, /api/v1/…            API des applications externes : voir API.md
                                          et outil/api_externe.py (jeton avec portées)
  POST /api/enregistrer {nom, pauses}     écrit le .VPrj validé et le .edl
  POST /api/marque {nom, type, debut, fin|rect|texte}
  POST /api/marque/supprimer {nom, id}
  POST /api/candidat/tester {nom, id}    test automatique d'une marque comme repère (candidat_test.py)
  GET  /api/candidat/test                état et résultat du dernier test
  POST /api/candidat/installer | ecarter {raison}  suite du test
  GET  /api/gestion                       révisions, profils, repères, ménage
  GET  /api/copie?nom=                   copie sans pubs du détecteur (fenêtre de validation)
  GET  /api/copies                       file des copies à refaire
  POST /api/valider {nom, format, special, copie, bumpers, generique}  intègre la validation
                                          (format de l'émission : « reguliere » / « unique » ;
                                          épisode spécial ; règle des bumpers et du générique)
  POST /api/emission/format {chaine, groupe, format}   format d'une émission (Gestion)
  POST /api/emission/regle {chaine, groupe, bumpers, generique}  règle de validation (Gestion)
  POST /api/emission/special {nom, special}            épisode spécial ou non
  POST /api/revision/retirer|remettre {nom}
  POST /api/repere/desactiver|activer {fichier}
  POST /api/menage/effacer {noms}
  GET  /api/export/proposition?nom=...    destination proposée, état
  GET  /api/export/profils                profils d'exportation de VideoReDo
  GET  /api/export/etat?nom=...           progression et vérification
  GET  /api/export/verifier?nom=&destination=  disque, dossier, écriture, espace (avant l'export)
  POST /api/exporter {nom, destination, profil, creer_dossier}
  GET  /api/export/points?nom=...         jonctions de l'export à regarder
  GET  /api/export/images?nom=&position=  images de l'export et de l'original attendu
  POST /api/export/deplacer {nom}         export « à vérifier » accepté -> bibliothèque
  GET  /api/export/profils_ffmpeg         profils d'encodage de ffmpeg, défaut, encodeurs disponibles
  POST /api/export/profil/tester {profil, nom}       essai de 30 s, vérifié image par image
  POST /api/export/profil/enregistrer {nom, profil, defaut}  dans config.json, après un essai réussi
  POST /api/export/profil/defaut {nom}    profil par défaut (essai réussi exigé, sauf auto et x264)
  POST /api/export/profil/supprimer {nom} retire un profil de config.json
  GET  /api/emby/adresse                  adresse d'Emby réglée (assistant de configuration)
  POST /api/emby/lire {url, cle}          configuration d'Emby par son API (clé temporaire, jamais écrite)
  POST /api/emby/appliquer {url, cle, choix, post_traitement}  config.json (+ post-traitement dans Emby)
  POST /api/emby/revoquer {url, cle}      détruit la clé dans Emby
  POST /api/original/corbeille {nom, portee}  après un export vérifié (film|episode|serie|fichiers)
  GET  /api/reparer/proposition?nom=...   diagnostic du flux, état de la réparation
  GET  /api/reparer/etat?nom=...          progression de la réparation (QSF)
  POST /api/reparer {nom}                 répare avec VideoReDo QSF, remesure, redétecte
  POST /api/reparer/revenir {nom}         remet l'original et l'ancienne mesure
  GET  /api/claude/etat?depuis=n          fil de travail de l'assistant Claude
  GET  /guide, /guide/<page>             guide (GUIDE.md, API.md) de la version installée, en pages
  GET  /langue.js                         textes de l'interface dans la langue choisie (langues.py)
  POST /api/claude/demarrer {tache, texte}
  POST /api/claude/repondre {texte}
  POST /api/claude/decider {id, accepte}
  POST /api/claude/arreter | /api/claude/fermer
"""
import hmac
import html
import json
import os
import re
import sys
import threading
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import acces
import api_externe
import config_emby
import assistant
import candidat_test
import donnees
import edition
import exporter
import gestion
import recalcul
import progression
import coupure
import reparer
import langues          # dossier du code déjà dans sys.path (donnees)

ICI = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(ICI, "web")
CODE = os.path.dirname(ICI)          # GUIDE.md, API.md : ceux de la version installée
PORT = 8765
COOKIE = "detecteur_session"
MAX_CORPS = 8 * 1024 * 1024
# Rempli par main() : {"auth": bool, "acces": {...}, "sessions": Sessions, "limiteur": Limiteur,
# "hotes": {...}, "tls": bool}. Sans main() (essais en import) : pas d'authentification.
SECU = {"auth": False, "hotes": {"localhost", "127.0.0.1", "[::1]", "::1"}, "tls": False}
CSP = ("default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
       "style-src 'self' 'unsafe-inline'; script-src 'self'; frame-ancestors 'none'; "
       "base-uri 'none'; form-action 'self'")
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".jpg": "image/jpeg", ".ico": "image/x-icon",
         ".mp4": "video/mp4"}


class Desactive(Exception):
    pass


def _options():
    r = donnees.images.reglages
    d = exporter.dossier_a_effacer()
    return {"videoredo": bool(exporter.videoredo_actif()), "assistant": r.get("assistant"),
            "vprj": r.get("vprj"), "a_effacer": d,
            "a_effacer_jours": r.get("corbeille_jours"), "auth": bool(SECU["auth"])}


def _permis(chemin):
    """Refuse les routes d'une option désactivée."""
    o = _options()
    if not o["videoredo"] and (chemin.startswith("/api/reparer/") and not chemin.endswith("/etat")
                               or chemin == "/api/reparer"):
        raise Desactive("VideoReDo est désactivé (réglage « videoredo ») : pas de réparation ici")
    if not o["assistant"] and chemin.startswith("/api/claude/") and chemin != "/api/claude/etat":
        raise Desactive("l'assistant Claude est désactivé (réglage « assistant »)")


def _sous(base, *parties):
    """Chemin d'un fichier à l'intérieur de `base`, ou None. Aucun nom ne peut
    remonter (.., \\, /, :) ni sortir par un lien."""
    for p in parties:
        if not p or p.startswith(".") or any(c in p for c in "/\\:\x00"):
            return None
    base = os.path.realpath(base)
    chemin = os.path.realpath(os.path.join(base, *parties))
    return chemin if chemin.startswith(base + os.sep) else None


def _page_connexion(accept_language, message=""):
    """Page de connexion dans la langue de l'outil (même choix que la page)."""
    code = langues.choisir(accept_language or "")
    tt = lambda cle, **p: html.escape(langues.t(cle, code, **p))
    return """<!doctype html>
<html lang="%s"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>%s</title>
<style>
body{font:16px system-ui,sans-serif;display:flex;min-height:100vh;align-items:center;justify-content:center;
background:#f4f5f7;color:#1c2330}
form{background:#fff;padding:28px 32px;border-radius:10px;box-shadow:0 2px 14px #0002;width:min(92vw,340px)}
h1{font-size:19px;margin:0 0 18px}label{display:block;font-size:13px;margin:12px 0 4px}
input{width:100%%;box-sizing:border-box;padding:9px;font-size:16px;border:1px solid #aab;border-radius:6px}
button{margin-top:18px;width:100%%;padding:10px;font-size:16px;border:0;border-radius:6px;background:#2459c9;color:#fff;cursor:pointer}
.ko{color:#b3261e;margin-top:12px;font-size:14px}
@media (prefers-color-scheme:dark){body{background:#14181f;color:#e6e9ef}form{background:#1d232d}input{background:#10141a;color:inherit;border-color:#445}}
</style></head><body>
<form method="post" action="/connexion">
<h1>%s</h1>
<label for="u">%s</label><input id="u" name="utilisateur" autocomplete="username" autofocus required>
<label for="m">%s</label><input id="m" name="mot_de_passe" type="password" autocomplete="current-password" required>
<button type="submit">%s</button>
%s
</form></body></html>""" % (code, tt("connexion.titre"), tt("connexion.h1"), tt("connexion.utilisateur"),
                              tt("connexion.mot_de_passe"), tt("connexion.se_connecter"), message)


class Gestion(BaseHTTPRequestHandler):
    # Demandes de routine (images, et états relus par la page toutes les ~30 s) :
    # pas au journal quand elles réussissent ; une erreur y reste toujours.
    ROUTINE = ("/img/", "/api/bande", "/api/recalcul", "/api/copies", "/api/claude/etat")

    def log_message(self, fmt, *args):      # journal discret
        code = str(args[1]) if fmt.startswith('"%s" %s') and len(args) > 1 else ""
        if self.path.startswith(self.ROUTINE) and code[:1] in ("2", "3"):
            return
        sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))

    def _envoyer(self, code, corps, type_):
        self.send_response(code)
        self.send_header("Content-Type", type_)
        self.send_header("Content-Length", str(len(corps)))
        self.send_header("Cache-Control",
                         "private, max-age=86400" if type_ == "image/jpeg" else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        # « no-referrer » ferait envoyer « Origin: null » par le navigateur à chaque
        # formulaire (connexion), que le contrôle d'origine refuse
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy", CSP)
        for k, v in getattr(self, "_en_tetes", []):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(corps)

    # ---------------------------------------------------------------- accès
    def _cookie(self):
        for morceau in self.headers.get("Cookie", "").split(";"):
            k, _, v = morceau.strip().partition("=")
            if k == COOKIE:
                return v
        return ""

    def _https(self):
        return SECU["tls"] or self.headers.get("X-Forwarded-Proto", "").lower() == "https"

    def _poser_cookie(self, valeur, duree):
        c = f"{COOKIE}={valeur}; Path=/; HttpOnly; SameSite=Strict; Max-Age={duree}"
        self._en_tetes = [("Set-Cookie", c + ("; Secure" if self._https() else ""))]

    def _rediriger(self, vers):
        self.send_response(303)
        self.send_header("Location", vers)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        for k, v in getattr(self, "_en_tetes", []):
            self.send_header(k, v)
        self.end_headers()

    def _utilisateur(self):
        return SECU["sessions"].utilisateur(self._cookie()) if SECU["auth"] else ""

    def _controle(self, post, chemin):
        """Vrai si la requête peut continuer ; sinon la réponse est déjà envoyée."""
        self._jeton = None                  # une connexion peut porter plusieurs requêtes
        hote = self.headers.get("Host", "")
        if not SECU["auth"]:
            # Sans mot de passe (127.0.0.1 seulement) : refuser les noms d'hôte
            # étrangers, sinon une page pirate peut se faire passer pour l'outil
            # par « DNS rebinding ».
            nom = hote.rsplit(":", 1)[0] if not hote.startswith("[") else hote.split("]")[0] + "]"
            if nom.lower() not in SECU["hotes"]:
                self._json({"erreur": "nom d'hôte refusé"}, 421)
                return False
        orig = self.headers.get("Origin", "")
        if post and orig and urllib.parse.urlparse(orig).netloc != hote:
            self._json({"erreur": "origine refusée"}, 403)
            return False
        if not SECU["auth"]:
            return True
        if chemin in ("/connexion", "/deconnexion"):
            return True
        if self._utilisateur():
            return True
        auth = self.headers.get("Authorization", "")
        portee = api_externe.portee_requise(post, chemin)
        if auth.startswith("Bearer ") and portee:
            j = acces.jeton_valide(acces.charger() or {}, auth[7:].strip())   # relu : jeton créé après le démarrage
            if j and (portee == "*" or portee in acces.portees_jeton(j)):
                self._jeton = j
                return True
            if j:
                self._json({"erreur": f"ce jeton n'a pas la portée « {portee} »"}, 403)
                return False
        if chemin.startswith("/api/") or post:
            self._json({"erreur": "non connecté"}, 401)
        else:
            self._rediriger("/connexion")
        return False

    def _connexion(self, post):
        ip = self.client_address[0]
        message = ""
        if post:
            n = int(self.headers.get("Content-Length", "0"))
            champs = urllib.parse.parse_qs(self.rfile.read(min(n, 4096)).decode("utf-8", "replace"))
            u, m = champs.get("utilisateur", [""])[0], champs.get("mot_de_passe", [""])[0]
            attente = SECU["limiteur"].restant(ip)
            langue = langues.choisir(self.headers.get("Accept-Language", ""))
            if attente > 0:
                message = langues.t("connexion.trop_essais", langue, n=int(attente) + 1)
                code = 429
            elif (lambda a: a and acces.verifier(a, u, m))(acces.charger()):   # relu : mot de passe changé
                SECU["limiteur"].succes(ip)
                t = SECU["sessions"].creer(u)
                self._poser_cookie(t, int(SECU["sessions"].duree))
                return self._rediriger("/")
            else:
                SECU["limiteur"].echec(ip)
                sys.stderr.write(f"Connexion refusée depuis {ip} (utilisateur « {u[:30]} »)\n")
                message, code = langues.t("connexion.incorrect", langue), 401
        else:
            code = 200
        corps = _page_connexion(self.headers.get("Accept-Language"),
                                f'<div class="ko">{html.escape(message)}</div>' if message else "")
        self._envoyer(code, corps.encode("utf-8"), "text/html; charset=utf-8")

    def _deconnexion(self):
        SECU["sessions"].fermer(self._cookie())
        self._poser_cookie("", 0)
        self._rediriger("/connexion")

    def _json(self, obj, code=200):
        # Les champs « erreur », « raison » et « etape » sont traduits dans la
        # langue de la requête (langues.traduire : les messages inconnus, le
        # journal et les valeurs structurelles ne sont pas touchés).
        obj = langues.traduire(obj, langues.choisir(self.headers.get("Accept-Language", "")))
        self._envoyer(code, json.dumps(_fini(obj), ensure_ascii=False, allow_nan=False).encode("utf-8"),
                      "application/json; charset=utf-8")

    def _fichier(self, chemin):
        type_ = TYPES.get(os.path.splitext(chemin or "")[1].lower()) if chemin else None
        if not type_ or not os.path.isfile(chemin):
            return self._envoyer(404, b"introuvable", "text/plain")
        with open(chemin, "rb") as f:
            self._envoyer(200, f.read(), type_)

    def _doc(self, chemin):
        """Guide de la version installée, en pages (onglets), converti en HTML
        (doc_html.pages : GUIDE.md suivi d'API.md), dans la langue de l'outil
        (langues.choisir : réglage « langue », sinon navigateur) : <BASE>.<code>.md,
        sinon <BASE>.en.md, sinon <BASE>.md (français), avec un avis quand la
        langue voulue n'a pas sa traduction. /guide : 1re page ; /guide/<page> ;
        /guide/api (ancienne adresse) : renvoi à la page de l'API."""
        import doc_html
        if chemin == "/guide/api":
            return self._rediriger("/guide/reference-api")
        code = langues.choisir(self.headers.get("Accept-Language", ""))
        docs, montre = [], "fr"
        for base in ("GUIDE", "API"):
            essais = [(base + ".md", "fr")] if code == "fr" else [(f"{base}.{code}.md", code)]
            essais += [(base + ".en.md", "en"), (base + ".md", "fr")]
            n, c = next(((n, c) for n, c in essais if os.path.exists(os.path.join(CODE, n))), (None, None))
            if n is None:
                if base == "GUIDE":
                    return self._envoyer(404, b"GUIDE.md absent de cette installation", "text/plain; charset=utf-8")
                continue
            if base == "GUIDE":
                montre = c
            with open(os.path.join(CODE, n), encoding="utf-8") as h:
                docs.append((n, h.read()))
        premiere = doc_html.decouper(docs)[1][0]["id"]

        def url(i):
            return "/guide" if i == premiere else "/guide/" + i.replace("/", "-")
        titre, liste = doc_html.pages(docs, url)
        p = next((p for p in liste if url(p["id"]) == chemin), None)
        if p is None:
            return self._envoyer(404, b"page du guide introuvable", "text/plain; charset=utf-8")
        version = ""
        for v in (os.path.join(CODE, "VERSION"),):
            if os.path.exists(v):
                with open(v, encoding="utf-8", errors="replace") as h:
                    version = html.escape(h.readline().strip()[:60])
        tr = lambda cle, **p: html.escape(langues.t(cle, code, **p))
        nav = (f'<a href="/">{tr("doc.outil")}</a> · <a href="/guide">{tr("doc.guide")}</a>'
               + (f' <span class="version">{version}</span>' if version else ""))
        avis = (f'<p class="avis">{tr("doc.non_traduit", langue=langues.t("langue." + montre, code))}</p>'
                if montre != code else "")
        entete = (f'<header class="guide"><p class="titre-guide">{html.escape(titre or "")}</p>'
                  + doc_html.onglets(liste, p["id"], url) + "</header>")
        suite = doc_html.suite(liste, p["id"], url, tr("doc.precedent"), tr("doc.suivant"))
        page = (f'<!doctype html><html lang="{montre}"><head><meta charset="utf-8">'
                f'<meta name="viewport" content="width=device-width, initial-scale=1">'
                f'<title>{html.escape(p["libelle"])} – {tr("doc.detecteur")}</title>'
                f'<link rel="stylesheet" href="/guide.css"></head>'
                f'<body><nav>{nav}</nav>{entete}<main>{avis}{p["html"]}{suite}</main></body></html>')
        self._envoyer(200, page.encode("utf-8"), TYPES[".html"])

    def _api_v1(self, chemin, q):
        """Routes de lecture pour les applications externes (API.md)."""
        try:
            if chemin == "/api/v1/enregistrements":
                return self._json(api_externe.enregistrements(q))
            if chemin == "/api/v1/resume":
                base = ("https" if self._https() else "http") + "://" + self.headers.get("Host", "")
                return self._json(api_externe.resume(q, base))
            if chemin == "/api/v1/file":
                return self._json(api_externe.file())
            if chemin == "/api/v1/chaines":
                return self._json(api_externe.chaines())
            return self._json({"erreur": "route inconnue"}, 404)
        except LookupError as ex:
            return self._json({"erreur": str(ex).strip("'\"")}, 404)
        except ValueError as ex:
            return self._json({"erreur": str(ex)}, 400)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        if not self._controle(False, u.path):
            return
        try:
            if u.path == "/connexion" and SECU["auth"]:
                return self._connexion(False)
            if u.path == "/api/options":
                return self._json(dict(_options(), utilisateur=self._utilisateur()))
            if u.path == "/api/version":
                j = getattr(self, "_jeton", None)
                return self._json(api_externe.version(acces.portees_jeton(j) if j else None))
            if u.path.startswith("/api/v1/"):
                return self._api_v1(u.path, q)
            if u.path == "/guide" or re.fullmatch(r"/guide/[a-z0-9-]+", u.path):
                return self._doc(u.path)
            if u.path == "/langue.js":
                return self._envoyer(200, langues.script_page(self.headers.get("Accept-Language", ""))
                                     .encode("utf-8"), TYPES[".js"])
            _permis(u.path)
            if u.path == "/api/recalcul":
                return self._json(recalcul.etat())
            if u.path == "/api/copies":
                return self._json(coupure.etat_file())
            if u.path == "/api/candidat/test":
                return self._json(candidat_test.etat())
            if u.path == "/api/copie":
                meta = donnees._json(os.path.join(donnees.matin.MES, q["nom"] + ".json"))
                return self._json({"copie": coupure.etat_copie(
                    q["nom"], donnees.trouver_video(q["nom"], meta))})
            if u.path == "/api/liste":
                return self._json(donnees.liste())
            if u.path == "/api/gestion":
                return self._json({"chaines": gestion.revisions(),
                                   "menage": gestion.menage(),
                                   "scripts": {"dossier": gestion.scripts_usager.dossier(),
                                               "actifs": gestion.scripts_usager.actifs()},
                                   "essai": bool(donnees.RACINE_ESSAI)})
            if u.path == "/api/export/proposition":
                return self._json(exporter.proposition(q["nom"]))
            if u.path == "/api/export/profils":
                return self._json(exporter.profils())
            if u.path == "/api/export/profils_ffmpeg":
                return self._json(exporter.export_ffmpeg.etat_profils())
            if u.path == "/api/export/etat":
                return self._json(exporter.etat(q["nom"]))
            if u.path == "/api/emby/adresse":
                return self._json({"url": config_emby.reglages.get("emby_url"),
                                   "docker": os.path.exists("/.dockerenv")})
            if u.path == "/api/export/verifier":
                return self._json(exporter.verifier_destination(q["nom"], q.get("destination", ""),
                                                              langues.choisir(self.headers.get("Accept-Language", ""))))
            if u.path == "/api/export/points":
                return self._json(exporter.points_export(q["nom"]))
            if u.path == "/api/export/images":
                return self._json(exporter.images_export(q["nom"], int(q["position"]),
                                                         int(q.get("avant", 6)), int(q.get("apres", 6))))
            if u.path == "/api/reparer/proposition":
                return self._json(reparer.proposition(q["nom"]))
            if u.path == "/api/reparer/etat":
                return self._json(reparer.etat(q["nom"]))
            if u.path in ("/api/enreg", "/api/bande") and \
                    reparer.etat(q.get("nom", "")).get("etat") == "en cours":
                # « reparation » : la page le reconnaît sans lire le message (traduit)
                return self._json({"erreur": "réparation en cours : la vidéo et ses mesures "
                                             "sont en train d'être remplacées", "reparation": True}, 409)
            if u.path == "/api/claude/etat":
                s = assistant.session_courante()          # None si option désactivée
                return self._json(s.evenements(int(q.get("depuis", 0))) if s
                                  else {"etat": "aucun", "evenements": [], "attentes": []})
            if u.path == "/api/enreg":
                r = donnees.public(donnees.charger(q["nom"]))
                r["marques"] = _marques_pub(q["nom"])
                em = r.get("emission") or {}
                em["generique_identifie"] = edition.generique_identifie(r.get("chaine"), em.get("groupe"))
                r["repare"] = reparer.fiche_courte(r.get("video"))
                return self._json(r)
            if u.path == "/api/bande":
                nom = q["nom"]
                r = donnees.charger(nom)
                imgs = donnees.bande(nom, int(q["debut"]), int(q["fin"]))
                dc = os.path.basename(donnees.dossier_cache(nom))
                return self._json([{"n": k, "t": k / r["fps"],
                                    "url": f"/img/{dc}/{k:07d}.jpg"}
                                   for k, _ in imgs])
            if u.path.startswith(("/img/", "/cand/")):
                parts = [urllib.parse.unquote(p) for p in u.path.split("/")]
                base = donnees.CACHE if parts[1] == "img" else edition.CAND
                if len(parts) == 4:
                    return self._fichier(_sous(base, parts[2], parts[3]))
                return self._envoyer(404, b"introuvable", "text/plain")
            p = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
            return self._fichier(_sous(WEB, p))
        except Desactive as ex:
            return self._json({"erreur": str(ex)}, 403)
        except donnees.images.Introuvable as ex:
            return self._json({"erreur": str(ex)}, 409)
        except Exception as ex:
            traceback.print_exc()
            return self._json({"erreur": f"{type(ex).__name__} : {ex}"}, 500)

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        # Requêtes de la page seulement (même origine, session ouverte)
        if not self._controle(True, u.path):
            return
        if SECU["auth"] and u.path == "/connexion":
            return self._connexion(True)
        if SECU["auth"] and u.path == "/deconnexion":
            return self._deconnexion()
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if n > MAX_CORPS:
                return self._json({"erreur": "requête trop grande"}, 413)
            q = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
            _permis(u.path)
            if u.path == "/api/emby/lire":
                return self._json(config_emby.lire(q.get("url", ""), q.get("cle", "")))
            if u.path == "/api/emby/appliquer":
                return self._json(config_emby.appliquer(q.get("url", ""), q.get("cle", ""),
                                                        q.get("choix") or [], bool(q.get("post_traitement"))))
            if u.path == "/api/emby/revoquer":
                return self._json(config_emby.revoquer(q.get("url", ""), q.get("cle", "")))
            if u.path == "/api/recalcul/maintenant":
                recalcul.maintenant()
                recalcul.assurer()
                return self._json(recalcul.etat())
            if u.path in ("/api/analyser", "/api/v1/analyser"):
                return self._json(api_externe.analyser(q))
            if u.path == "/api/enregistrer":
                return self._json(edition.enregistrer(q["nom"], q["pauses"]))
            if u.path == "/api/marque":
                m = edition.ajouter_marque(q["nom"], q)
                return self._json(_pub(q["nom"], m))
            if u.path == "/api/marque/supprimer":
                return self._json(edition.supprimer_marque(q["nom"], q["id"]))
            if u.path == "/api/candidat/tester":
                return self._json(candidat_test.demarrer(q["nom"], q["id"]))
            if u.path == "/api/candidat/installer":
                return self._json(candidat_test.installer())
            if u.path == "/api/candidat/ecarter":
                return self._json(candidat_test.ecarter(q.get("raison", "")))
            if u.path == "/api/valider":
                return self._json(gestion.integrer(q["nom"], q.get("format"), q.get("special"),
                                                   q.get("copie"), q.get("bumpers"), q.get("generique")))
            if u.path == "/api/emission/format":
                return self._json(gestion.regler_emission(q["chaine"], q["groupe"], q["format"]))
            if u.path == "/api/emission/regle":
                return self._json(gestion.regler_regle(q["chaine"], q["groupe"], q.get("bumpers"),
                                                       q.get("generique")))
            if u.path == "/api/emission/special":
                return self._json(gestion.regler_special(q["nom"], bool(q.get("special"))))
            if u.path == "/api/revision/retirer":
                return self._json(gestion.retirer(q["nom"]))
            if u.path == "/api/revision/remettre":
                return self._json(gestion.remettre(q["nom"]))
            if u.path == "/api/repere/desactiver":
                return self._json(gestion.desactiver_repere(q["fichier"]))
            if u.path == "/api/repere/activer":
                return self._json(gestion.activer_repere(q["fichier"]))
            if u.path == "/api/reparer":
                return self._json(reparer.lancer(q["nom"]))
            if u.path == "/api/reparer/revenir":
                return self._json(reparer.revenir(q["nom"]))
            if u.path in ("/api/enregistrer", "/api/exporter", "/api/valider") and \
                    reparer.etat(q.get("nom", "")).get("etat") == "en cours":
                raise ValueError("réparation en cours pour cette vidéo : attendez qu'elle soit terminée")
            if u.path == "/api/exporter":
                if reparer._occupe():
                    raise ValueError("une réparation est en cours : attendez qu'elle soit terminée")
                return self._json(exporter.lancer(q["nom"], q["destination"],
                                                  q.get("profil") or exporter.PROFIL_DEFAUT,
                                                  bool(q.get("creer_dossier"))))
            if u.path == "/api/export/deplacer":
                return self._json(exporter.deplacer_vers_bibliotheque(q["nom"]))
            if u.path == "/api/export/profil/tester":
                return self._json(exporter.tester_profil(q["profil"], q.get("nom")))
            if u.path == "/api/export/profil/enregistrer":
                return self._json(exporter.export_ffmpeg.enregistrer(q["nom"], q["profil"], bool(q.get("defaut"))))
            if u.path == "/api/export/profil/defaut":
                return self._json(exporter.export_ffmpeg.choisir(q["nom"]))
            if u.path == "/api/export/profil/supprimer":
                return self._json(exporter.export_ffmpeg.supprimer(q["nom"]))
            if u.path == "/api/original/corbeille":
                r = exporter.original_a_la_corbeille(q["nom"], q.get("portee"))
                _menage_originaux()     # enregistrement effacé : son original réparé aussi
                return self._json(r)
            if u.path.startswith("/api/claude/"):
                return self._json(_claude(u.path[12:], q))
            if u.path == "/api/menage/effacer":
                return self._json(gestion.effacer_mesures(q["noms"]))
            return self._json({"erreur": "inconnu"}, 404)
        except Desactive as ex:
            return self._json({"erreur": str(ex)}, 403)
        except (ValueError, KeyError, donnees.images.Introuvable) as ex:
            return self._json({"erreur": str(ex)}, 400)
        except Exception as ex:
            traceback.print_exc()
            return self._json({"erreur": f"{type(ex).__name__} : {ex}"}, 500)


def _claude(action, q):
    """Commandes du panneau « Claude »."""
    if action == "demarrer":
        t = q.get("tache", "question")
        etiquette = t + (f" : {q['nom']}" if q.get("nom") else "")
        # Langue de la page (T.code), si elle a son fichier ; sinon celle du système
        langue = q.get("langue") if q.get("langue") in langues.disponibles() else langues.choisir(None)
        return assistant.demarrer(etiquette, assistant.consigne(t, q.get("texte", ""), q.get("nom", ""), langue))
    s = assistant.session_courante()
    if not s:
        raise ValueError("aucune session Claude")
    if action == "repondre":
        return s.repondre(str(q["texte"]))
    if action == "decider":
        return s.decider(q["id"], bool(q["accepte"]))
    if action == "arreter":
        return s.arreter()
    if action == "fermer":
        return s.fermer()
    raise ValueError("action inconnue")


def _fini(o):
    """JSON valide : Infinity / NaN (non permis en JSON) deviennent null."""
    if isinstance(o, float) and (o != o or o in (float("inf"), float("-inf"))):
        return None
    if isinstance(o, dict):
        return {k: _fini(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_fini(v) for v in o]
    return o


def _pub(nom, m):
    """Marque pour la page : chemins remplacés par des URL /cand/…"""
    d = os.path.basename(edition.dossier_candidats(nom))
    out = dict(m)
    for k in ("fichier", "zone"):
        if m.get(k):
            out[k + "_url"] = f"/cand/{urllib.parse.quote(d)}/{urllib.parse.quote(os.path.basename(m[k]))}"
    return out


def _marques_pub(nom):
    return [_pub(nom, m) for m in edition.marques(nom)]


REPRISE_S = 120        # vérification des demandes interrompues (s)


def _reprise_demandes():
    """Reprend une analyse interrompue (Emby redémarré pendant son
    post-traitement, machine éteinte) sans attendre le prochain enregistrement :
    au démarrage de l'outil, puis toutes les REPRISE_S secondes."""
    import time
    import postprocess
    while True:
        try:
            if postprocess.relancer_interrompues():
                print("Demande interrompue : traitement relancé", flush=True)
        except Exception as ex:
            print(f"Reprise des demandes impossible : {ex}", flush=True)
        time.sleep(REPRISE_S)


def _menage_originaux():
    """Originaux mis de côté par la réparation QSF (voir reparer.menage), et
    dossier « à effacer » s'il y en a un."""
    try:
        exporter.vider_a_effacer(journal=lambda m: print(m, flush=True))
    except Exception as ex:
        print(f"Ménage « à effacer » impossible : {ex}", flush=True)
    if not exporter.videoredo_actif():
        return
    try:
        reparer.menage(journal=lambda m: print(m, flush=True))
    except Exception as ex:
        print(f"Ménage _originaux impossible : {ex}", flush=True)


def configurer_acces(reglages):
    """Règles d'accès d'après la configuration. Un serveur ouvert au réseau sans
    mot de passe ne démarre pas."""
    ecoute = reglages.get("ecoute")
    local = ecoute in ("127.0.0.1", "::1", "localhost")
    mode = str(reglages.get("authentification")).lower()
    if mode not in ("auto", "oui", "non"):
        print(f"Réglage « authentification » inconnu ({mode}) : « auto » utilisé")
        mode = "auto"
    auth = mode == "oui" or (mode == "auto" and not local)
    SECU.update(auth=auth, tls=bool(reglages.get("tls_certificat") and reglages.get("tls_cle")))
    SECU["hotes"] = SECU["hotes"] | {h.lower() for h in reglages.get("hotes_permis")}
    if not local and not auth:
        print("Authentification désactivée alors que l'outil écoute sur le réseau "
              f"({ecoute}) : à vos risques. Ne le faites que derrière un relais qui "
              "identifie les utilisateurs.", flush=True)
    if auth:
        a = acces.charger()
        if a is None:
            print("Aucun mot de passe défini. Créez-le avec :\n"
                  "    python outil\\acces.py definir\n(ou DETECTEUR_MOT_DE_PASSE et "
                  "« definir --depuis-env »).", flush=True)
            sys.exit(2)
        SECU.update(acces=a, sessions=acces.Sessions(reglages.get("session_heures")),
                    limiteur=acces.Limiteur())
        if not local and not SECU["tls"]:
            print("Attention : sans HTTPS, le mot de passe circule en clair sur le réseau. "
                  "Placez un relais HTTPS devant l'outil, ou renseignez tls_certificat et tls_cle.",
                  flush=True)
    return ecoute, local


def _sans_console(reglages):
    """Lancé par pythonw.exe (tâche planifiée de Windows) : sys.stdout et
    sys.stderr valent None, et la première ligne de journal d'une requête
    faisait planter sa réponse (l'outil « ne répondait pas »). Journal écrit
    alors dans <données>/journaux/outil.log (gardé sous 5 Mo)."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    d = reglages.donnees("journaux")
    os.makedirs(d, exist_ok=True)
    f = os.path.join(d, "outil.log")
    try:
        if os.path.getsize(f) > 5 * 1024 * 1024:
            os.replace(f, f + ".1")
    except OSError:
        pass
    h = open(f, "a", encoding="utf-8", buffering=1, errors="replace")
    sys.stdout = sys.stdout or h
    sys.stderr = sys.stderr or h
    if os.name == "nt":
        # Sans console, Windows ouvrait une fenêtre cmd pour chaque ffmpeg,
        # ffprobe ou cscript lancé (images de la ligne de temps : des fenêtres
        # qui clignotent). Tout programme lancé par l'outil l'est sans fenêtre.
        import subprocess
        init = subprocess.Popen.__init__

        def sans_fenetre(self, *a, **k):
            k["creationflags"] = k.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW
            init(self, *a, **k)
        subprocess.Popen.__init__ = sans_fenetre


def main():
    reglages = donnees.images.reglages
    _sans_console(reglages)
    ecoute, local = configurer_acces(reglages)
    port = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else reglages.get("port")
    donnees.nettoyer_cache()
    threading.Thread(target=_menage_originaux, daemon=True).start()
    threading.Thread(target=_reprise_demandes, daemon=True).start()
    recalcul.assurer()          # recalcul resté en attente (redémarrage)
    progression.assurer()       # validations d'avant : notes « sans apprentissage »
    srv = ThreadingHTTPServer((ecoute, port), Gestion)
    if SECU["tls"]:
        import ssl
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(reglages.get("tls_certificat"), reglages.get("tls_cle"))
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    url = f"{'https' if SECU['tls'] else 'http'}://{'localhost' if local else ecoute}:{port}/"
    print(f"Outil de validation : {url}  (Ctrl+C pour arrêter)"
          + ("  [mot de passe exigé]" if SECU["auth"] else ""), flush=True)
    if "--sans-navigateur" not in sys.argv and local:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
