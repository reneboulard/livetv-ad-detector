<!-- page: reference/api | Référence / API -->

# API du détecteur de publicités pour les applications externes

Version de l'API : **1**. Elle s'adresse aux applications qui veulent piloter ou
consulter le détecteur sans passer par son outil web : un plugin Emby, un agent de
conversation, un script. Le détecteur ne dépend d'aucune d'elles : il fonctionne
entièrement sans (post-traitement d'Emby, `scripts_emby/demande.sh` ou
`demande.ps1`, outil web).

## Principes

- **Lecture et demande d'analyse seulement.** Aucune route de cette API ne valide
  une pause, n'installe un repère, ne retire une révision ni n'efface un fichier.
  Ces actions restent à l'outil web (session ouverte avec le mot de passe).
- **Rapide.** Les routes lisent ce que le post-traitement a déjà écrit (fiches,
  mesures, profils). Aucune détection n'est refaite pendant un appel.
- **Stable.** Dans une même version de l'API, un champ n'est jamais retiré ni
  renommé, et son sens ne change pas. Des champs peuvent s'ajouter : un client doit
  ignorer ceux qu'il ne connaît pas. Un changement incompatible ferait passer
  `api` à 2.

## Adresse et authentification

Adresse : celle de l'outil web, par exemple `http://serveur:8765` (réglages
`ecoute` et `port` du détecteur). Toutes les réponses sont en JSON (UTF-8).

**Jeton d'API**, dans l'en-tête de chaque requête :

```
Authorization: Bearer <jeton>
```

Création, sur la machine du détecteur (le jeton n'est affiché qu'une fois ; seul
son hachage est gardé dans `acces.json`) :

```
python outil/acces.py jeton <nom> --portee analyser,lecture
python outil/acces.py jetons            # liste : nom, date, portées
python outil/acces.py retirer <nom>     # retire les jetons de ce nom
```

| Portée | Ouvre |
|---|---|
| `analyser` | `POST /api/v1/analyser` (et l'ancienne route `POST /api/analyser`) |
| `lecture` | `GET /api/v1/enregistrements`, `/api/v1/resume`, `/api/v1/file`, `/api/v1/chaines` |

Un jeton sans `--portee` n'a que `analyser` (comme les jetons créés avant les
portées). `GET /api/version` répond à tout jeton valide.

Quand l'outil n'écoute que sur `127.0.0.1` sans mot de passe (installation locale
de développement), aucune authentification n'est demandée et le nom d'hôte doit
être `localhost` ou `127.0.0.1`.

**Erreurs** : corps `{"erreur": "<message>"}` ; le message suit la langue du client (français par défaut).

| Code | Sens |
|---|---|
| 400 | demande invalide (vidéo hors des dossiers d'enregistrement, introuvable…) |
| 401 | aucun jeton, jeton inconnu, ou route réservée à l'outil web |
| 403 | jeton valide sans la portée demandée |
| 404 | enregistrement ou route inconnus |
| 500 | erreur interne (détail dans le message) |

## Routes

### `GET /api/version`

```json
{"api": 1, "application": "detecteur",
 "fonctions": ["analyser", "enregistrements", "resume", "file", "chaines", "doublons"],
 "portees": ["analyser", "lecture"]}
```

`portees` : celles du jeton utilisé (absent avec une session de l'outil). Un
client vérifie `api` et la présence d'une fonction avant de s'en servir.

### `POST /api/v1/analyser` (portée `analyser`)

Demande l'analyse d'un enregistrement terminé : mesure, détection, `.edl`, puis
coupure automatique si elle est activée sur le détecteur.

```json
{"video": "/var/lib/emby/data/livetv/recordings/Série/Season 1/Épisode.ts",
 "chaine": "WXYZ-DT", "canal": "2.1", "source": "mon-application", "forcer": false}
```

- `video` (obligatoire) : chemin **tel que le voit Emby**. Le détecteur le convertit
  avec son réglage `chemins` ; il doit tomber dans ses dossiers `enregistrements`
  ou `archive`.
- `chaine`, `canal` : nom et numéro de la chaîne d'Emby (`{channelname}`,
  `{channelnumber}`). L'indicatif (`WXYZ`) en est tiré.
- `source` (facultatif) : nom du client, noté dans l'historique.
- `forcer` (facultatif) : traiter même si la vidéo vient d'être demandée.

Réponse :

```json
{"ok": true, "doublon": false, "etat": "en attente", "demande": "20261211-062912-4abeef"}
```

- La demande entre dans la file ; le traitement démarre aussitôt en arrière-plan
  (un seul à la fois ; les autres attendent leur tour). Compter de 5 à 15 min pour
  1 h d'enregistrement, plus la coupure si elle est activée.
- **Doublons** : si la même vidéo est déjà en attente, en cours, ou a été traitée
  avec succès depuis moins de 10 minutes, rien n'est ajouté :
  `"doublon": true`, `etat` (« en attente », « en cours », « terminée ») et l'identifiant
  de la demande existante. Deux déclencheurs (post-traitement d'Emby et plugin) ne
  font donc qu'un traitement.

### `GET /api/v1/enregistrements` (portée `lecture`)

Paramètres facultatifs : `etat` (valeur exacte, voir plus bas), `chaine`
(début de l'indicatif, `WXYZ`), `limite` (50 par défaut, 500 au plus). Du plus
récent au plus ancien.

```json
{"enregistrements": [
  {"nom": "Série S01E02 Le titre", "chaine": "WXYZ",
   "groupe": "Série", "etat": "à valider", "date": "2026-12-10 16:03",
   "video_presente": true}]}
```

`etat` : `à valider`, `validé, à intégrer`, `intégré`,
`modifié depuis l'intégration`, `vidéo absente`. `nom` est l'identifiant à donner
aux autres routes.

### `GET /api/v1/resume?nom=…` ou `?video=…` (portée `lecture`)

Résumé d'un enregistrement. `video` accepte le chemin vu par Emby.

```json
{"nom": "Série S01E02 Le titre", "chaine": "WXYZ", "canal": "2.1",
 "video": "/var/lib/emby/…/Série S01E02 Le titre.ts",
 "video_presente": true, "duree": 3596.9, "detecte_le": "2026-12-10T16:03:39",
 "profil": "aucun", "etat": "validé, à intégrer",
 "pauses_detectees": [
   {"debut": 589.606, "fin": 769.619, "duree": 180.01, "dans_edl": true,
    "edl": [589.606, 769.619], "suspecte": false, "raisons": [],
    "confiance": ["sûre", "probable"]}],
 "pauses_validees": [{"debut": 591.608, "fin": 772.605, "duree": 181.0}],
 "minuterie": {"pre": 0.0, "post": 0.0, "debut": "2026-12-10T19:00:00.0000000Z",
               "fin": "2026-12-10T20:00:00.0000000Z", "nom": "Série",
               "film": false, "serie": true, "nouvelles": false, "jeunesse": false},
 "coupure": {"etat": "fait", "mode": "a_cote", "profil": "vaapi",
             "fichier": "/var/lib/emby/…/Série … - sans pub.mp4",
             "verification": {"ok": true, "images_attendues": 166798, "images_exportees": 166798}},
 "lien": "http://serveur:8765/#nom=S%C3%A9rie%20S01E02%20Le%20titre"}
```

- Temps en secondes depuis le début du fichier ; une pause est `[debut, fin[`.
- `pauses_detectees` : toutes les pauses du détecteur. `dans_edl` : écrite dans le
  `.edl` (une pause **suspecte** est gardée hors du `.edl`) ; `edl` : bornes
  réellement écrites (une limite douteuse est rentrée de quelques secondes), `null`
  hors du `.edl`. `confiance` : niveau du début et de la fin (`sûre`, `probable`,
  `douteuse`, `bord` pour le début ou la fin du fichier).
- `pauses_validees` : pauses corrigées par l'utilisateur, `null` si rien n'est
  validé. Quand elles existent, ce sont elles qui comptent.
- `minuterie` et `coupure` : `null` quand l'information manque. `coupure.etat` :
  `fait` (copie vérifiée), `à vérifier` (copie gardée à part, à regarder),
  `refus` ou `rien` (avec `raison`). `coupure.mode` : `a_cote` ou `remplacer`
  (copie sans pubs), ou `chapitre` (copie `.mkv` sans réencodage, rien de
  coupé ; `chapitres` : `[titre, début en s dans la copie]`, et `verification`
  compte les chapitres relus et les débuts de segment exacts).
- `lien` : ouvre l'enregistrement dans l'outil web (la validation se fait là, à
  l'image près).

### `GET /api/v1/file` (portée `lecture`)

```json
{"en_attente": [{"id": "…", "video": "…", "chaine": "WXYZ-DT", "source": "mon-application"}],
 "en_cours": [],
 "echecs": 0,
 "recents": [{"id": "…", "video": "…", "recue": "2026-12-11T06:29:12",
              "debut": "2026-12-11T06:29:12", "fin": "2026-12-11T06:41:03",
              "resultat": "ok"}]}
```

`recents` : les 20 dernières demandes terminées, de la plus récente à la plus
ancienne ; `resultat` : `ok` ou `echec` ; un champ `doublon` (date) indique qu'une
demande en double est arrivée pendant ce temps.

### `GET /api/v1/chaines` (portée `lecture`)

État de l'apprentissage par chaîne (validation croisée sur les révisions validées).

```json
{"chaines": [
  {"chaine": "WXYZ", "profil": "délai+modèles", "revisions": 32,
   "limites_exactes": 181, "limites": 256, "pauses_manquees": 4,
   "pauses_en_trop": 10, "mis_a_jour": "2026-12-10"}]}
```

## Ancienne route

`POST /api/analyser` (jeton de portée `analyser`) reste disponible et se comporte
comme `POST /api/v1/analyser`.

## Exemple

```
curl -s -H "Authorization: Bearer $JETON" http://serveur:8765/api/version
curl -s -H "Authorization: Bearer $JETON" -H "Content-Type: application/json" \
     -d '{"video": "/var/lib/emby/data/livetv/recordings/Film (2024)/Film (2024).ts", "chaine": "WABC-DT", "canal": "10.1", "source": "essai"}' \
     http://serveur:8765/api/v1/analyser
```

## Sécurité

- Garder le jeton secret (fichier de réglages du client, lisible par lui seul).
  Un jeton compromis se retire avec `acces.py retirer <nom>`.
- Sans HTTPS, le jeton circule en clair sur le réseau local : préférer un relais
  HTTPS (Caddy, nginx) ou `tls_certificat`/`tls_cle`, voir [Sécurité](GUIDE.md#sécurité).
- Le détecteur n'accepte que des vidéos de ses dossiers d'enregistrement : une
  demande ne peut pas lui faire lire un autre fichier.
