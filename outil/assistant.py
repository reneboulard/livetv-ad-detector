"""Assistant Claude de l'outil de validation (moteur du panneau « Claude »).

Une session Claude (SDK Agent, compte Claude de l'utilisateur) tourne dans un
fil à part. La page suit le fil de travail (`evenements`), répond aux
questions (`repondre`) et décide des demandes d'autorisation (`decider`).

Permissions, en trois niveaux (décidés ici, jamais par Claude) :
  - automatique : lire dans le projet ; écrire dans outil\\claude\\travail ;
    lancer les scripts d'analyse de outils\\ ; toutes les commandes de
    outil\\assistant_outils.py, « installer » compris ; matin.py --recalibrer-tout
    (le oui de l'utilisateur dans la conversation suffit) ;
  - avec l'accord de l'utilisateur : toute autre écriture dans le projet
    (sauvegarde automatique avant), toute autre commande Python ;
  - toujours refusé : dossiers de vidéos de la configuration, effacer, Internet, commandes non Python,
    tout chemin hors du projet.
Le refus passe par un crochet PreToolUse, appliqué à chaque outil, même
quand Claude Code l'aurait permis de lui-même.
"""
import asyncio
import datetime
import json
import os
import re
import shutil
import sys
import threading
import time
import uuid

ICI = os.path.dirname(os.path.abspath(__file__))
PROJET = os.path.dirname(ICI)

# SDK Claude et ses dépendances copiés dans outil\lib_sdk : installé depuis l'app Claude (app du
# Store), pip l'avait mis dans un AppData\Roaming virtualisé, invisible au serveur lancé par lancer.cmd.
# addsitedir l'ajoute en fin de sys.path et lit pywin32.pth.
_LIB_SDK = os.path.join(ICI, "lib_sdk")
if os.name == "nt" and os.path.isdir(_LIB_SDK):
    import site
    site.addsitedir(_LIB_SDK)
WINDOWS = os.name == "nt"
_PY_WIN = r"C:\Program Files\Python311\python.exe"
PYTHON = _PY_WIN if WINDOWS else sys.executable
sys.path.insert(0, PROJET)
import reglages                       # noqa: E402
import scripts_usager                 # noqa: E402
DOSSIER = reglages.donnees_outil("claude")
TRAVAIL = os.path.join(DOSSIER, "travail")
DONNEES = reglages.donnees()          # = PROJET tant que « donnees » est vide


def _projet(c):
    """Dans le code du projet ou dans son dossier de données."""
    return _dans(c, PROJET) or _dans(c, DONNEES)
# Les dossiers de vidéos de la configuration (enregistrements, bibliothèque,
# archive) sont interdits à l'assistant.
ZONES = [os.path.normpath(reglages.get(k))
         for k in ("enregistrements", "bibliotheque", "archive") if reglages.get(k)]
ATTENTE_MAX = 30 * 60          # une demande sans réponse est refusée après 30 min
DEMARRAGE_MAX = 90             # Claude doit avoir répondu à la connexion en 90 s, sinon erreur

LECTURE = {"Read", "Glob", "Grep", "LS", "NotebookRead"}
ECRITURE = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
COMMANDE = {"Bash", "PowerShell"}
LIBRES = {"TodoWrite", "TaskCreate", "TaskUpdate", "TaskList", "TaskGet", "ToolSearch"}
INTERDITS_OUTILS = ["WebFetch", "WebSearch", "Agent", "Task"]

# Motifs refusés dans une commande
_INTERDIT_CMD = re.compile(
    r"(?i)(\b(del|erase|rd|rmdir|rm|remove-item|ri|move-item|mv|move|"
    r"format|clear-content|set-content|out-file|invoke-webrequest|iwr|invoke-restmethod|irm|"
    r"curl|wget|start-bitstransfer|net\s+use|shutdown|stop-process|kill|taskkill|reg)\b)")


# Scripts de l'utilisateur (scripts_usager.py) : exécutés avec les droits du
# détecteur, donc jamais écrits ni lancés par l'assistant.
_SCRIPTS_CMD = re.compile(r"(?i)apres_(analyse|validation|export)|scripts_usager")


def _sep(cmd):
    return cmd.replace("/", "\\").lower() if WINDOWS else cmd.replace("/", "\\")


_SEP = r"\\" if WINDOWS else "/"


def _norm(p):
    try:
        return os.path.normcase(os.path.abspath(os.path.expandvars(str(p))))
    except (TypeError, ValueError):
        return ""


def _dans(p, racine):
    p, r = _norm(p), _norm(racine)
    return bool(p) and (p == r or p.startswith(r if r.endswith(os.sep) else r + os.sep))


def _chemins(entree):
    out = [entree[k] for k in ("file_path", "path", "notebook_path") if entree.get(k)]
    # motifs de Glob / Grep : un motif absolu (C:\…, E:/…, \\serveur) est aussi un chemin
    for k in ("pattern", "glob"):
        v = str(entree.get(k) or "")
        if re.match(r"^\s*([A-Za-z]:|[\\/]{2})", v):
            out.append(re.split(r"[*?\[{]", v)[0] or v)
    return out


# Zones cherchées dans le texte d'une commande : pas celles qui contiennent le projet
# ou ses données (sinon toute commande du projet serait refusée).
ZONES_CMD = [z for z in ZONES if z != os.sep and not _dans(PROJET, z) and not _dans(DONNEES, z)]


def niveau(outil, entree):
    """('auto' | 'demander' | 'refuser', raison)"""
    if outil in INTERDITS_OUTILS or outil.startswith("mcp__"):
        return "refuser", f"outil « {outil} » non permis à l'assistant"
    if outil in LIBRES:
        return "auto", ""
    chemins = _chemins(entree)
    for c in chemins:
        if any(z != os.sep and _dans(c, z) and not _projet(c) for z in ZONES):
            return "refuser", "les dossiers de vidéos sont interdits à l'assistant"
    if outil in ECRITURE and any(_dans(c, scripts_usager.dossier()) for c in chemins):
        return "refuser", "les scripts de l'utilisateur sont interdits à l'assistant"
    if outil in LECTURE:
        if not chemins:                                   # Glob/Grep sans chemin : dossier courant
            return "auto", ""
        if all(_projet(c) for c in chemins):
            return "auto", ""
        return "refuser", "lecture hors du projet"
    if outil in ECRITURE:
        if not chemins or not all(_projet(c) for c in chemins):
            return "refuser", "écriture hors du projet"
        if all(_dans(c, TRAVAIL) for c in chemins):
            return "auto", ""
        return "demander", "modification dans le projet"
    if outil in COMMANDE:
        cmd = str(entree.get("command", ""))
        vue = cmd.replace("/", "\\").lower() if WINDOWS else cmd
        if _INTERDIT_CMD.search(cmd) or any((z.lower() if WINDOWS else z) in vue for z in ZONES_CMD):
            return "refuser", "commande interdite (dossiers de vidéos, effacement, déplacement, réseau…)"
        if _SCRIPTS_CMD.search(cmd) or _norm(scripts_usager.dossier()).replace("/", "\\") in _sep(cmd):
            return "refuser", "les scripts de l'utilisateur sont interdits à l'assistant"
        if not re.match(r'(?i)^\s*(&\s*)?["\']?(' + re.escape(PYTHON) + (r'|python(\.exe)?|py)' if WINDOWS else r'|python3?)') + r'["\']?\s', cmd + " "):
            return "refuser", "seules les commandes Python sont permises"
        hors_guillemets = re.sub(r'"[^"]*"|\'[^\']*\'', '""', cmd)   # « ; » dans un texte entre guillemets : permis
        if re.search(r"[;|`]|&&|\|\||\$\(", hors_guillemets) or "$(" in cmd or "`" in cmd:
            return "refuser", "une seule commande Python à la fois"
        # Redirection, arrière-plan ou 2e ligne : une commande « automatique »
        # pourrait sinon écrire ailleurs ou en lancer une autre.
        if re.search(r"[<>&\r\n]", re.sub(r"^\s*&\s*", "", hors_guillemets.strip())):
            return "refuser", "redirection, « & » ou commande sur plusieurs lignes non permises"
        if re.search(r'(?i)' + _SEP + r'outils' + _SEP + r'(cv|cv_detail|repere|bords)\.py\b', cmd) and " -c " not in cmd:
            return "auto", ""
        # Toutes les commandes de assistant_outils.py, « installer » compris (décision de
        # l'usager, 2026-12-06 : son oui dans la conversation suffit ; l'installation
        # sauvegarde un repère existant, et un repère se désactive dans « Gestion »).
        m = re.search(r'(?i)(^|[\\/\s"])outil[\\/]assistant_outils\.py["\']?\s+(\w+)', cmd)
        if m and " -c " not in cmd:
            return "auto", ""
        # Recalibrage de tous les profils (ce que fait déjà « ✓ Valider »), sans autre argument
        if re.search(r'(?i)(^|[\\/\s"])' + re.escape(os.path.basename(PROJET))
                     + r'[\\/]matin\.py["\']?\s+--recalibrer-tout\s*$', cmd) \
                and " -c " not in cmd:
            return "auto", ""
        return "demander", "commande Python"
    return "refuser", f"outil « {outil} » non prévu"


def _sauvegarder(chemin):
    if os.path.isfile(chemin):
        b = f"{chemin}.bak-{datetime.datetime.now():%Y-%m-%d-%H%M%S}-assistant"
        shutil.copy2(chemin, b)
        return b
    return None


class Session:
    """Une seule session à la fois (voir `session_courante`)."""

    def __init__(self, tache, consigne):
        self.id = uuid.uuid4().hex[:8]
        self.tache = tache
        self.evts = []
        self.etat = "démarrage"             # démarrage, travail, attente, terminé, arrêté, erreur
        self.attentes = {}                  # id -> {"future", "outil", "entree"}
        self._verrou = threading.Lock()
        self._loop = None
        self._client = None
        self._messages = None
        os.makedirs(TRAVAIL, exist_ok=True)
        self.journal = os.path.join(DOSSIER, f"{datetime.datetime.now():%Y%m%d-%H%M%S}-{self.id}.jsonl")
        self._stderr = []                   # dernières lignes d'erreur du CLI Claude
        self._ajouter("debut", tache=tache, texte=consigne)
        self._fil = threading.Thread(target=self._executer, args=(consigne,), daemon=True)
        self._fil.start()
        # Chien de garde : si rien n'a démarré après DEMARRAGE_MAX, erreur visible + piles des fils
        self._garde = threading.Timer(DEMARRAGE_MAX + 15, self._verifier_demarrage)
        self._garde.daemon = True
        self._garde.start()

    def _verifier_demarrage(self):
        if self.etat != "démarrage":
            return
        import faulthandler
        pile = self.journal[:-6] + ".piles.txt"
        try:
            with open(pile, "w", encoding="utf-8") as f:
                faulthandler.dump_traceback(file=f, all_threads=True)
        except OSError:
            pile = "(non écrit)"
        self.etat = "erreur"
        self._ajouter("erreur", texte=f"Claude n'a pas démarré après {DEMARRAGE_MAX + 15} s. "
                      f"Piles des fils : {pile}. Erreurs du CLI : " + (" | ".join(self._stderr[-15:]) or "aucune"))

    def _ligne_stderr(self, ligne):
        ligne = (ligne or "").rstrip()
        if ligne:
            self._stderr = (self._stderr + [ligne])[-50:]
            self._ajouter("stderr", texte=ligne[:500])

    # ------------------------------------------------------------ journal
    def _ajouter(self, type_, **kw):
        with self._verrou:
            e = {"n": len(self.evts), "t": time.time(), "type": type_, **kw}
            self.evts.append(e)
        try:
            with open(self.journal, "a", encoding="utf-8") as f:
                f.write(json.dumps(e, ensure_ascii=False, default=str) + "\n")
        except OSError:
            pass
        return e

    def evenements(self, depuis=0):
        with self._verrou:
            return {"id": self.id, "tache": self.tache, "etat": self.etat,
                    "evenements": self.evts[depuis:],
                    "attentes": [{"id": k, "outil": v["outil"], "entree": v["entree"], "raison": v["raison"]}
                                 for k, v in self.attentes.items()]}

    # ------------------------------------------------------------ permissions
    async def _crochet(self, entree, tool_use_id, ctx):
        outil = entree.get("tool_name", "")
        args = entree.get("tool_input", {}) or {}
        niv, raison = niveau(outil, args)
        if niv == "refuser":
            self._ajouter("refus", outil=outil, entree=args, raison=raison)
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                           "permissionDecision": "deny",
                                           "permissionDecisionReason": "Refusé par l'outil : " + raison}}
        if niv == "auto":
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow"}}
        return {}                         # « demander » : passe par _permission

    async def _permission(self, outil, args, ctx):
        from claude_agent_sdk import PermissionResultAllow, PermissionResultDeny
        niv, raison = niveau(outil, args)
        if niv == "refuser":              # double sûreté
            self._ajouter("refus", outil=outil, entree=args, raison=raison)
            return PermissionResultDeny(message="Refusé par l'outil : " + raison)
        if niv == "auto":
            return PermissionResultAllow()
        aid = uuid.uuid4().hex[:6]
        fut = self._loop.create_future()
        with self._verrou:
            self.attentes[aid] = {"future": fut, "outil": outil, "entree": args, "raison": raison}
            self.etat = "attente"
        self._ajouter("demande", id=aid, outil=outil, entree=args, raison=raison)
        try:
            ok = await asyncio.wait_for(fut, ATTENTE_MAX)
        except asyncio.TimeoutError:
            ok = False
        with self._verrou:
            self.attentes.pop(aid, None)
            if self.etat == "attente" and not self.attentes:
                self.etat = "travail"
        self._ajouter("decision", id=aid, outil=outil, accepte=ok)
        if not ok:
            return PermissionResultDeny(message="L'utilisateur a refusé.")
        if outil in ECRITURE:
            for c in _chemins(args):
                b = _sauvegarder(c)
                if b:
                    self._ajouter("sauvegarde", fichier=c, copie=b)
        return PermissionResultAllow()

    def decider(self, aid, accepte):
        with self._verrou:
            a = self.attentes.get(aid)
        if not a:
            raise ValueError("demande introuvable ou déjà décidée")
        self._loop.call_soon_threadsafe(lambda: a["future"].done() or a["future"].set_result(bool(accepte)))
        return {"ok": True}

    # ------------------------------------------------------------ conversation
    def repondre(self, texte):
        if self.etat in ("terminé", "arrêté", "erreur") or not self._client:
            raise ValueError("la session est terminée")
        if self.etat != "pret":
            raise ValueError("Claude travaille encore : attendez la fin de son tour")
        self._ajouter("usager", texte=texte)
        asyncio.run_coroutine_threadsafe(self._tour(texte), self._loop)
        return {"ok": True}

    def arreter(self):
        if self._loop and self._client:
            asyncio.run_coroutine_threadsafe(self._client.interrupt(), self._loop)
            for a in list(self.attentes.values()):
                self._loop.call_soon_threadsafe(lambda f=a["future"]: f.done() or f.set_result(False))
        self.etat = "arrêté"
        self._ajouter("arret")
        if self._loop:
            self._loop.call_soon_threadsafe(self._fin.set)
        return {"ok": True}

    def fermer(self):
        """Fin de la conversation (plus de réponse possible)."""
        if self._loop:
            self._loop.call_soon_threadsafe(self._fin.set)
        if self.etat not in ("arrêté", "erreur"):
            self.etat = "terminé"
        return {"ok": True}

    async def _tour(self, texte):
        from claude_agent_sdk import AssistantMessage, TextBlock, ToolUseBlock, ResultMessage, UserMessage
        self.etat = "travail"
        try:
            await self._client.query(texte)
            async for m in self._client.receive_response():
                if isinstance(m, AssistantMessage):
                    for b in m.content:
                        if isinstance(b, TextBlock) and b.text.strip():
                            self._ajouter("texte", texte=b.text)
                        elif isinstance(b, ToolUseBlock):
                            self._ajouter("outil", outil=b.name,
                                          entree={k: (str(v)[:400]) for k, v in b.input.items()})
                elif isinstance(m, ResultMessage):
                    self._ajouter("fin_tour", duree_s=round((m.duration_ms or 0) / 1000),
                                  session=m.session_id, erreur=bool(m.is_error),
                                  cout=getattr(m, "total_cost_usd", None))
            if self.etat not in ("arrêté",):
                self.etat = "pret"            # attend une réponse ou la fermeture
        except Exception as ex:               # noqa: BLE001
            self.etat = "erreur"
            self._ajouter("erreur", texte=f"{type(ex).__name__} : {ex}")

    def _executer(self, consigne):
        asyncio.run(self._principal(consigne))

    async def _principal(self, consigne):
        self._loop = asyncio.get_running_loop()
        self._fin = asyncio.Event()
        client = None
        try:
            from claude_agent_sdk import ClaudeSDKClient, ClaudeAgentOptions, HookMatcher
            opts = ClaudeAgentOptions(
                cwd=PROJET, permission_mode="default", setting_sources=["project"],
                can_use_tool=self._permission, disallowed_tools=INTERDITS_OUTILS,
                hooks={"PreToolUse": [HookMatcher(matcher=None, hooks=[self._crochet])]},
                max_turns=60, stderr=self._ligne_stderr,
                # numpy du projet (lib\) pour toutes les commandes Python que Claude lance
                env={"PYTHONPATH": os.pathsep.join(
                    p for p in (os.path.join(PROJET, "lib"), os.environ.get("PYTHONPATH")) if p)})
            client = ClaudeSDKClient(options=opts)
            try:
                await asyncio.wait_for(client.connect(), DEMARRAGE_MAX)
            except asyncio.TimeoutError:
                raise RuntimeError(f"pas de réponse de Claude à la connexion après {DEMARRAGE_MAX} s ; "
                                   "erreurs du CLI : " + (" | ".join(self._stderr[-15:]) or "aucune"))
            self._client = client
            self._ajouter("connecte")
            await self._tour(consigne)
            await self._fin.wait()            # garde la conversation ouverte pour les réponses
        except BaseException as ex:           # noqa: BLE001  (même les erreurs hors Exception)
            self.etat = "erreur"
            self._ajouter("erreur", texte=f"{type(ex).__name__} : {ex}")
        finally:
            if client is not None:
                try:
                    await asyncio.wait_for(client.disconnect(), 15)
                except BaseException:         # noqa: BLE001
                    pass
            self._client = None
            if self.etat not in ("arrêté", "erreur"):
                self.etat = "terminé"
            self._ajouter("fermeture", etat=self.etat)


# ---------------------------------------------------------------- tâches
TACHES = {
    "question": "Question de l'utilisateur, posée depuis le panneau « Claude » de l'outil de validation :\n\n{texte}",
    "candidats": """Tâche « Tester les candidats » (panneau Claude de l'outil de validation).

Outil à utiliser pour tout : "<PYTHON>" <PROJET>\\outil\\assistant_outils.py <commande>
(une commande par appel ; pour « cv », donne 600000 ms de délai à l'outil de commande ; s'il dépasse
ce délai et continue en arrière-plan, attends puis lis {travail}\\cv_resultat.txt :
même résultat, fini quand la ligne VERDICT y est).

1. `candidats` : liste les marques. Ne traite que les NOUVEAU. S'il n'y en a aucun, dis-le en une phrase et arrête.
2. `preparer` (une fois).
3. Pour chaque nouveau candidat :
   a. Choisis un NOM « INDICATIF-type-nom » (chaîne de l'enregistrement : lis mesures\\<enregistrement>.json, champ channel).
   b. `mesurer <clip> <NOM>`, puis `chercher <NOM>`. Regarde où il est reconnu, par l'image et par le son, par rapport aux limites validées.
   c. S'il n'est reconnu nulle part de façon utile, ou s'il double un repère existant : `ecarter <clip> <raison>`.
   d. Sinon, choisis les réglages comme dans ASSISTANT.md (« Tester un candidat repère ») et applique-les avec `regler` :
      son par défaut ; `mode=image` + `seuil_image` (entre le plus haut faux candidat et 1,000) si le son varie ;
      `role=pauses` s'il ouvre ou ferme les pauses ; `serie=<émission>` s'il est propre à une série ;
      sans role s'il borne le programme.
4. `cv` une seule fois, avec tous les repères de travail.
5. Présente le résultat en peu de lignes : pour chaque candidat, où il est reconnu, les réglages choisis, et le tableau avant -> après.
   Si le verdict est « RECUL », retire le repère fautif (régle-le autrement ou écarte-le) et relance `cv`.
   Si le verdict est « IMPOSSIBLE » (aucun enregistrement jugé), ne propose pas l'installation : montre la fin de la sortie et arrête-toi.
   Termine ton tour par la question : « Installer ces repères ? » et attends la réponse. N'installe rien avant un oui.
6. Après un oui : `installer <NOM> <clip>` pour chacun (le oui de l'utilisateur dans la conversation est l'accord : l'outil ne redemande pas), puis
   "<PYTHON>" <PROJET>\\matin.py --recalibrer-tout (délai 600000 ms),
   puis note l'installation : dans le README s'il existe (section des repères, et section « État » si le score change),
   dans le style existant ; sinon dans {travail}\\journal_reperes.md.
7. Résumé final en 2 ou 3 phrases.
{texte}""",
    "expliquer": """Tâche « Expliquer une validation » pour l'enregistrement « {nom} » (panneau Claude de l'outil de validation).
Tu ne modifies rien : lecture et analyse seulement.

1. Lance : "<PYTHON>" <PROJET>\\outil\\assistant_outils.py expliquer "{nom}"
   (détection comme en production, avec son journal, comparée limite par limite à la validation de l'utilisateur).
2. Pour chaque limite en ÉCART ou ≈, et pour chaque pause manquée ou en trop, explique en une ou deux phrases ce que le
   détecteur a vu et pourquoi il s'est trompé, en t'appuyant sur le journal et ASSISTANT.md : logo, noirs, grille, repère,
   profil… Cite la règle en cause. Une limite de fin de fichier à -0,5 s (marge FIN_FICHIER) n'est pas une erreur.
3. Termine par au plus deux pistes concrètes (par exemple une marque à faire dans l'outil, ou une règle à examiner),
   sans rien développer. Réponds en 15 lignes au plus.
{texte}""",
    "export": """Tâche « Examiner un export » pour l'enregistrement « {nom} » (panneau Claude de l'outil de validation).
Tu ne modifies rien : lecture et analyse seulement. Tu n'as pas accès aux vidéos.

Résultat de la vérification de l'export (JSON fourni par l'outil) :
{texte}

Explique en 10 lignes au plus pourquoi l'export a été mis « à vérifier » : compte d'images, jonctions « décalé »
ou « indécidable », rapport de VideoReDo, éléments inhabituels. La méthode de vérification est décrite dans
outil\\exporter.py et dans ASSISTANT.md (« Examiner un export »). Dis s'il s'agit plus probablement d'une fausse alerte
de la vérification ou d'un vrai défaut de l'export, et ce que l'utilisateur devrait regarder dans la vidéo, avec les temps.
""",
}


# Guide livré avec le code (README et CLAUDE.md n'existent que sur l'installation de développement)
GUIDE = ("Avant tout, lis ASSISTANT.md (guide de l'assistant, à la racine du code) : notions, "
         "permissions, choix des réglages d'un repère, règles de détection.\n\n")


# Langue de l'interface (langues.py) -> langue des réponses de Claude. Le
# CLAUDE.md de l'installation de développement demande le français : la langue
# choisie par l'utilisateur l'emporte.
LANGUES_REPONSE = {"fr": "français", "en": "anglais (English)"}


def consigne_langue(code):
    """Phrase ajoutée en tête de la consigne quand l'interface n'est pas en français."""
    nom = LANGUES_REPONSE.get(code)
    if not nom or code == "fr":
        return ""
    return (f"Langue de l'utilisateur : {nom}. Réponds-lui et écris tes messages dans cette langue, "
            "même si CLAUDE.md ou ASSISTANT.md disent le contraire ; les noms de fichiers, "
            "de réglages et de commandes restent tels quels.\n\n")


def consigne(tache, texte, nom="", langue=""):
    if tache not in TACHES:
        raise ValueError(f"tâche inconnue : {tache}")
    texte = (texte or "").strip()
    nom = (nom or "").strip().replace('"', "")
    if tache == "question" and not texte:
        raise ValueError("écrivez d'abord votre question")
    if tache in ("expliquer", "export") and not nom:
        raise ValueError("enregistrement manquant")
    if tache in ("candidats", "expliquer") and texte:
        texte = "Précision de l'utilisateur : " + texte
    modele = consigne_langue(langue) + GUIDE + TACHES[tache]
    modele = modele.replace("<PYTHON>", PYTHON).replace("<PROJET>", PROJET)   # chemins de cette installation
    if not WINDOWS:
        modele = modele.replace("\\", "/")
    return (modele.replace("{travail}", TRAVAIL).replace("{nom}", nom)
            .replace("{texte}", texte))


# ---------------------------------------------------------------- une session à la fois
_courante = None
_verrou_global = threading.Lock()


def connexion():
    """Comment l'assistant joindra Claude : « clé API », « abonnement », ou None.

    Sur sa propre machine, pour son propre usage, l'abonnement Claude suffit
    (comme sur Windows). Une installation utilisée par d'autres personnes
    (image Docker distribuée) doit avoir sa clé API : l'abonnement d'une
    personne ne sert pas aux autres."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "clé API"
    if os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        return "abonnement (jeton)"
    if WINDOWS:
        return "abonnement"
    maison = os.path.expanduser("~")
    if os.path.exists(os.path.join(maison, ".claude", ".credentials.json")):
        return "abonnement"
    try:
        with open(os.path.join(maison, ".claude.json"), encoding="utf-8") as f:
            if json.load(f).get("oauthAccount"):
                return "abonnement"
    except (OSError, ValueError, AttributeError):
        pass
    return None


def demarrer(tache, consigne):
    global _courante
    if not reglages.get("assistant"):
        raise ValueError("l'assistant Claude est désactivé (réglage « assistant »)")
    if connexion() is None:
        raise ValueError("aucune connexion à Claude : connectez Claude Code pour cet utilisateur "
                         "(« claude » puis « /login », ou « claude setup-token » et la variable "
                         "CLAUDE_CODE_OAUTH_TOKEN), ou définissez ANTHROPIC_API_KEY")
    with _verrou_global:
        if _courante and _courante.etat in ("démarrage", "travail", "attente"):
            raise ValueError("une tâche Claude est déjà en cours")
        if _courante and _courante.etat == "pret":
            _courante.fermer()
        _courante = Session(tache, consigne)
        return _courante.evenements()


def session_courante():
    return _courante
