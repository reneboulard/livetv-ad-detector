"""Langue de l'interface : fichiers langues/<code>.json et choix de la langue.

Réglage « langue » (reglages.py) : "auto" ou un code fixe ("fr", "en"…).
  - auto, pour la page : la langue du navigateur (Accept-Language) si elle a son
    fichier, sinon l'anglais ;
  - auto, hors navigateur (journal, post-traitement) : la langue du système si
    elle a son fichier, sinon l'anglais.
Une clé absente d'une langue prend la valeur anglaise (en.json doit être complet).

Fichier de langue : dictionnaire plat {"clé": "texte"}, valeurs avec paramètres
nommés « {nom} ». Clés réservées : « _nom » (nom de la langue dans le menu),
« _locale » (mise en forme des nombres et des heures, ex. "fr-CA").
Décisions de rédaction : langues/glossaire.md.
"""
import json
import locale
import os
import re

import reglages

DOSSIER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "langues")
REPLI = "en"
_cache = {}


def disponibles():
    """Codes des langues qui ont un fichier, ex. ["en", "fr"]."""
    try:
        return sorted(f[:-5] for f in os.listdir(DOSSIER)
                      if f.endswith(".json") and f[:-5].isalpha() and len(f) <= 10)
    except OSError:
        return []


def charger(code):
    """Dictionnaire d'une langue ({} si absente ou illisible), relu s'il a changé."""
    f = os.path.join(DOSSIER, code + ".json")
    try:
        m = os.path.getmtime(f)
    except OSError:
        return {}
    if code not in _cache or _cache[code][0] != m:
        try:
            with open(f, encoding="utf-8-sig") as h:
                d = json.load(h)
            _cache[code] = (m, d if isinstance(d, dict) else {})
        except (OSError, ValueError):
            _cache[code] = (m, {})
    return _cache[code][1]


def _code(etiquette):
    """« fr-CA » ou « fr_CA.UTF-8 » -> « fr »."""
    return (etiquette or "").replace("_", "-").split("-")[0].split(".")[0].strip().lower()


def _preferences(accept_language):
    """Codes d'un en-tête Accept-Language, du plus au moins préféré."""
    out = []
    for i, part in enumerate((accept_language or "").split(",")):
        champs = part.strip().split(";")
        q = 1.0
        for c in champs[1:]:
            c = c.strip()
            if c.startswith("q="):
                try:
                    q = float(c[2:])
                except ValueError:
                    q = 0.0
        code = _code(champs[0])
        if code and code != "*" and q > 0:
            out.append((-q, i, code))
    return [c for _, _, c in sorted(out)]


def _systeme():
    for v in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        x = os.environ.get(v, "")
        if x and x.split(":")[0] not in ("C", "POSIX") and not x.startswith("C."):
            return _code(x.split(":")[0])
    try:
        x = locale.getlocale()[0]          # Windows : « French_Canada », ou « fr_CA »
    except (ValueError, TypeError):
        x = None
    if x:
        noms = {"french": "fr", "english": "en", "spanish": "es", "german": "de",
                "italian": "it", "portuguese": "pt", "dutch": "nl"}
        return noms.get(x.split("_")[0].lower(), _code(x))
    return ""


def choisir(accept_language=None):
    """Code de la langue à employer. accept_language : en-tête du navigateur
    (page) ou None (journal, post-traitement : langue du système)."""
    dispo = disponibles()
    fixe = _code(str(reglages.get("langue") or "auto"))
    if fixe and fixe != "auto":
        return fixe if fixe in dispo else (REPLI if REPLI in dispo else (dispo[0] if dispo else REPLI))
    candidats = _preferences(accept_language) if accept_language is not None else [_systeme()]
    for c in candidats:
        if c in dispo:
            return c
    return REPLI


def table(code):
    """Textes d'une langue complétés par l'anglais (clés absentes)."""
    t = dict(charger(REPLI))
    if code != REPLI:
        t.update(charger(code))
    return t


_PARAM = re.compile(r"\{([A-Za-z_]\w*)\}")


def t(cle, code=None, **params):
    """Texte d'une clé dans la langue donnée (ou celle du système), paramètres
    {nom} remplacés en une passe (une valeur qui contient « {x} » reste telle
    quelle). Clé introuvable : la clé elle-même (repérable)."""
    v = table(code or choisir()).get(cle, cle)
    if not params:
        return v
    return _PARAM.sub(lambda m: str(params[m.group(1)]) if m.group(1) in params else m.group(0), v)


# ------------------------------------------------------------ journal
# Les messages du journal (post-traitement, détection, mesure, copies,
# recalcul) sont écrits dans la langue du réglage « langue », sinon celle du
# système. Les valeurs citées (noms de fichiers, émissions, nombres) restent
# telles quelles.
ETIQUETTE = "JOURNAL : "     # ligne de résumé, reprise par postprocess.py (jamais traduite)
ETIQUETER = "DETECTEUR_ETIQUETER"   # variable posée par postprocess.py pour ses sous-processus


def j(cle, **params):
    """Message du journal dans la langue du détecteur."""
    return t(cle, None, **params)


def jr(cle, **params):
    """Message de résumé : comme j(), précédé de ETIQUETTE quand le processus est
    lancé par postprocess.py, qui ne recopie que ces lignes dans son journal
    (choix explicite, indépendant de la langue du texte)."""
    texte = t(cle, None, **params)
    return ETIQUETTE + texte if os.environ.get(ETIQUETER) == "1" else texte


def j_systeme(cle, **params):
    """Comme j(), sans lire les réglages (messages écrits pendant leur lecture,
    reglages.py) : langue du système, sinon l'anglais."""
    code = _systeme()
    return t(cle, code if code in disponibles() else REPLI, **params)


# ------------------------------------------------------------ messages du serveur
# Le serveur forme ses messages en français. À la sortie (serveur._json), les
# champs « erreur », « raison » et « etape » sont traduits dans la langue de la
# requête par cette table : (préfixe, suffixe, clé, paramètre).
#   paramètre vide : le message doit être exactement le préfixe ;
#   sinon le milieu (entre préfixe et suffixe) devient {x}, et ce qui suit le
#   suffixe est recollé tel quel (détails techniques, stderr…).
# Un message absent de la table ressort tel quel : rien ne casse.
ERREURS = [
    # --- test automatique d'un candidat (candidat_test.py)
    ("un test de candidat est déjà en cours", "", "err.candidat_en_cours", ""),
    ("marque introuvable", "", "err.candidat_marque", ""),
    ("cette marque n'a pas de clip à tester", "", "err.candidat_sans_clip", ""),
    ("aucun test réussi à installer", "", "err.candidat_rien_a_installer", ""),
    ("déjà installé", "", "err.candidat_deja_installe", ""),
    ("repère testé introuvable : refaites le test", "", "err.candidat_refaire", ""),
    ("aucun test terminé", "", "err.candidat_aucun_test", ""),
    # --- export, destination, fichiers
    ("un export est en cours : attendez qu'il soit terminé", "", "err.export_attendre_termine", ""),
    ("un export est en cours : attendez la fin", "", "err.export_attendre_fin", ""),
    ("un export est déjà en cours", "", "err.export_deja", ""),
    ("un essai de profil est déjà en cours", "", "err.essai_deja", ""),
    ("aucun enregistrement mesuré dont la vidéo existe : impossible d'essayer", "", "err.aucun_pour_essai", ""),
    ("vidéo introuvable : rien n'est enregistré", "", "err.video_introuvable_rien", ""),
    ("vidéo introuvable", "", "err.video_introuvable", ""),
    ("enregistrez d'abord les pauses : il n'y a pas de .VPrj validé", "", "err.enregistrer_d_abord", ""),
    ("VideoReDo est désactivé : choisissez un profil ffmpeg", "", "err.videoredo_desactive", ""),
    ("cette émission est à 24 images/s : VideoReDo ne la lit pas bien, choisissez un profil ffmpeg", "",
     "err.videoredo_grille", ""),
    ("avec ffmpeg, la destination doit finir par .mp4 ou .mkv", "", "err.ext_ffmpeg", ""),
    ("VideoReDo est ouvert : fermez-le avant d'exporter (l'automatisation pourrait le fermer sans sauvegarder)",
     "", "err.videoredo_ouvert_export", ""),
    ("VideoReDo est ouvert : fermez-le avant de réparer (l'automatisation pourrait le fermer sans sauvegarder)",
     "", "err.videoredo_ouvert_reparer", ""),
    ("la destination doit finir par .mp4, .mkv, .ts ou .m2ts", "", "err.ext_videoredo", ""),
    ("la destination est l'enregistrement lui-même", "", "err.dest_elle_meme", ""),
    ("aucun export « à vérifier » trouvé pour cet enregistrement", "", "err.aucun_a_verifier", ""),
    ("aucun export à regarder pour cet enregistrement", "", "err.aucun_regarder", ""),
    ("pas d'export vérifié pour cet enregistrement : l'original est conservé", "", "err.aucun_verifie", ""),
    ("aucun fichier à envoyer à la corbeille", "", "err.aucun_corbeille", ""),
    ("le fichier existe déjà : ", " (l'outil n'écrase jamais)", "err.existe_deja_jamais", "x"),
    ("le fichier existe déjà : ", "", "err.existe_deja", "x"),
    ("existe déjà : ", "", "err.existe_deja_court", "x"),
    ("fichier inattendu : ", "", "err.fichier_inattendu", "x"),
    ("choix inconnu : ", "", "err.choix_inconnu", "x"),
    ("impossible : ", " contient le dossier « à effacer » ou s'y trouve", "err.contient_a_effacer", "x"),
    ("le dossier ", " n'existe pas : confirmez sa création (ou corrigez la destination)",
     "err.dossier_confirmer", "x"),
    ("la destination doit garder l'extension de l'export (", ")", "err.extension_gardee", "x"),
    ("envoi à la corbeille refusé (code ",
     ") : un fichier est peut-être ouvert (lecture dans Emby, Explorateur) ; réessayez dans un moment",
     "err.corbeille_refusee", "x"),
    ("le dossier de la série contient l'export", "", "corbeille.avis.serie_contient_export", ""),
    # --- réparation
    ("une réparation est déjà en cours", "", "err.reparation_deja", ""),
    ("une réparation est en cours : attendez qu'elle soit terminée", "", "err.reparation_attendre", ""),
    ("réparation en cours pour cette vidéo : attendez qu'elle soit terminée", "", "err.reparation_video", ""),
    ("une réparation est en cours", "", "err.reparation_en_cours", ""),
    ("aucune réparation à annuler pour cette vidéo", "", "err.aucune_annulation", ""),
    ("les pauses ont été validées sur la vidéo réparée : revenir à l'original les rendrait fausses",
     "", "err.validees_retour", ""),
    ("la nouvelle mesure n'a rien produit", "", "err.mesure_rien", ""),
    ("l'original n'est plus là : ", "", "err.original_absent", "x"),
    ("VideoReDo a échoué (code ", ")", "err.videoredo_echoue", "x"),
    # --- édition, marques, gestion
    ("la fin doit suivre le début", "", "err.fin_suivre", ""),
    ("cadre trop petit", "", "err.cadre_petit", ""),
    ("note vide", "", "err.note_vide", ""),
    ("intervalle vide", "", "err.intervalle_vide", ""),
    ("type de marque inconnu : ", "", "err.type_marque", "x"),
    ("aucune validation enregistrée : enregistrez d'abord les pauses", "", "err.aucune_validation", ""),
    ("révision introuvable dans verites", "", "err.revision_introuvable", ""),
    ("révision retirée introuvable", "", "err.revision_retiree", ""),
    ("nom de repère invalide", "", "err.nom_repere", ""),
    ("repère introuvable", "", "err.repere_introuvable", ""),
    # --- Claude
    ("aucune session Claude", "", "err.aucune_session", ""),
    ("action inconnue", "", "err.action_inconnue", ""),
    ("demande introuvable ou déjà décidée", "", "err.demande_introuvable", ""),
    ("la session est terminée", "", "err.session_terminee", ""),
    ("Claude travaille encore : attendez la fin de son tour", "", "err.claude_encore", ""),
    ("écrivez d'abord votre question", "", "err.ecrire_question", ""),
    ("enregistrement manquant", "", "err.enregistrement_manquant", ""),
    ("l'assistant Claude est désactivé (réglage « assistant »)", "", "err.assistant_desactive", ""),
    ("une tâche Claude est déjà en cours", "", "err.tache_deja", ""),
    ("tâche inconnue : ", "", "err.tache_inconnue", "x"),
    ("aucune connexion à Claude : connectez Claude Code pour cet utilisateur (« claude » puis « /login », "
     "ou « claude setup-token » et la variable CLAUDE_CODE_OAUTH_TOKEN), ou définissez ANTHROPIC_API_KEY",
     "", "err.aucune_connexion", ""),
    ("pas de réponse de Claude à la connexion après ", " s ; ", "err.connexion_delai", "x"),
    # --- profils ffmpeg
    ("profil illisible", "", "err.profil_illisible", ""),
    ("options : une liste de mots", "", "err.options_liste", ""),
    ("trop d'options", "", "err.trop_options", ""),
    ("enregistrement trop court pour l'essai", "", "err.trop_court", ""),
    ("lecture des temps des images impossible", "", "err.temps_impossible", ""),
    ("lecture des temps des images incomplète", "", "err.temps_incomplete", ""),
    ("nom de profil : lettres, chiffres, - et _ (30 au plus), pas « auto »", "", "err.nom_profil", ""),
    ("testez d'abord ce profil tel quel : seul un profil qui a réussi son essai est enregistré",
     "", "err.tester_d_abord", ""),
    ("encodeur invalide : « ", " » (ex. libx264, h264_nvenc, h264_qsv)", "err.encodeur_invalide", "x"),
    ("options illisibles : ", "", "err.options_illissibles", "x"),
    ("option refusée dans un profil : ",
     " (découpe, filtres, son et fichier sont fixés par l'outil pour garder l'export exact)",
     "err.option_refusee", "x"),
    ("profil d'export inconnu : « ", " »", "err.profil_export_inconnu", "x"),
    ("profil inconnu : « ", " »", "err.profil_inconnu", "x"),
    ("testez d'abord le profil « ", " » sur cette machine", "err.tester_defaut", "x"),
    ("« ", " » n'est pas dans config.json", "err.pas_dans_config", "x"),
    ("ffmpeg a échoué (profil « ", " ») : ", "err.ffmpeg_echoue", "x"),
    # --- étapes (champ « etape » de l'export et de la réparation)
    ("préparation", "", "etape.preparation", ""),
    ("vérification image par image", "", "etape.verification", ""),
    ("export VideoReDo", "", "etape.export_videoredo", ""),
    ("réparation VideoReDo (QSF)", "", "etape.qsf", ""),
    ("contrôle de la copie réparée", "", "etape.controle", ""),
    ("échange des fichiers", "", "etape.echange", ""),
    ("retour à l'original", "", "etape.retour", ""),
    ("terminé", "", "etape.termine", ""),
    ("lecture des temps des images", "", "etape.temps", ""),
    ("démarrage de l'encodeur", "", "etape.demarrage_encodeur", ""),
    ("conversion de 30 s", "", "etape.essai_conversion", ""),
    ("conversion (", ")", "etape.conversion", "x"),
    # --- raisons de la coupure automatique (champ « raison »)
    ("réglage inconnu", "", "raison.reglage", ""),
    ("désactivée", "", "raison.desactivee", ""),
    ("pas de mesure", "", "raison.pas_mesure", ""),
    ("aucune pause", "", "raison.aucune_pause", ""),
    ("tout serait coupé", "", "raison.tout_coupe", ""),
    ("destination existante", "", "raison.destination", ""),
    ("aucune copie faite par le détecteur", "", "raison.aucune_copie", ""),
    ("aucune validation enregistrée", "", "raison.aucune_validation", ""),
    ("copie déjà à jour", "", "raison.deja_a_jour", ""),
    ("enregistrement déjà en .mkv", "", "raison.deja_mkv", ""),
    ("chapitres mal placés", "", "raison.chapitres_mal_places", ""),
    ("le projet validé", "", "raison.projet", ""),
    ("le .edl", "", "raison.edl", ""),
    # --- configuration avec Emby (écran Gestion)
    ("adresse d'Emby vide", "", "err.emby.adresse_vide", ""),
    ("adresse d'Emby invalide", "", "err.emby.adresse_invalide", ""),
    ("clé API vide", "", "err.emby.cle_vide", ""),
    ("Emby refuse la clé (clé inconnue, révoquée ou sans droits)", "", "err.emby.cle_refusee", ""),
    ("Emby injoignable à ", "", "err.emby.injoignable", "x"),
    ("dans un conteneur, Emby ne peut pas lancer le détecteur directement : voir le guide "
     "(bouton « ? Guide »), section 4 « Brancher Emby » (demande.sh, analyser.sh)", "", "err.emby.conteneur", ""),
    # --- sécurité, routes, API externe
    ("nom d'hôte refusé", "", "err.hote_refuse", ""),
    ("origine refusée", "", "err.origine_refusee", ""),
    ("ce jeton n'a pas la portée « ", " »", "err.jeton_portee", "x"),
    ("non connecté", "", "err.non_connecte", ""),
    ("route inconnue", "", "err.route_inconnue", ""),
    ("inconnu", "", "err.inconnu", ""),
    ("requête trop grande", "", "err.requete_trop_grande", ""),
    ("réparation en cours : la vidéo et ses mesures sont en train d'être remplacées", "", "err.reparation_remplace", ""),
    ("vidéo hors des dossiers d'enregistrement", "", "err.api.hors_dossiers", ""),
    ("vidéo introuvable : ", "", "err.video_introuvable_chemin", "x"),
    ("enregistrement inconnu", "", "err.api.enregistrement_inconnu", ""),
    ("demande sans vidéo", "", "err.demande_sans_video", ""),
    ("VideoReDo est désactivé (réglage « videoredo ») : pas de réparation ici", "", "err.videoredo_desactive_reparer", ""),
    # --- messages rares (réparation, copie à chapitres, images)
    ("relecture du .VPrj différente de ce qui a été demandé (sauvegardes : ", ")", "err.relecture_vprj", "x"),
    ("copie impossible : ", "", "err.copie_impossible", "x"),
    ("aucun segment à marquer", "", "err.aucun_segment", ""),
    ("copie illisible (aucune image)", "", "err.copie_illisible", ""),
    ("ffmpeg n'a sorti aucune image : ", "", "err.ffmpeg_aucune_image", "x"),
    ("aucune concordance exacte près de l'image ", "", "err.aucune_concordance", "x"),
    ("clip : concordance impossible (image ", ")", "err.clip_concordance", "x"),
    ("clip : fichier intermédiaire incomplet", "", "err.clip_incomplet", ""),
    # --- raisons d'une pause suspecte (fixes)
    ("aucune pub déjà entendue", "", "suspecte.aucune_pub", ""),
    ("aucune vraie limite aux deux bouts selon Claude", "", "suspecte.claude", ""),
    # --- raisons du rognage du .edl (detect.rogner_edl)
    ("limite douteuse", "", "rognage.douteuse", ""),
    ("finit après le début habituel du programme", "", "rognage.apres_debut", ""),
    ("commence avant la fin habituelle du programme", "", "rognage.avant_fin", ""),
    ("commence avant l'heure de fin prévue, sans confirmation", "", "rognage.avant_fin_prevue", ""),
]

# Messages à plusieurs valeurs : motif (groupes nommés) -> clé. Les noms des
# groupes sont les paramètres de la clé. Essayés après la table ci-dessus.
MOTIFS = [
    (r"copie incomplète : (?P<a>\d+) images contre (?P<b>\d+) dans l'original", "err.copie_incomplete"),
    (r"durée inattendue : (?P<a>\d+) s contre (?P<b>\d+) s dans l'original", "err.duree_inattendue"),
    (r"la copie a encore des sauts d'horodatage \((?P<a>\d+) reculs, (?P<b>\d+) sauts\)", "err.sauts_restants"),
    (r"(?P<a>\d+) images lues au lieu de (?P<b>\d+) mesurées : la numérotation ne concorde pas, "
     r"rien n'est exporté", "err.images_lues_export"),
    (r"(?P<a>\d+) images lues au lieu de (?P<b>\d+) mesurées : la numérotation ne concorde pas",
     "err.images_lues"),
    (r"bande non couverte après (?P<a>\d+) essais \(image (?P<b>\d+)\)", "err.bande_non_couverte"),
    (r"(?P<p>[\w.-]+) a échoué \(code (?P<c>-?\d+)\) : (?P<r>.*)", "err.programme_echoue"),
    (r"plus longue que (?P<a>[\d.]+) × (?P<b>\d+) s", "rognage.plus_longue"),
    (r"programme détecté plus de (?P<a>\d+) s avant l'horaire", "rognage.avant_horaire"),
    (r"l'encodeur du profil « (?P<a>.+?) » ne démarre pas \((?P<b>.*)\) : x264 utilisé", "err.repli_encodeur"),
    (r"(?P<a>.+) : refait avec x264", "err.repli_refait"),
    (r"pas de réponse de Claude à la connexion après (?P<s>\d+) s ; erreurs du CLI : (?P<r>.*)",
     "err.connexion_delai_cli"),
    # raisons d'une pause suspecte (detect.py, fiche .pauses.json)
    (r"plus courte \((?P<a>\d+) s\) que les pauses habituelles de l'émission \((?P<b>\d+) s et plus\)",
     "suspecte.courte_emission"),
    (r"à (?P<a>\d+) s d'une autre pause \(l'émission a au moins (?P<b>\d+) s de programme entre deux pauses\)",
     "suspecte.proche_emission"),
    (r"plus courte \((?P<a>\d+) s\) que (?P<b>\d+) s \(seuil par défaut : chaîne sans bornes apprises\)",
     "suspecte.courte_defaut"),
    (r"plus courte \((?P<a>\d+) s\) que la plus courte pause validée de la chaîne \((?P<b>\d+) s\)",
     "suspecte.courte_chaine"),
    (r"à (?P<a>\d+) s d'une autre pause \(programme minimal validé entre deux pauses : (?P<b>\d+) s\)",
     "suspecte.proche_chaine"),
]
MOTIFS = [(re.compile(m, re.S), c) for m, c in MOTIFS]
ERREURS.sort(key=lambda e: -len(e[0]))
TRADUITS = ("erreur", "raison", "etape", "raisons", "repli")   # champs de la réponse traduits
_TYPE_ERREUR = re.compile(r"^([A-Za-z_]\w*(?:Error|Exception)) : (.*)$", re.S)


def traduire_message(msg, code):
    """Traduit un message du serveur (français) ; inconnu : tel quel."""
    if not isinstance(msg, str):
        return msg
    # Erreur imprévue : le serveur la préfixe de son type (« RuntimeError : … »,
    # serveur.py) ; le message connu qui suit est traduit, sans le type.
    m = _TYPE_ERREUR.match(msg)
    if m:
        tr = traduire_message(m.group(2), code)
        return tr if tr != m.group(2) else msg
    for pre, suf, cle, param in ERREURS:
        if not param:
            if msg == pre:
                return t(cle, code)
            continue
        if not msg.startswith(pre):
            continue
        if suf:
            i = msg.find(suf, len(pre))
            if i < 0:
                continue
            return t(cle, code, x=msg[len(pre):i]) + msg[i + len(suf):]
        return t(cle, code, x=msg[len(pre):])
    for motif, cle in MOTIFS:
        m = motif.fullmatch(msg)
        if m:
            return t(cle, code, **m.groupdict())
    return msg


def traduire(objet, code):
    """Traduit récursivement les champs « erreur », « raison » et « etape »."""
    if isinstance(objet, dict):
        return {k: ((traduire_message(v, code) if not isinstance(v, list)
                     else [traduire_message(x, code) for x in v]) if k in TRADUITS
                    else traduire(v, code))
                for k, v in objet.items()}
    if isinstance(objet, list):
        return [traduire(x, code) for x in objet]
    return objet


def script_page(accept_language):
    """Contenu de /langue.js : textes de la langue choisie pour la page."""
    code = choisir(accept_language)
    tab = table(code)
    dispo = [{"code": c, "nom": charger(c).get("_nom", c)} for c in disponibles()]
    donnees = {"code": code, "locale": tab.get("_locale", code), "textes": tab,
               "reglage": str(reglages.get("langue") or "auto"), "disponibles": dispo}
    return "window.LANGUE = " + json.dumps(donnees, ensure_ascii=False) + ";\n"
