# Détecteur de publicités pour Emby — guide

<!-- page: comment | Comment ça marche -->

Le détecteur repère les pauses publicitaires des enregistrements d'Emby et
écrit, à côté de chaque vidéo, un fichier `.edl` qu'Emby utilise pour proposer
de **passer la pub**. Une page web permet de **valider** les pauses à l'image
près ; chaque validation sert à **apprendre** les habitudes de la chaîne. La
même page **exporte** une copie de la vidéo sans les pubs.

Il a été essayé avec la télévision nord-américaine captée en ondes (signal
ATSC). Il devrait fonctionner avec d'autres enregistrements d'Emby (DVB, IPTV…),
mais sans garantie : ces formats n'ont pas été essayés. Il n'est lié à aucune
chaîne : tout s'apprend à partir de **vos** enregistrements validés.

## Le chemin d'un enregistrement

```
 Emby enregistre une émission
        |
        v
 le détecteur l'analyse (quelques minutes)
        |
        v
 fichier .edl écrit à côté de la vidéo  --->  Emby propose de passer la pub
        |
        v
 vous validez les pauses dans la page web (facultatif)
        |
        v
 le détecteur apprend les habitudes de la chaîne  --->  détections suivantes meilleures
```

1. À la fin de chaque enregistrement, Emby lance le **post-traitement** : il
   prévient le détecteur, avec le chemin de la vidéo et le nom de la chaîne.
2. Le détecteur **analyse** la vidéo, puis écrit à côté d'elle un fichier
   `.edl` : la liste des pauses publicitaires.
3. Pendant la lecture, Emby lit ce fichier et propose de **passer la pub**
   (Emby 4.11 et plus ; avec Emby 4.10, le plugin ComSkipper).
4. Dans la page web du détecteur, vous pouvez **valider** les pauses : les
   corriger à l'image près au besoin, puis « ✓ Valider ».
5. Chaque validation sert à **apprendre** la chaîne et ses émissions : les
   enregistrements suivants sont mieux détectés.

## Comment il trouve les pauses

- le **logo de la chaîne**, qui disparaît pendant les pubs ;
- les **images noires** et les **silences** qui séparent deux pubs ;
- ce qu'il a **appris de vos validations** : délai du logo, durée habituelle des
  pauses, bumpers et habillages qui reviennent, pubs déjà entendues ;
- pour une émission qui revient, son **format habituel** (début, fin, nombre et
  durée des pauses).

Tout se passe sur votre machine : rien n'est envoyé ailleurs (sauf, si vous
l'activez, l'[assistant Claude](#assistant-claude-facultatif) ou
l'[aide de Claude à la détection](#aide-de-claude-à-la-détection-facultative)).

## Faut-il valider ?

Non, mais c'est ce qui le rend bon. Sans validation, le détecteur applique des
règles prudentes : le `.edl` ne contient que les pauses dont il est sûr
([réglages par défaut](#sans-validation-réglages-par-défaut)). Après 3 à 5
enregistrements validés par chaîne, les détections s'améliorent nettement.

## Ce qu'on peut faire ensuite

- **Passer la pub** dans Emby, grâce au `.edl`.
- **Exporter** une copie sans pubs dans une bibliothèque d'Emby, coupée à
  l'image près et vérifiée image par image ([Export sans pubs](#export-sans-pubs)).
- Laisser le détecteur faire tout seul, après chaque enregistrement, une copie
  sans pubs ou une copie à chapitres ([Coupure automatique](#coupure-automatique)).

## Par où commencer

1. [Téléchargement](#ce-quil-faut) : vérifier que la machine convient, puis
   télécharger et vérifier l'archive.
2. [Installation](#comment-emby-et-le-détecteur-échangent) : choisir la méthode
   selon votre Emby, puis suivre sa page.
3. [Brancher Emby](#brancher-emby) : régler le post-traitement.
4. [Premiers jours](#premiers-jours) : valider les premiers enregistrements.

<!-- page: telechargement | Téléchargement -->

## Ce qu'il faut

- Selon la [méthode choisie](#comment-emby-et-le-détecteur-échangent) : **Ubuntu**
  ou **Windows** sans Docker, ou **Docker** avec Docker Compose sous Linux ou Windows.
- **Emby** qui enregistre la télé (DVR), avec accès à ses réglages.
- Le dossier des enregistrements d'Emby, accessible au détecteur en lecture et
  écriture (il y écrit les `.edl`), que le détecteur soit installé directement
  ou dans Docker.
- Environ 40 Mo de données par heure d'enregistrement mesurée, 1 Go pour l'image.

**Machine**

| | Minimum | Recommandé |
|---|---|---|
| Processeur | 4 cœurs, 8 fils (x86-64) | 8 cœurs ou plus |
| Mémoire vive | 8 Go | 16 Go |
| Carte graphique | aucune | facultative, accélère l'export (voir [carte graphique](#utiliser-la-carte-graphique-facultatif)) |

Mémoire de pointe mesurée (le reste du système et Emby en plus) : mesure d'un
film de 2 h en 1080i 0,9 Go, détection 1 Go, export x264 0,8 Go (0,35 Go en
NVENC), recalcul des profils d'une chaîne 0,9 Go (32 validations) ; elle ne
grossit presque plus avec le nombre de validations.

Le processeur joue sur la durée, pas sur la réussite. Pour une heure de 720p :
la mesure prend environ 1 minute sur un processeur de bureau récent (12 cœurs),
7 à 8 minutes sur un petit processeur à 4 cœurs ; une copie sans pubs, de
quelques minutes (carte graphique ou processeur rapide) à une demi-heure.

Sous le minimum, ça fonctionne, avec des réserves. Essayé sur un Raspberry Pi 5
(4 cœurs ARM 64 bits, 4 Go, Raspberry Pi OS / Debian 12, avec Emby) : mesure
d'une heure en 4 à 5 minutes (H.264 720p30) ou 7 à 8 minutes (720p59,94),
0,4 à 0,5 Go par analyse. Réserves :

- une chose à la fois : si Emby transcode en logiciel pendant une analyse, les
  deux se disputent les 4 cœurs ; l'analyse ralentit et la lecture peut
  saccader. Préférez la lecture directe (par exemple un tuner qui livre déjà du
  H.264 que vos lecteurs lisent tel quel) ;
- pas d'encodeur H.264 matériel : évitez l'export et la copie sans pubs, qui
  réencodent toute la vidéo ; la [copie à chapitres](#copie-à-chapitres), sans
  réencodage, convient.

## Où trouver les versions

Les versions sont publiées sur GitHub, sans compte ni invitation :
[la plus récente](https://github.com/reneboulard/livetv-ad-detector/releases/latest), et la liste des précédentes sur la même page.
Chaque version y a l'archive du code `detecteur-<version>.tar.gz`,
`SHA256SUMS`, sa signature `SHA256SUMS.sig` et la clé publique `signataires` :
téléchargez les quatre dans un même dossier.

Une version marquée **« Pre-release »** est une version d'essai, signée de la
même façon : les mises à jour (`--update`, `-Update`) ne la prennent jamais
d'elles-mêmes. Pour l'essayer, donnez son étiquette (`--version
v2026.12.21-abc1234`, `-Version …`) ; une mise à jour sans `--version`
ramène ensuite à la dernière version officielle.

Les versions d'essai sont dans la
[liste de toutes les versions](https://github.com/reneboulard/livetv-ad-detector/releases).
Elles contiennent les derniers correctifs, en cours de validation avant la
prochaine version officielle.

L'empreinte de la clé de `signataires` doit être celle-ci : c'est elle qui
prouve que les fichiers viennent bien de l'auteur.

```sh
cut -d" " -f3- signataires | ssh-keygen -lf -    # SHA256:rhgwt8UI4Xj83+UG369HpQ9W3UObdE/GkSspKmiuu3A
```

## Vérifier et décompresser l'archive

Quelle que soit la méthode, on part de l'archive du code,
`detecteur-<version>.tar.gz`, avec `SHA256SUMS`, sa signature `SHA256SUMS.sig`
et la clé publique `signataires`, téléchargés dans un même dossier. Vérifier
(Linux, WSL ; sous Windows, dans PowerShell, avec `ssh-keygen` d'OpenSSH et
`Get-FileHash`) :

```sh
ssh-keygen -Y verify -f signataires -I detecteur@publication -n detecteur -s SHA256SUMS.sig < SHA256SUMS
sha256sum -c --ignore-missing SHA256SUMS
```

Puis décompresser ; l'archive crée un dossier `detecteur` :

```sh
tar -xzf detecteur-<version>.tar.gz          # Linux, WSL, et Windows 10 ou plus (PowerShell)
```

`<version>` est la partie du nom du fichier téléchargé (par exemple
`detecteur-1111a56.tar.gz`). Sans rien retaper, depuis le dossier du téléchargement,
ces lignes prennent l'archive du détecteur la plus récente (l'image Docker
est écartée), affichent son nom et la décompressent :

```sh
f=$(ls -t detecteur-*.tar.gz | grep -v -- -image | head -1); echo "$f"; tar -xzf "$f"    # Linux, WSL
```

```powershell
$f = Get-ChildItem detecteur-*.tar.gz -Exclude *-image* | Sort-Object LastWriteTime | Select-Object -Last 1; $f.Name; tar -xzf $f.Name    # Windows (PowerShell)
```

Les sections suivantes écrivent `tar -xzf detecteur-<version>.tar.gz` ;
l'une ou l'autre de ces lignes fait la même chose.

Le fichier `detecteur-<version>-image.tar.gz`, quand il est proposé, est
l'image Docker déjà construite (`docker load -i …`) : facultatif, les scripts
construisent l'image à partir de l'archive.

<!-- page: installation/choisir | Installation / Choisir la méthode -->

## Comment Emby et le détecteur échangent

Emby et le détecteur sont deux programmes indépendants. Le détecteur a besoin de
trois choses seulement : **voir les vidéos** (et écrire le `.edl` à côté),
**être prévenu** à la fin d'un enregistrement, et, si possible, **lire les
minuteries** d'Emby (marges, horaire). Choisissez la méthode selon la façon dont
ces trois échanges passeront chez vous.

**A. Les deux sur la même machine, sans conteneur** ([Ubuntu](#ubuntu-sans-docker), [Windows](#windows-sans-docker))

```
+--------------------------------- machine ---------------------------------+
|                                                                           |
|  +------------------+                          +------------------------+ |
|  | Emby             |  -- lance le programme ->| Détecteur (Python)     | |
|  |  enregistre la   |     postprocess.py       |  mesure, détecte       | |
|  |  vidéo           |     "{path}" …           |  outil web :8765       | |
|  |                  |                          |                        | |
|  |  lit le .edl  <--|---- même disque ---------|-> écrit le .edl        | |
|  |  minuteries   ---|---- même disque ---------|-> lues directement     | |
|  |  ffmpeg 5.1   ---|---- même programme ------|-> utilisé tel quel     | |
|  +------------------+                          +------------------------+ |
|                                                                           |
+---------------------------------------------------------------------------+
   Le plus simple : rien à partager, mêmes chemins, même compte qu'Emby.
```

**B. Le détecteur dans un conteneur** ([Docker sous Linux](#docker-sous-linux-serveur-nas), [sous Windows](#docker-sous-windows) ; ou sur une autre machine)

```
+------------ machine d'Emby ------------+      +------ conteneur du détecteur ------+
|                                        |      |                                    |
|  Emby                                  |      |  Détecteur (Python + son ffmpeg)   |
|                                        |      |                                    |
|  dossier des           <==============>|======|=> /enregistrements                 |
|  enregistrements         volume monté  |      |    lit la vidéo, écrit le .edl     |
|                          (ou Samba/NFS)|      |                                    |
|  données d'Emby        ===============>|======|=> /emby  (lecture seule)           |
|  (minuteries)            volume monté  |      |    marges, horaire, bibliothèques  |
|                                        |      |                                    |
|  post-traitement :                     |      |                                    |
|  demande.sh  ---- fichier déposé ----->|------|-> /donnees/demandes                |
|   ou analyser.sh -- HTTP + jeton ----->|------|-> :8765 /api/v1/analyser           |
|                                        |      |                                    |
|  navigateur <------ HTTP, mot de passe |------|-- outil web :8765 (port publié)    |
|                                        |      |                                    |
|  API d'Emby :8096 <-- HTTP (facultatif)|------|-- assistant « Configuration »      |
|  (pare-feu de la machine à vérifier)   |      |                                    |
+----------------------------------------+      +------------------------------------+
   Plus isolé, mais chaque flèche se règle : volumes et droits (PUID:PGID),
   traduction des chemins (CHEMINS), accès d'Emby à demandes/, pare-feu.
   Voir « Avant d'installer : vérifier l'hôte » (Docker sous Linux).
```

En résumé :

| Votre installation | Méthode |
|---|---|
| Emby installé directement sur Ubuntu ou Windows, rien en conteneur | **A** : [Ubuntu](#ubuntu-sans-docker) ou [Windows](#windows-sans-docker) |
| Serveur ou NAS où tout tourne en conteneurs | **B** : [Docker sous Linux](#docker-sous-linux-serveur-nas) |
| Windows, sans vouloir installer Python | **B** : [Docker sous Windows](#docker-sous-windows) |
| Détecteur sur une autre machine qu'Emby | **B**, avec un partage réseau (Samba, NFS) à la place des volumes et l'appel HTTP pour les demandes |

Trois méthodes, au choix :

| Méthode | Pour qui |
|---|---|
| [Ubuntu, sans Docker](#ubuntu-sans-docker) | Emby installé directement sur Ubuntu (paquet `.deb`) : le détecteur utilise le ffmpeg d'Emby et tourne sous le même utilisateur. |
| [Windows, sans Docker](#windows-sans-docker) | Emby installé directement sur Windows : le détecteur utilise le ffmpeg d'Emby et, s'il est installé, VideoReDo. |
| [Docker sous Linux](#docker-sous-linux-serveur-nas) | Serveur ou NAS qui fait déjà tourner ses services en conteneurs, Emby compris ou non. |
| [Docker sous Windows](#docker-sous-windows) | Machine Windows, sans installer Python. |

<!-- page: installation/ubuntu | Installation / Ubuntu -->

## Ubuntu, sans Docker

Essayé sur Ubuntu 24.04 et 22.04. Le script `installation/ubuntu.sh` fait
toutes les étapes ci-dessous ; elles sont décrites pour savoir ce qu'il fait,
ou pour les faire à la main.

**Ce que l'installation met en place**

| Quoi | Où | Appartient à |
|---|---|---|
| Code | `/opt/detecteur` | `root` (le service ne peut pas le modifier) |
| Python et numpy | `/opt/detecteur/.venv` | `root` |
| Lanceurs de ffmpeg | `/opt/detecteur/bin` | `root` |
| Réglages | `/opt/detecteur/config.json` | `root` |
| Données (mesures, validations, profils, mot de passe…) | `/var/lib/detecteur` | utilisateur du service |
| Service de l'outil web | `/etc/systemd/system/detecteur.service` | `root` |

L'utilisateur du service est celui d'Emby (`emby`) : le détecteur écrit les
`.edl` à côté des vidéos d'Emby et lit ses minuteries. Sans Emby sur la
machine, le script crée l'utilisateur `detecteur`.

### Ubuntu : avec le script

```sh
tar -xzf detecteur-<version>.tar.gz
sudo sh detecteur/installation/ubuntu.sh             # outil sur cette machine seulement
sudo sh detecteur/installation/ubuntu.sh --reseau    # outil ouvert au réseau local
```

Le script s'arrête au premier problème et dit lequel. À la fin, il demande le
nom d'utilisateur et le mot de passe de l'outil (10 caractères au moins), puis
affiche l'adresse de l'outil et les deux lignes à mettre dans Emby ([Brancher Emby](#brancher-emby)).
`--essai` montre ce qu'il ferait sans rien changer ; `--help` donne les autres
options (`--assistant`, `--port`, `--dossier`, `--donnees`,
`--enregistrements`, `--ffmpeg-systeme`, `--sans-service`).

**Bilan** : à la fin, le script refait toutes les vérifications (service actif
et activé au démarrage, l'outil répond à son adresse, ffmpeg et sa série,
modules Python, dossiers et droits d'écriture, mot de passe) et conclut par
`INSTALLATION RÉUSSIE` ou `INSTALLATION À CORRIGER`, avec les lignes `ERREUR`
à régler ; code de sortie 0 ou 1. Pour revérifier plus tard (après une mise à
jour d'Emby, un redémarrage…), sans rien changer :
`sudo sh /opt/detecteur/installation/ubuntu.sh --verifier`.

**Mise à jour** : décompresser la nouvelle version et relancer le même script.
Le code est remplacé ; `config.json`, les données, le mot de passe et
l'environnement Python sont gardés.

Ou, plus simple, la mise à jour depuis GitHub par l'option `--mettre-a-jour`
(ou `--update`) du script installé (versions qui ont ce script) :

```sh
sudo sh /opt/detecteur/installation/ubuntu.sh --mettre-a-jour --check   # y a-t-il une nouvelle version ?
sudo sh /opt/detecteur/installation/ubuntu.sh --mettre-a-jour           # l'installer
```

L'option confie le travail à `installation/mettre-a-jour.sh`, qu'on peut aussi
lancer directement (mêmes options).

Le script demande à GitHub la dernière version et la compare à celle installée
(fichier `VERSION`). S'il y en a une nouvelle :
- il télécharge l'archive et vérifie qu'elle vient bien de l'auteur : empreinte
  de la clé (inscrite dans le script installé, jamais tirée du téléchargement),
  signature, somme de contrôle. Au moindre écart, rien n'est installé ;
- il s'arrête sans rien changer si un traitement tourne (analyse, coupure,
  recalcul, export dans l'outil) ou si Emby enregistre (code de sortie 3 :
  relancer plus tard) ;
- il sauvegarde le code en place (`/var/backups/detecteur`, les 5 dernières),
  relance `ubuntu.sh` de la nouvelle version avec les mêmes options que
  l'installation (port, réseau, ffmpeg, assistant, relus dans `config.json`),
  et retire les fichiers qui n'existent plus dans la nouvelle version ;
- si l'installation ou son bilan échoue, il remet l'ancienne version.

Codes de sortie : 0 à jour ou mis à jour, 1 erreur, 2 nouvelle version
(`--check`), 3 traitement en cours. `--version <étiquette>` installe une version
précise (retour à une version précédente). Journal : `journalctl -t detecteur-maj`.
Une installation d'avant ce script ne connaît pas sa version : la première fois,
il réinstalle la dernière version, même si c'est déjà elle.

**Un détecteur déjà en place** : avant d'installer, le script cherche un autre
détecteur sur la machine (processus du détecteur ailleurs que dans le dossier
d'installation, conteneur `detecteur`, port de l'outil déjà pris) et s'arrête
en le nommant : vérifiez d'être sur la bonne machine. Une mise à jour du même
dossier n'est pas concernée. Pour installer quand même : `--forcer` (avec
`--port` si le port est pris).

**Désinstallation** :

```sh
sudo sh /opt/detecteur/installation/ubuntu.sh --desinstaller
```

Retire le service `detecteur` (seulement s'il lance ce dossier) et le code ; les
données (`/var/lib/detecteur`) ne sont effacées qu'après confirmation. Copiez
d'abord le script ailleurs si vous voulez le garder : il est dans le dossier
retiré. Vos propres scripts (dossier `scripts`) sont copiés dans les données,
`scripts-sauvegardes-<date>`, avant le retrait du code. Emby n'est pas modifié : videz vous-même son post-traitement. Les `.edl`
déjà écrits restent à côté des vidéos.

### Ubuntu : ce que fait le script, étape par étape

1. **Système** : lancé en `root`, depuis le dossier décompressé.
2. **Python 3.11 ou plus** (`python3 --version`). Ubuntu 24.04 a Python 3.12 ;
   Ubuntu 22.04 n'a que 3.10 : le script installe `python3.11` et
   `python3.11-venv` à côté, sans toucher au Python du système.
3. **Emby et utilisateur** : Emby Server dans `/opt/emby-server` ; dossier des
   enregistrements d'Emby (`/var/lib/emby/data/livetv/recordings` par défaut,
   sinon `--enregistrements`).
4. **Code** copié dans `/opt/detecteur`, propriété de `root`.
5. **ffmpeg** : celui d'Emby, de préférence. C'est la même série (5.1) que
   l'image Docker et que l'installation Windows, donc les mêmes mesures. Il ne se
   lance pas seul (il lui faut les bibliothèques d'Emby) : le script crée
   `/opt/detecteur/bin/ffmpeg` et `ffprobe` d'après le lanceur d'Emby
   (`/opt/emby-server/bin/emby-ffmpeg`). Sans Emby, ou avec `--ffmpeg-systeme`,
   il prend le ffmpeg d'Ubuntu (6.1 sur 24.04, 4.4 sur 22.04) : la détection
   marche, mais des mesures prises avec deux ffmpeg différents peuvent différer
   un peu. Vérification : `/opt/detecteur/bin/ffmpeg -version`.
6. **Environnement Python** : `python3 -m venv /opt/detecteur/.venv`, puis
   `pip install -r requirements.txt` (numpy, Pillow) ; avec `--assistant`, aussi
   `claude-agent-sdk`.
7. **Données et réglages** : `/var/lib/detecteur` donné à l'utilisateur du
   service ; **`/opt/detecteur/config.json`** (avec le code, pas avec les
   données) écrit s'il n'existe pas encore :

   ```json
   {
     "enregistrements": "/var/lib/emby/data/livetv/recordings",
     "emby": "/var/lib/emby",
     "bibliotheque": "/var/lib/detecteur/exports",
     "archive": "/var/lib/detecteur/archive",
     "donnees": "/var/lib/detecteur",
     "ffmpeg": "/opt/detecteur/bin/ffmpeg",
     "ffprobe": "/opt/detecteur/bin/ffprobe",
     "ecoute": "127.0.0.1",
     "port": 8765,
     "assistant": false
   }
   ```

   `ecoute` : `127.0.0.1` pour cette machine seulement, `0.0.0.0` pour le réseau
   (un mot de passe est alors obligatoire). Les bibliothèques d'export se
   choisissent ensuite dans l'outil (« ⚙ Gestion → Configuration avec Emby »).

   **Deux fichiers de réglages** :

   | Fichier | Écrit par | Contient |
   |---|---|---|
   | `/opt/detecteur/config.json` | le script, puis vous (`sudo nano`, puis `sudo systemctl restart detecteur`) | chemins, ffmpeg, port, écoute |
   | `/var/lib/detecteur/reglages-outil.json` | l'outil web (le service ne peut pas modifier `config.json`, qui appartient à `root`) | bibliothèques, Emby, profils d'export ; **l'emporte** sur `config.json` |
   Avec une carte graphique (`/dev/dri`), l'utilisateur du service est ajouté
   aux groupes `render` et `video` (export par VA-API, voir [carte graphique](#utiliser-la-carte-graphique-facultatif)).
8. **Vérification sous l'utilisateur du service** : chargement des modules,
   chemin de ffmpeg, écriture dans le dossier des enregistrements et dans les
   données. Un dossier non modifiable est signalé : sans ce droit, aucun `.edl`.
9. **Service systemd** `detecteur` (outil web), activé au démarrage ; il ne
   démarre pas tant qu'aucun mot de passe n'est défini. Commandes :
   `systemctl status detecteur`, `journalctl -u detecteur`.
10. **Mot de passe** :
    `cd /opt/detecteur && sudo -u emby env HOME=/var/lib/detecteur .venv/bin/python outil/acces.py definir <nom>`.
11. **Enregistrements déjà sur le disque** (installation neuve, bilan réussi) :
    analyse proposée, sous l'utilisateur du service ; voir [Analyser les enregistrements déjà sur le disque](#analyser-les-enregistrements-déjà-sur-le-disque).

### Ubuntu : après l'installation

- Ouvrir l'outil (`http://localhost:8765`, ou l'adresse de la machine avec
  `--reseau`) et se connecter.
- [Brancher Emby](#le-programme-de-post-traitement) (cas « installation directe »).
- Essai sur une **copie** d'un enregistrement, comme Emby l'appellera :

  ```sh
  sudo -u emby env HOME=/var/lib/detecteur /opt/detecteur/.venv/bin/python \
    /opt/detecteur/postprocess.py "/var/lib/emby/data/livetv/recordings/essai/copie.ts" "CHAINE" "2.1"
  ```

  Attendu : `copie.edl` à côté de la vidéo, et le journal du jour
  `/var/lib/emby/logs/AAAA-MM-JJ_detecteur.txt`.
- Pour exporter dans une bibliothèque d'Emby, l'utilisateur du service doit
  pouvoir y écrire (`sudo -u emby touch <dossier>/.essai && sudo -u emby rm <dossier>/.essai`) ;
  sinon l'outil refuse l'export avant de commencer.

<!-- page: installation/windows | Installation / Windows -->

## Windows, sans Docker

Essayé sur Windows 11, avec PowerShell 5.1 (celui de Windows). Le script
`installation\windows.ps1` fait toutes les étapes ci-dessous ; elles sont
décrites pour savoir ce qu'il fait, ou pour les faire à la main.

**Ce que l'installation met en place**

| Quoi | Où |
|---|---|
| Code | `C:\Program Files\Detecteur` |
| Python et numpy | `C:\Program Files\Detecteur\.venv` |
| Réglages | `C:\Program Files\Detecteur\config.json` |
| Données (mesures, validations, profils, mot de passe…) | `C:\ProgramData\Detecteur`, modifiable par les utilisateurs de la machine (Emby et l'outil y écrivent) |
| Lancement de l'outil web | tâche planifiée « Détecteur de publicités - outil web » |

### Windows : avec le script

Ouvrir PowerShell **en administrateur** (nécessaire
pour `C:\Program Files` et `C:\ProgramData`), puis :

```powershell
tar -xzf detecteur-<version>.tar.gz
cd detecteur
powershell -ExecutionPolicy Bypass -File installation\windows.ps1            # outil sur cette machine seulement
powershell -ExecutionPolicy Bypass -File installation\windows.ps1 -Reseau    # outil ouvert au réseau local
```

Le script s'arrête au premier problème et dit lequel. À la fin, il affiche
l'adresse de l'outil et les deux lignes à mettre dans Emby ([Brancher Emby](#le-programme-de-post-traitement)).
`-Essai` montre ce qu'il ferait sans rien changer. Autres options :
`-Assistant`, `-Port`, `-Dossier`, `-Donnees`, `-Emby`, `-Enregistrements`,
`-AuDemarrage` (outil lancé au démarrage de Windows plutôt qu'à l'ouverture de
session), `-SansTache`. Avec `-Dossier` et `-Donnees` hors de
`C:\Program Files` et `C:\ProgramData`, il n'a pas besoin des droits
d'administrateur (sauf `-Reseau` et `-AuDemarrage`).

**Bilan** : à la fin, le script refait toutes les vérifications (tâche
planifiée présente et outil en marche, l'outil répond à son adresse, ffmpeg et
sa série, modules Python, dossiers et droits d'écriture, mot de passe) et
conclut par `INSTALLATION RÉUSSIE` ou `INSTALLATION À CORRIGER` ; code de
sortie 0 ou 1. Pour revérifier plus tard, sans rien changer :
`powershell -ExecutionPolicy Bypass -File "C:\Program Files\Detecteur\installation\windows.ps1" -Verifier`.

**Mise à jour** : décompresser la nouvelle version et relancer le même script.
Le code est remplacé ; `config.json`, les données, le mot de passe et
l'environnement Python sont gardés.

Ou, plus simple, la mise à jour depuis GitHub par l'option `-MettreAJour` (ou
`-Update`) du script installé (versions qui ont ce script), dans
PowerShell **en administrateur**, avec le compte qui a fait l'installation :

```powershell
powershell -ExecutionPolicy Bypass -File "C:\Program Files\Detecteur\installation\windows.ps1" -MettreAJour -Check
powershell -ExecutionPolicy Bypass -File "C:\Program Files\Detecteur\installation\windows.ps1" -MettreAJour
```

L'option confie le travail à `installation\mettre-a-jour.ps1`, qu'on peut aussi
lancer directement (mêmes options).

Il fait comme le script d'Ubuntu (voir [Ubuntu, sans Docker](#ubuntu-sans-docker)) :
vérification de la clé, de la signature (`ssh-keygen`, client OpenSSH de
Windows) et de la somme ; arrêt sans rien changer si un traitement tourne ou si
Emby enregistre (code 3) ; sauvegarde du code dans
`C:\ProgramData\Detecteur\sauvegardes-code` (les 5 dernières) ; `windows.ps1`
de la nouvelle version relancé avec les mêmes options (port, réseau, assistant,
Emby, tâche au démarrage, relus dans `config.json` et la tâche planifiée) ;
ancienne version remise si l'installation ou son bilan échoue. `-Check`,
`-Force`, `-Version <étiquette>`, mêmes codes de sortie. Journal :
`C:\ProgramData\Detecteur\journaux\mise-a-jour.log`.

**« L'outil travaille … pythonw.exe » alors qu'il ne fait rien** : défaut des
versions du 18 et du 19 décembre 2026, corrigé depuis. Arrêtez l'outil, puis
relancez la mise à jour ; elle le redémarre à la fin :

```powershell
Stop-ScheduledTask "Détecteur de publicités - outil web"
```

**Un détecteur déjà en place** : avant d'installer, le script cherche un autre
détecteur sur la machine (outil ou traitement du détecteur lancé d'ailleurs,
port de l'outil déjà pris) et s'arrête en le nommant : vérifiez d'être sur la
bonne machine. Une mise à jour du même dossier n'est pas concernée. Pour
installer quand même : `-Forcer` (avec `-Port` si le port est pris).

**Désinstallation**, dans PowerShell en administrateur, depuis le dossier
décompressé :

```powershell
powershell -ExecutionPolicy Bypass -File installation\windows.ps1 -Desinstaller
```

Retire la tâche planifiée (seulement si elle lance ce dossier), l'outil en
marche, la règle du pare-feu et le code (`C:\Program Files\Detecteur`) ; les
données (`C:\ProgramData\Detecteur`) ne sont effacées qu'après confirmation.
Avec `-Dossier` et `-Donnees` si vous les aviez changés. Vos propres scripts
(dossier `scripts`) sont copiés dans les données, `scripts-sauvegardes-<date>`,
avant le retrait du code. Emby n'est pas
modifié : videz vous-même son post-traitement. Les `.edl` déjà écrits restent.

### Windows : ce que fait le script, étape par étape

1. **Système** : code présent dans le dossier décompressé, droits suffisants.
2. **Python 3.11 ou plus** : cherché avec `py.exe`, dans le `PATH` et dans les
   dossiers d'installation habituels. Le raccourci du Microsoft Store
   (`…\WindowsApps\python.exe`) est écarté : il ne fonctionne pas quand Emby
   lance le détecteur. Sans Python, le script installe Python 3.12 pour tous les
   utilisateurs (`winget install Python.Python.3.12 --scope machine`) ; sans
   `winget`, l'installer depuis python.org en cochant « Install for all users ».
3. **Emby** : ses données dans `%APPDATA%\Emby-Server` (Emby lancé par
   l'utilisateur) ou `C:\ProgramData\Emby-Server` (Emby en service), sinon
   `-Emby`. Le détecteur prend le ffmpeg d'Emby (`system\ffmpeg.exe`, série 5.1,
   la même que l'image Docker : mêmes mesures). **VideoReDo** est détecté : s'il
   est installé, l'export et la réparation des enregistrements abîmés peuvent
   l'utiliser ; sinon l'export se fait par ffmpeg.
4. **Code** copié dans `C:\Program Files\Detecteur` (`robocopy`).
5. **Environnement Python** : `python -m venv .venv`, puis
   `pip install -r requirements.txt` (numpy, Pillow) ; avec `-Assistant`, aussi
   `claude-agent-sdk`. Le Python lancé par Emby est celui de `.venv` : il voit
   numpy quel que soit le compte d'Emby.
6. **Données et réglages** : `C:\ProgramData\Detecteur`, modifiable par le
   groupe Utilisateurs. `config.json` écrit s'il n'existe pas encore. Le dossier
   des enregistrements est **déduit des minuteries d'Emby** (dossiers où il a
   réellement enregistré, par exemple `E:\Films` et `E:\Series` donnent `E:\`),
   sinon demandé, sinon `-Enregistrements` :

   ```json
   {
     "enregistrements": "E:\\",
     "enregistrements_emby": ["E:\\Films", "E:\\Series"],
     "emby": "C:\\Users\\<vous>\\AppData\\Roaming\\Emby-Server",
     "bibliotheque": "C:\\ProgramData\\Detecteur\\exports",
     "archive": "C:\\ProgramData\\Detecteur\\archive",
     "donnees": "C:\\ProgramData\\Detecteur",
     "ffmpeg": "…\\Emby-Server\\system\\ffmpeg.exe",
     "ffprobe": "…\\Emby-Server\\system\\ffprobe.exe",
     "ecoute": "127.0.0.1",
     "port": 8765,
     "videoredo": true,
     "reparation_auto": true,
     "assistant": false,
     "corbeille": ""
   }
   ```

   Ce fichier est **`C:\Program Files\Detecteur\config.json`**, avec le code
   (pas dans `C:\ProgramData\Detecteur`). Le modifier en administrateur, puis
   relancer l'outil (tâche planifiée). Les réglages que l'outil écrit lui-même
   (bibliothèques, Emby, profils d'export) vont dans ce même fichier s'il peut
   l'écrire, sinon dans `C:\ProgramData\Detecteur\reglages-outil.json`, qui
   l'emporte alors sur `config.json`.
   `corbeille` vide : les originaux effacés après un export vont dans la
   corbeille de Windows. Les bibliothèques d'export se choisissent ensuite dans
   l'outil (« ⚙ Gestion → Configuration avec Emby »).
7. **Vérification** : chargement des modules, chemin de ffmpeg, écriture dans
   le dossier des enregistrements et dans les données. Un dossier non
   modifiable est signalé : sans ce droit, aucun `.edl`.
8. **Mot de passe** : seulement avec `-Reseau` (`outil\acces.py definir`, 10
   caractères au moins). Sur cette machine seule, l'outil s'ouvre sans mot de
   passe.
9. **Pare-feu** (avec `-Reseau`) : port 8765 ouvert sur les réseaux privés.
10. **Tâche planifiée** : lance l'outil sans fenêtre (`pythonw.exe
    outil\serveur.py`) à l'ouverture de votre session, ou au démarrage de
    Windows avec `-AuDemarrage` (compte SYSTEM : il ne voit pas les lecteurs
    réseau connectés par votre session ; utiliser alors des chemins `\\serveur\…`).
    Elle est démarrée tout de suite. À la main : Planificateur de tâches, ou
    `Start-ScheduledTask "Détecteur de publicités - outil web"`.
11. **Enregistrements déjà sur le disque** (installation neuve, bilan réussi) :
    analyse proposée ; voir [Analyser les enregistrements déjà sur le disque](#analyser-les-enregistrements-déjà-sur-le-disque).

### Windows : après l'installation

- Ouvrir l'outil (`http://localhost:8765`, ou l'adresse de la machine avec
  `-Reseau`).
- [Brancher Emby](#le-programme-de-post-traitement) (cas « installation directe »).
- Essai sur une **copie** d'un enregistrement, comme Emby l'appellera :

  ```powershell
  & "C:\Program Files\Detecteur\.venv\Scripts\python.exe" "C:\Program Files\Detecteur\postprocess.py" "E:\essai\copie.ts" "CHAINE" "2.1"
  ```

  Attendu : `copie.edl` à côté de la vidéo, et le journal du jour
  `<données d'Emby>\programdata\logs\AAAA-MM-JJ_detecteur.txt`.
- Si Emby tourne comme service Windows (compte SYSTEM ou un compte dédié), ce
  compte doit pouvoir écrire dans le dossier des enregistrements et dans les
  bibliothèques d'export.

<!-- page: installation/docker-linux | Installation / Docker sous Linux -->

## Docker sous Linux (serveur, NAS)

Essayé avec Docker 26 et Docker Compose 2.26 (Debian). Le script
`installation/docker.sh` prépare les réglages, construit l'image, définit le mot
de passe, démarre le conteneur et vérifie ses droits. Il est prévu pour un Emby
installé **hors de Docker**, sur la même machine Linux ou sous Windows (avec
WSL, voir [Docker sous Windows](#docker-sous-windows)). Emby aussi dans Docker : voir [cette section](#emby-aussi-dans-docker).

**Prérequis** : Docker et Docker Compose
(`sudo apt install docker.io docker-compose-v2`, ou `docker-compose` selon la
version), et votre compte dans le groupe `docker`
(`sudo usermod -aG docker $USER`, puis rouvrir la session).

### Avant d'installer : vérifier l'hôte

Le conteneur est isolé de la machine : il ne voit que les dossiers qu'on lui
monte, il tourne sous un compte choisi, et il a sa propre adresse réseau. Cinq
échanges doivent fonctionner ; mieux vaut les vérifier **avant** de lancer le
script.

| Qui | vers qui | Comment | Ce qu'il faut |
|---|---|---|---|
| Emby | détecteur | Emby lance `demande.sh`, qui dépose un fichier dans `<données>/demandes` | le compte d'Emby peut lire `demande.sh` et écrire dans `demandes/` |
| détecteur | vidéos | lit la vidéo, écrit le `.edl` à côté | le compte du conteneur (`PUID:PGID`) peut écrire dans le dossier des enregistrements |
| détecteur | données d'Emby | lit les minuteries (marges, horaire) et les bibliothèques | dossier d'Emby monté en lecture seule |
| détecteur | Emby par le réseau | seulement l'assistant « Configuration avec Emby » (facultatif) | le pare-feu laisse le conteneur joindre le port d'Emby |
| navigateur | outil web | port publié par Docker (8765) | `127.0.0.1` (cette machine) ou réseau (`--reseau`) |

**Dossiers : vus de la machine et vus du conteneur**

| Sur la machine | Dans le conteneur | Accès | Contenu |
|---|---|---|---|
| dossier où Emby enregistre (`--enregistrements`) | `/enregistrements` | lecture et écriture | vidéos, `.edl` écrits à côté |
| dossier des exports (`--bibliotheque`) | `/bibliotheque` | lecture et écriture | copies sans pub |
| données du détecteur (`--donnees`) | `/donnees` | lecture et écriture | mesures, profils, journal, `demandes/`, mot de passe |
| données d'Emby (`--emby`) | `/emby` | lecture seule | minuteries, bibliothèques |
| chaque dossier des bibliothèques d'Emby (`/mnt/Series`…) | **même chemin** | lecture et écriture | destination des exports ; montés par le script (étape 4b) |

Emby donne au détecteur le chemin **vu par Emby** (`/srv/tv/Série/…ts`) ; la
ligne `CHEMINS` de `docker/.env` le traduit en chemin du conteneur
(`/enregistrements/Série/…ts`). Le script l'écrit lui-même. Si Emby enregistre
dans **plusieurs dossiers**, donnez leur dossier commun (`/srv/tv` pour
`/srv/tv/films` et `/srv/tv/series`).

**1. Docker répond, sous quel compte ?**

```sh
docker info >/dev/null && echo OK          # sinon : groupe docker, ou sudo devant les commandes
df -h /var/lib/docker                      # environ 1 Go libre pour l'image
```

**2. Où sont les dossiers d'Emby, et à qui ?**

```sh
id emby                                    # compte d'Emby (paquet .deb : « emby »)
ls -ld /var/lib/emby                       # données d'Emby (paquet .deb) ; image Docker d'Emby : son /config
ls -ld /srv/tv                             # dossier où Emby enregistre (Tableau de bord > Télé en direct)
```

Le conteneur prend le propriétaire du dossier des enregistrements comme
`PUID:PGID` : en général, le compte d'Emby. Il écrit donc ses `.edl` avec les
mêmes droits qu'Emby.

**3. Dossier des données : Emby doit pouvoir y entrer.** Emby dépose ses
demandes dans `<données>/demandes`. Un dossier sous `/home/<vous>` est souvent
fermé aux autres comptes : Emby ne pourrait pas y écrire, et aucun
enregistrement ne serait analysé, sans message d'erreur. Choisissez plutôt un
dossier hors de votre dossier personnel :

```sh
sudo mkdir -p /srv/detecteur
sudo chown emby:emby /srv/detecteur        # même propriétaire que les enregistrements
```

puis `--donnees /srv/detecteur` au script. Le bilan de fin vérifie cet accès.

**4. Réseau : l'outil web.** Par défaut, l'outil n'est joignable que de cette
machine (`127.0.0.1:8765`). Avec `--reseau`, Docker le publie sur toutes les
adresses de la machine. **Attention** : Docker ajoute ses propres règles
iptables pour un port publié, qui passent **avant** celles de votre pare-feu
(chaîne `INPUT`) ; un pare-feu de l'hôte ne protège donc pas ce port. L'outil
exige alors un mot de passe ; pour limiter qui peut le joindre, filtrez dans la
chaîne `DOCKER-USER` ou devant la machine (routeur, relais HTTPS).

**5. Réseau : le conteneur vers Emby** (seulement pour l'assistant
« Configuration avec Emby »). Le conteneur sort avec une adresse du réseau de
Docker (172.16 à 172.31) ; un pare-feu de l'hôte qui n'accepte Emby que depuis
le réseau local le refuse (« Emby injoignable … timed out »). Pour le savoir
avant d'installer :

```sh
docker run --rm busybox wget -qO- -T 5 http://<adresse de la machine>:8096/emby/System/Info/Public
```

Si la réponse n'arrive pas (le même essai réussit sans Docker, avec `curl`), trois choix :

- ne pas utiliser l'assistant : il est facultatif, le détecteur n'a pas besoin
  du réseau pour recevoir les demandes d'Emby ;
- autoriser le réseau de Docker vers le port d'Emby dans votre pare-feu ;
- faire partager au conteneur le réseau de la machine : fichier
  `docker/docker-compose.override.yml` ci-dessous, puis adresse d'Emby
  `http://127.0.0.1:8096` dans l'outil. Le port 8765 est alors ouvert
  directement par la machine, sans les règles de Docker (et votre pare-feu
  s'applique à lui).

```yaml
services:
  detecteur:
    network_mode: host
    ports: !reset []
```

**6. Carte graphique** (facultatif, export par VA-API) : `ls /dev/dri` doit
montrer `renderD128` ; option `--vaapi` du script.

### Docker : avec le script

```sh
tar -xzf detecteur-<version>.tar.gz
sh detecteur/installation/docker.sh            # outil sur cette machine seulement
sh detecteur/installation/docker.sh --reseau   # outil ouvert au réseau local
```

Lancé sans `sudo`, le script exige que votre compte soit dans le groupe
`docker` (et une session rouverte après l'ajout) ; sinon il s'arrête sur
« Docker ne répond pas ». On peut aussi le lancer avec `sudo` :
`sudo sh detecteur/installation/docker.sh`. Les données vont alors quand même
dans `~/detecteur-donnees` de votre compte, pas dans celui de root.

Il demande ce qu'il ne peut pas deviner (dossier des enregistrements, des
exports, des données), puis le nom d'utilisateur et le mot de passe de l'outil
(10 caractères au moins). À la fin, il affiche l'adresse de l'outil et les deux
lignes à mettre dans Emby. Options : `--enregistrements`, `--bibliotheque`,
`--donnees`, `--emby`, `--port`, `--vaapi` (export par une carte AMD ou Intel),
`--sans-bibliotheques` (ne pas monter les bibliothèques d'Emby),
`--essai` (montre ce qu'il ferait), `--help`.

**Bilan** : à la fin, le script vérifie le mot de passe, le conteneur (en
marche, nombre de redémarrages), ffmpeg dans le conteneur, les droits
d'écriture dans `/enregistrements`, `/bibliotheque` et `/donnees`, la réponse
de l'outil et le script de demande pour Emby, puis conclut par
`INSTALLATION RÉUSSIE` ou `INSTALLATION À CORRIGER` ; code de sortie 0 ou 1.
Pour revérifier plus tard : `sh detecteur/installation/docker.sh --verifier`.

**Mise à jour** : décompresser la nouvelle version, y copier l'ancien
`docker/.env` (et `docker/docker-compose.override.yml` s'il existe), relancer le
script : l'image est reconstruite et le conteneur redémarré ; les données ne
bougent pas.

Ou, plus simple, la mise à jour depuis GitHub (versions qui ont ce script),
depuis le dossier du code, avec le compte qui a installé (sans
`sudo`) ; sous Windows, dans la fenêtre WSL :

```sh
sh installation/docker.sh --mettre-a-jour --check   # y a-t-il une nouvelle version ?
sh installation/docker.sh --mettre-a-jour           # l'installer
```

L'option (ou `--update`) confie le travail à `installation/mettre-a-jour.sh`,
le même script que pour [Ubuntu, sans Docker](#ubuntu-sans-docker) : il
reconnaît une installation Docker à son `docker/.env`. Il vérifie la version
téléchargée (clé, signature, somme), attend qu'aucun traitement ne tourne,
sauvegarde le code (dossier `detecteur-sauvegardes` à côté de celui du code, les
5 dernières), met le nouveau code dans le dossier (`docker/.env`,
`docker-compose.override.yml` et les bibliothèques montées sont gardés), puis
relance `installation/docker.sh` : image reconstruite, conteneur redémarré,
bilan. Si la construction ou le bilan échoue, l'ancien code est remis et son
image refaite. Il lui faut `curl` (`sudo apt install curl` s'il manque).

**Désinstallation** (depuis le dossier du code, `detecteur/docker`) :

```sh
docker compose down            # conteneur et réseau
docker rmi detecteur:local     # image
```

puis, si vous ne gardez rien : le dossier des données (`--donnees`, avec
`sudo` : ses fichiers appartiennent au compte du conteneur) et le dossier du
code. Emby n'est pas modifié : videz vous-même son post-traitement. Les `.edl`
déjà écrits restent à côté des vidéos.

### Docker : ce que fait le script, étape par étape

1. **Docker** : présent, Compose présent, Docker répond (droits du groupe
   `docker`).
2. **Réglages** : écrit `docker/.env` s'il n'existe pas encore ([Réglages](#réglages-dockerenv)) :
   - `ENREGISTREMENTS` : le dossier d'Emby
     (`/var/lib/emby/data/livetv/recordings` s'il existe, sinon demandé) ;
   - `DONNEES` : **hors du dossier du code**, pour survivre aux mises à jour
     (`~/detecteur-donnees` par défaut) ; `BIBLIOTHEQUE` : `<données>/exports`
     par défaut ; les bibliothèques d'Emby se choisissent ensuite dans l'outil ;
   - `EMBY` : données d'Emby, lues seulement (`/var/lib/emby` s'il existe) ;
   - `PUID`, `PGID` : le propriétaire du dossier des enregistrements (les `.edl`
     sont écrits à côté des vidéos) ;
   - `CHEMINS` : traduction des chemins vus par Emby vers ceux du conteneur.
   Avec `--vaapi` : `docker/docker-compose.override.yml` donne au conteneur la
   carte graphique (`/dev/dri`, groupe `render`).
3. **Données** : dossier créé et donné à `PUID:PGID` (le conteneur tourne sous
   cet utilisateur) ; de même pour le dossier d'export s'il est vide.
4. **Image** : `docker compose build` (environ 650 Mo).
   **4b. Bibliothèques d'Emby** : le script les lit (dans un conteneur
   temporaire), montre leurs dossiers et, sur un simple Entrée, les monte dans le
   conteneur **au même chemin** (`docker/docker-compose.bibliotheques.yml`,
   lu aussi par un `docker compose` lancé à la main grâce à `COMPOSE_FILE` dans
   `.env`). Un dossier introuvable sur la machine (disque non monté) est
   signalé et laissé de côté. Refait à chaque passage du script : une
   bibliothèque ajoutée dans Emby est montée à la mise à jour suivante.
5. **Mot de passe** :
   `docker compose run --rm --entrypoint python detecteur outil/acces.py definir <nom>`.
   Sans mot de passe, l'outil web refuse de démarrer.
6. **Démarrage** : `docker compose up -d`, puis vérification que le conteneur
   peut écrire dans `/enregistrements`, `/bibliotheque`, `/donnees` et chaque
   bibliothèque montée. Un dossier refusé est signalé avec son propriétaire, le
   compte du conteneur et la commande pour lui donner le droit d'écrire
   (`setfacl`, ou `chown`).
7. **Emby** : écrit `<données>/demande.sh` (Emby sous Linux) ou
   `<données>/demande.ps1` (Emby sous Windows, avec WSL), déjà réglés sur le
   dossier `demandes` des données, et affiche les lignes du post-traitement.
8. **Enregistrements déjà sur le disque** (installation neuve, bilan réussi) :
   analyse proposée, dans le conteneur (il faut `/emby` monté) ; voir
   [Analyser les enregistrements déjà sur le disque](#analyser-les-enregistrements-déjà-sur-le-disque).

### Docker : à la main

```sh
tar -xzf detecteur-<version>.tar.gz && cd detecteur/docker
cp .env.exemple .env
nano .env                    # voir « Réglages » plus bas
docker compose run --rm --entrypoint python detecteur outil/acces.py definir <nom>
docker compose up -d --build
docker logs detecteur        # « Outil de validation : … »
```

L'outil est ensuite sur http://localhost:8765 (sur la machine elle-même).

### Réglages (`docker/.env`)

| Variable | Rôle |
|---|---|
| `ENREGISTREMENTS` | dossier où Emby enregistre (obligatoire) |
| `BIBLIOTHEQUE` | dossier où vont les exports sans pubs (obligatoire) |
| `DONNEES` | données du détecteur, **à sauvegarder** (défaut : `./donnees` ; le script les met hors du dossier du code) |
| `UTILISATEUR`, `MOT_DE_PASSE_FICHIER` | accès à la page web, au **premier** démarrage seulement ; le fichier contient le mot de passe (10 caractères au moins) et son chemin est celui **vu du conteneur** (le plus simple : le déposer dans les données, `/donnees/…`, puis l'effacer). `MOT_DE_PASSE` marche aussi, mais reste visible dans l'environnement du conteneur. Plus simple encore : `docker compose run --rm --entrypoint python detecteur outil/acces.py definir <nom>` avant le premier démarrage |
| `CHEMINS` | correspondance des chemins vus par Emby et par le détecteur (JSON, voir [Chemins](#chemins)) |
| `EMBY` | dossier de données d'Emby, en lecture seule, facultatif : le détecteur y lit les marges réelles de chaque enregistrement |
| `PORT`, `PUBLIER` | port de la page ; `PUBLIER=127.0.0.1` : cette machine seulement ; `0.0.0.0` : tout le réseau (voir [Sécurité](#sécurité)) |
| `PUID`, `PGID` | utilisateur Linux propriétaire des `.edl` écrits à côté des vidéos (`id -u`, `id -g`) |
| `TZ` | fuseau horaire des journaux |
| `VAAPI`, `RENDER_GID` | export par une carte AMD ou Intel (voir [carte graphique](#utiliser-la-carte-graphique-facultatif)) |

Changer le mot de passe plus tard :
`docker compose exec detecteur python outil/acces.py definir <utilisateur>`.

D'autres réglages existent (voir `config.exemple.json`) ; chacun se donne aussi
par une variable `DETECTEUR_<CLÉ>` dans `docker-compose.yml`, par exemple
`DETECTEUR_GRILLE_CHAINES: '["WXYZ"]'`.

<!-- page: installation/docker-windows | Installation / Docker sous Windows -->

## Docker sous Windows

Deux façons :

- **Docker Desktop** (le plus simple au quotidien) : installer Docker Desktop,
  puis les mêmes commandes que pour [Docker sous Linux](#docker-sous-linux-serveur-nas) dans PowerShell, depuis le dossier
  `detecteur\docker`. Les chemins Windows s'écrivent `E:/Enregistrements`.
  *Pas encore essayé avec ce projet.*
- **Docker dans WSL** (essayé) : `wsl --install -d Debian` (puis redémarrer),
  dans Debian `sudo apt install docker.io docker-compose` et
  `sudo usermod -aG docker $USER` (puis rouvrir la session Debian), enfin les
  commandes de [Docker sous Linux](#docker-sous-linux-serveur-nas) depuis `/mnt/c/…/detecteur/docker`. Les disques Windows y sont sous
  `/mnt/c`, `/mnt/e`… Le script `installation/docker.sh` y fonctionne aussi :
  il reconnaît WSL, traduit les chemins `/mnt/e/…` en `E:\…` pour Emby
  (`CHEMINS`), cherche les données d'Emby sous `/mnt/c/Users/*/AppData/Roaming`,
  met les données du détecteur dans `C:\detecteur-donnees` (vu de Windows) et
  écrit le `demande.ps1` à donner à Emby.
  **Attention : WSL éteint Debian, et donc le détecteur, quelques minutes après
  la fermeture de la dernière fenêtre WSL.** Il faut garder une session ouverte,
  par exemple une tâche planifiée Windows à l'ouverture de session qui lance
  `wsl.exe -d Debian --exec sleep infinity`. Sans cela, Emby dépose ses demandes,
  qui ne sont traitées qu'au prochain démarrage de Debian.

<!-- page: installation/emby | Installation / Brancher Emby -->

## Brancher Emby

À la fin de chaque enregistrement, Emby lance un **programme de
post-traitement** (réglages du DVR / de la télé en direct d'Emby) avec le chemin
de la vidéo, le nom et le numéro de la chaîne. Ce programme dépose une demande
dans le dossier `demandes` des données ; le détecteur la traite dans les
30 secondes. Si le détecteur est arrêté, la demande attend.

**Assistant de configuration** (outil web, « ⚙ Gestion » → « Configuration avec
Emby ») : créez dans Emby une clé API temporaire (Tableau de bord → Clés API),
donnez-la à l'assistant avec l'adresse d'Emby. Il lit les bibliothèques (type,
dossiers, dossier vu par le détecteur ? écriture permise ?), les dossiers
d'enregistrement et le post-traitement en place, vous laisse choisir les
bibliothèques proposées à l'export, écrit ces réglages dans `config.json`
(sauvegarde faite avant) et, si vous cochez la case, règle le post-traitement
dans Emby (installation directe seulement ; dans un conteneur, voir [le programme](#le-programme-de-post-traitement)). La
clé n'est écrite nulle part. Les réglages vont dans `config.json` s'il est modifiable, sinon dans `<données>/reglages-outil.json` (qui l'emporte sur `config.json`). Détruisez la clé à la fin (bouton « Détruire la clé
dans Emby »). Pour remettre à jour après un changement dans Emby : une nouvelle
clé temporaire, et refaire l'assistant.

### Le programme de post-traitement

- **Installation directe ([Ubuntu](#ubuntu-sans-docker), [Windows](#windows-sans-docker))** : Emby lance le détecteur lui-même.
  Dans Emby, **Télé en direct → Post-traitement**, en **deux champs séparés**
  (tout mettre dans le premier donne « No such file or directory ») :
  - Ubuntu : application `/opt/detecteur/.venv/bin/python`, arguments
    `/opt/detecteur/postprocess.py "{path}" "{channelname}" "{channelnumber}"`
  - Windows : application `C:\Program Files\Detecteur\.venv\Scripts\python.exe`, arguments
    `"C:\Program Files\Detecteur\postprocess.py" "{path}" "{channelname}" "{channelnumber}"`

  Ou, depuis l'outil : « ⚙ Gestion → Configuration avec Emby », avec une clé
  API temporaire, case « Régler le post-traitement dans Emby ».
- **Emby sous Windows** : `scripts_emby\demande.ps1`. Y remplacer
  `$File = "C:\detecteur\demandes"` par le dossier `demandes` de vos données
  (`DONNEES`, vu de Windows). Dans Emby :
  - programme : `powershell.exe`
  - arguments : `-NoProfile -ExecutionPolicy Bypass -File "C:\detecteur\demande.ps1" "{path}" "{channelname}" "{channelnumber}"`
- **Emby sous Linux ou dans Docker** : `scripts_emby/demande.sh`. Y remplacer
  `FILE=…` par le dossier `demandes` des données **tel qu'Emby le voit** (dans
  Docker, monter ce dossier dans le conteneur d'Emby aussi). Dans Emby :
  - programme : `/chemin/vers/demande.sh`
  - arguments : `"{path}" "{channelname}" "{channelnumber}"`
- **Par le réseau, sans dossier partagé** : `POST /api/v1/analyser` avec un jeton,
  créé par `docker compose exec detecteur python outil/acces.py jeton emby`
  (affiché une seule fois). Corps JSON : `{"video": …, "chaine": …, "canal": …}`,
  en-tête `Authorization: Bearer <jeton>`. Le traitement démarre aussitôt.
  Prêt à l'emploi sous Linux : `scripts_emby/analyser.sh` (programme `/bin/sh`,
  arguments `/chemin/vers/analyser.sh "{path}" "{channelname}" "{channelnumber}"` ;
  réglages `DETECTEUR_URL` et `DETECTEUR_JETON_FICHIER`, fichier qui contient le
  jeton). Différence avec le dossier : si le détecteur est arrêté, la demande
  est perdue au lieu d'attendre.
- **Par un plugin Emby ou une autre application** (facultatif) : voir l'[API](API.md).
  Un jeton peut porter la portée `analyser` (demander une analyse) et `lecture`
  (consulter enregistrements, pauses, file, chaînes) :
  `python outil/acces.py jeton plugin --portee analyser,lecture`. Aucune portée
  ne permet de valider, d'installer ou d'effacer. `acces.py jetons` les liste,
  `acces.py retirer <nom>` en retire un.

Une même vidéo demandée deux fois (par exemple par le post-traitement **et** par un
plugin) n'est traitée qu'une fois : la seconde demande est ignorée si la première
est en attente, en cours ou réussie depuis moins de 10 minutes.

### Chemins

Emby et le détecteur ne voient pas toujours la vidéo au même endroit. Exemples
pour `CHEMINS` :

- Emby sous Windows, enregistrements sur `E:\` :
  `CHEMINS=[["E:\\","/enregistrements/"],["F:\\","/bibliotheque/"]]`
- Emby dans Docker, enregistrements montés sur `/recordings` :
  `CHEMINS=[["/recordings/","/enregistrements/"]]`

**Bibliothèques.** L'export propose les bibliothèques d'Emby ([Export sans pubs](#export-sans-pubs)), avec
les chemins qu'Emby leur donne : le conteneur doit voir leurs dossiers. Monter
chaque disque de bibliothèque et le traduire dans `CHEMINS` ; par exemple, Emby
sous Windows avec des bibliothèques sur `F:\` et `G:\` : volumes
`/mnt/f:/bibliotheque` et `/mnt/g:/bibliotheque-g` (`docker-compose.yml`), et
`CHEMINS=[["E:\\","/enregistrements/"],["F:\\","/bibliotheque/"],["G:\\","/bibliotheque-g/"]]`.
Le plus simple, si Emby est dans Docker : monter les mêmes dossiers **aux mêmes
chemins** dans les deux conteneurs (rien à traduire). Une bibliothèque que le
conteneur ne voit pas est montrée « introuvable » et l'export y est refusé.
Pour que la liste soit lue, monter aussi les données d'Emby (`EMBY`, lecture
seule) : le dossier `Emby-Server` sous Windows, `/var/lib/emby` pour un Emby
installé sous Linux, `/config` de l'image d'Emby.

Vérification : `docker logs detecteur`, puis le journal
`<DONNEES>/journaux/AAAA-MM-JJ_detecteur.txt`. « Fichier vidéo introuvable » signale
un réglage `CHEMINS` à corriger.

### Nom de la chaîne

Le détecteur apprend **par chaîne**, d'après le nom qu'Emby donne
(« WXYZ-DT » devient « WXYZ »). Garder les mêmes noms de chaînes dans Emby.

### Emby aussi dans Docker

Exemple complet : `docker/docker-compose.emby.yml` (image officielle
`emby/embyserver`, essayée en 4.10.3 et en beta 4.11.0.24) :

```sh
docker compose -f docker-compose.emby.yml up -d --build
```

- **Même utilisateur des deux côtés** : `UID`/`GID` d'Emby égaux à `PUID`/`PGID`
  du détecteur. Le détecteur écrit les `.edl` à côté des vidéos ; Emby doit
  pouvoir les lire.
- **Dossier d'enregistrement** : par défaut, l'image d'Emby enregistre dans
  `/config/data/livetv/recordings`. Dans Emby (Télé en direct → Paramètres du
  DVR), mettre le dossier d'enregistrement, et ceux des séries et des films s'ils
  apparaissent, à `/enregistrements`. Si vous gardez l'emplacement par défaut,
  montez-le dans le détecteur sous `/enregistrements` **en écriture** et réglez
  `CHEMINS=[["/config/data/livetv/recordings/","/enregistrements/"]]`. Sans l'un
  ou l'autre, le journal dit « Fichier vidéo introuvable ».
- **Post-traitement** : l'image d'Emby n'a ni bash ni Python, mais elle a `sh` et
  `wget` (busybox). Programme `/bin/sh`, arguments
  `/scripts/demande.sh "{path}" "{channelname}" "{channelnumber}"` (par le dossier
  partagé `demandes`) ou `/scripts/analyser.sh …` (par l'API, adresse
  `http://detecteur:8765`, le nom du service ; jeton dans le fichier
  `DETECTEUR_JETON_FICHIER`, lisible par l'utilisateur d'Emby seulement).
- **Configuration d'Emby en lecture seule** dans le détecteur
  (`/emby/programdata`) : il y lit les minuteries (marges réelles) et les
  bibliothèques proposées à l'export. Son journal va alors dans
  `<DONNEES>/journaux`, pas dans celui d'Emby.
- **Bibliothèques** : `BIBLIOTHEQUE` est montée sur `/bibliotheque` dans les deux
  conteneurs. Créer les bibliothèques d'Emby dans ce dossier
  (`/bibliotheque/Series`, `/bibliotheque/Films`…) : le détecteur les voit au même
  chemin. Une bibliothèque sur un autre disque : la même ligne de volume dans les
  deux services.
- **Passer la pub** : Emby 4.11 et plus lit les `.edl` lui-même. Emby 4.10 a besoin
  du plugin ComSkipper (hors du catalogue d'Emby : déposer `ComSkipper.dll` dans
  `<config d'Emby>/plugins`, puis redémarrer Emby).
- Un plugin d'Emby s'installe de la même façon dans le conteneur : fichier `.dll`
  dans `/config/plugins`, puis redémarrage.

<!-- page: installation/claude | Installation / Connecter Claude -->

## Connecter Claude (facultatif)

**Le détecteur fonctionne sans Claude.** Cette page sert à activer, au choix :

| Ce que vous activez | Ce que ça fait | Réglage |
|---|---|---|
| [Aide de Claude à la détection](#aide-de-claude-à-la-détection-facultative) | relit les limites incertaines après chaque enregistrement | `claude_detection` |
| [Assistant Claude](#assistant-claude-facultatif) | bouton « ✦ Claude » de l'outil | `assistant` |

Avant de commencer, lisez ce que l'aide
[rapporte et coûte](#aide-de-claude-à-la-détection-facultative).

### Abonnement ou clé API

| | Abonnement Claude | Clé API |
|---|---|---|
| Pour qui | votre machine, votre usage | pas d'abonnement, ou installation utilisée par d'autres |
| Paiement | compte dans les limites de l'abonnement | chaque question est facturée |
| Où l'obtenir | jeton de `claude setup-token`, ou connexion `/login` (Windows) | console d'Anthropic |
| Variable | `CLAUDE_CODE_OAUTH_TOKEN` | `ANTHROPIC_API_KEY` |

- **Jamais les deux à la fois** : la clé API l'emporte, et chaque question est
  alors facturée.
- L'abonnement d'une personne ne doit pas servir aux autres : une installation
  utilisée par plusieurs personnes doit avoir sa clé API.
- Le jeton et la clé sont des **secrets** : ne les mettez ni dans un message, ni
  dans une capture d'écran, ni dans une demande sur GitHub.

**Obtenir un jeton d'abonnement** (Pro, Max ou autre abonnement payant), sur
n'importe quel ordinateur, même sans écran :

1. Installer [Claude Code](https://code.claude.com/docs/en/setup).
2. Dans un terminal :

   ```sh
   claude setup-token
   ```

3. Le navigateur s'ouvre : connectez-vous à votre compte Claude et autorisez
   l'accès. Sur une machine sans écran, copiez le lien affiché dans le terminal
   et ouvrez-le dans le navigateur d'un autre ordinateur.
4. Copiez le jeton affiché dans le terminal. Il n'est enregistré nulle part et
   vaut un an ; il faudra alors en refaire un.

Le jeton n'est lié à aucune machine. Faites-en un par installation : dans votre
compte Claude, la liste des appareils connectés montre chaque « Jeton Claude
Code », et vous pourrez en révoquer un sans toucher aux autres.

**Obtenir une clé API** : créez-la dans la
[console d'Anthropic](https://console.anthropic.com/), et fixez-y un plafond de
dépenses.

### Claude sous Ubuntu

Pour l'installation directe, avec Emby installé par son paquet (service
`emby-server`).

1. **Module de Claude**, sauf si l'installation a été faite avec `--assistant` :

   ```sh
   sudo /opt/detecteur/.venv/bin/pip install claude-agent-sdk
   ```

2. **Fichier du secret** :

   ```sh
   sudo nano /etc/detecteur.env
   ```

   Avec un abonnement :

   ```
   CLAUDE_CODE_OAUTH_TOKEN=votre jeton
   DETECTEUR_CLAUDE_DETECTION=true
   ```

   Ou avec une clé API :

   ```
   ANTHROPIC_API_KEY=votre clé
   DETECTEUR_CLAUDE_DETECTION=true
   ```

   Le nom, le `=` et la valeur sont sur la même ligne, sans espace autour du `=`
   ni guillemets. La deuxième ligne active l'aide à la détection. Puis :

   ```sh
   sudo chmod 600 /etc/detecteur.env
   ```

3. **Essai de la connexion**, avec le compte et le fichier que la détection
   emploiera. Réponse attendue : `OK`.

   ```sh
   sudo systemd-run --pipe --wait --uid=emby -p EnvironmentFile=/etc/detecteur.env --setenv=HOME=/var/lib/detecteur sh -c '/opt/detecteur/.venv/lib/python3*/site-packages/claude_agent_sdk/_bundled/claude -p "Réponds seulement OK" --model opus'
   ```

4. **Donner ce fichier à Emby** : c'est Emby qui lance la détection, et sans cette
   étape Claude n'est jamais consulté.

   ```sh
   sudo systemctl edit emby-server
   ```

   Ajoutez ces deux lignes à l'endroit indiqué par l'éditeur. Elles restent en
   place après une mise à jour d'Emby.

   ```
   [Service]
   EnvironmentFile=-/etc/detecteur.env
   ```

5. **Redémarrer**, quand rien n'est en lecture ni en enregistrement :

   ```sh
   sudo systemctl restart emby-server detecteur
   ```

6. **Vérifier qu'Emby a reçu les deux lignes**, sans les afficher. Réponse
   attendue : `2`.

   ```sh
   sudo sh -c 'tr "\0" "\n" < /proc/$(systemctl show -p MainPID --value emby-server)/environ | grep -c -E "^(ANTHROPIC_API_KEY|CLAUDE_CODE_OAUTH_TOKEN|DETECTEUR_CLAUDE_DETECTION)="'
   ```

7. **Bouton « ✦ Claude »** (facultatif) : `"assistant": true` dans
   `/opt/detecteur/config.json`, puis `sudo systemctl restart detecteur`.

### Claude sous Windows

Pour l'installation directe, avec un abonnement.

1. **Module de Claude**, sauf si l'installation a été faite avec `-Assistant`.
   Dans PowerShell en administrateur :

   ```powershell
   & "C:\Program Files\Detecteur\.venv\Scripts\python.exe" -m pip install claude-agent-sdk
   ```

2. **Connexion**, avec le compte Windows **qui fait tourner Emby** : c'est Emby
   qui lance la détection. Installez
   [Claude Code](https://code.claude.com/docs/en/setup), puis au choix :
   - **Jeton** (vaut un an) : dans le menu Démarrer, ouvrez « Modifier les
     variables d'environnement pour votre compte » et créez la variable
     `CLAUDE_CODE_OAUTH_TOKEN`, avec votre
     [jeton d'abonnement](#abonnement-ou-clé-api) comme valeur. Quittez ensuite
     Emby et relancez-le, quand rien n'est en lecture ni en enregistrement : il
     ne lit la variable qu'à son démarrage.
   - **`/login`** : lancez `claude`, puis `/login`.

   Avec les deux, le jeton l'emporte.
3. **Essai**, dans une nouvelle fenêtre PowerShell. Réponse attendue : `OK`.

   ```powershell
   claude -p "Réponds seulement OK" --model opus
   ```

4. **Activer** : dans `config.json`, `"claude_detection": true` pour l'aide à la
   détection, `"assistant": true` pour le bouton « ✦ Claude ». Relancez ensuite
   l'outil.

La connexion par `/login` finit par expirer. L'essai de l'étape 3 affiche un
avertissement avec la date quand elle approche : refaites alors `/login`.

### Claude avec Docker

1. Dans `docker/.env`, une seule des deux connexions :

   ```
   ASSISTANT=1
   CLAUDE_DETECTION=oui
   CLAUDE_CODE_OAUTH_TOKEN=votre jeton
   ```

   Avec une clé API, remplacez la dernière ligne par `ANTHROPIC_API_KEY=votre clé`.
   Gardez ce fichier lisible par vous seul (`chmod 600 .env`).

2. Reconstruire l'image (`ASSISTANT=1` y ajoute le module de Claude) et
   redémarrer le conteneur, dans le dossier `docker/` :

   ```sh
   docker compose up -d --build
   ```

### Planches d'exemples

Claude juge mieux quand il voit un épisode déjà validé. Sa planche d'images est
faite à chaque « ✓ Valider », tant que la vidéo existe. Pour les enregistrements
déjà validés dont la vidéo existe encore, sous Ubuntu :

```sh
cd /opt/detecteur && sudo -u emby env HOME=/var/lib/detecteur .venv/bin/python aide_claude.py exemples
```

Sous Windows, dans le dossier du code :

```powershell
.venv\Scripts\python.exe aide_claude.py exemples
```

« rien » à côté d'un enregistrement n'est pas une erreur : sa vidéo n'existe plus,
ou il n'a aucune pause au milieu de l'émission. Cette commande n'interroge pas
Claude.

### Vérifier après un enregistrement

Le journal du jour contient des lignes « Claude », par exemple :

```
Claude : 4 limites douteuses soumises (exemples : Mon émission S01E03)
Claude : fin de pause 0:13:45.49 -> 0:13:48.49 (Bumper terminé, la scène commence)
Claude : 3 limites déplacées en 87 s
```

Si toutes les limites sont sûres, une seule ligne le dit : « aucune limite
douteuse, aucune question posée ».

| Ce que vous voyez | Quoi faire |
|---|---|
| « Not logged in » | aucune connexion trouvée. Ubuntu : la clé ou le jeton est-il sur la même ligne que son nom ? Windows : avec le compte qui fait tourner Emby, vérifier la variable du jeton et relancer Emby, ou refaire `/login` |
| « Invalid API key », « Invalid bearer token » ou « OAuth access token is invalid » | clé ou jeton mal copié, ou révoqué |
| L'essai répond `OK`, mais jamais de ligne « Claude » au journal | Ubuntu : Emby n'a pas reçu le fichier (étapes 4 à 6). Windows : `claude_detection` dans `config.json` |
| `1` au lieu de `2` à l'étape 6 sous Ubuntu | il manque `DETECTEUR_CLAUDE_DETECTION=true`, ou la ligne de la clé ou du jeton |
| « clé API et jeton d'abonnement donnés tous les deux » (Docker) | n'en garder qu'un |

**Sans connexion, sans crédit ou en cas d'erreur**, la détection se termine
normalement, sans Claude.

**Remplacer un jeton ou une clé** : mettez le nouveau, redémarrez, refaites
l'essai, et seulement ensuite révoquez l'ancien. **Ne plus utiliser Claude** :
`DETECTEUR_CLAUDE_DETECTION=false` (Ubuntu), `"claude_detection": false` (Windows)
ou `CLAUDE_DETECTION=non` (Docker), puis redémarrer.

<!-- page: utilisation/premiers-jours | Utilisation / Premiers jours -->

## Premiers jours

1. **Sans apprentissage**, les premières détections sont approximatives : le
   détecteur part de règles générales (logo, noirs, silences).
2. Ouvrir la page, choisir un enregistrement, **corriger les pauses** image par
   image (touches `[` et `]` sur la première et la dernière image d'une pause),
   puis **« ✓ Valider »**. Validez chaque épisode d'une émission **de la même
   façon** : le détecteur apprend de vos validations. À la première validation
   d'une émission régulière, la fenêtre demande où vont ses bumpers (et son
   générique d'ouverture, s'il a été marqué) ; cette règle est ensuite
   rappelée à chaque validation de l'émission.
3. Environ 30 minutes après la dernière validation d'une chaîne (au plus tard à
   17 h), son **profil est recalculé** en arrière-plan ; le haut de la page
   montre l'heure prévue, le bouton « Maintenant », puis le score avant et après.
4. Après **3 à 5 enregistrements validés** par chaîne, les détections
   s'améliorent nettement. Les émissions et films qui reviennent gagnent leur
   propre profil.
5. **Marques** (onglet « 2. Marques ») : un bumper ou un habillage qui revient
   d'une pause à l'autre peut être marqué. Une marque est d'abord un
   *candidat* ; elle devient un repère (limites à l'image près) une fois testée
   et installée : bouton « Tester » de la marque, assistant Claude ([Assistant Claude](#assistant-claude-facultatif)) ou à la main
   ([Exemples pas à pas](#exemples-pas-à-pas)). La plupart
   des bumpers n'en ont pas besoin : les empreintes sonores et les pubs déjà
   entendues s'apprennent toutes seules à partir des validations.

### Voir si le détecteur apprend

Après « ✓ Valider », l'outil indique les corrections que l'enregistrement
demandait, puis celles qu'il aurait demandées **sans vos validations
précédentes**. Une correction est une limite à déplacer, une pause manquée ou
une pause en trop. Rien n'est affiché à la première validation d'une chaîne :
rien n'est encore appris.

« ⚙ Gestion » liste les enregistrements validés de chaque chaîne, **par
émission** (films à la fin), du premier validé au dernier. Lisez une émission
de haut en bas : si le détecteur apprend, les limites exactes montent et le
temps en erreur descend.

- **Détecteur à l'intégration** : limites (débuts et fins de pause) placées
  exactement, sur le nombre de limites comparées.
- **Erreur · temps juste** : pub manquée et émission prise pour de la pub, en
  minutes:secondes, puis part de temps juste en %. Il distingue une erreur de
  3 secondes d'une erreur de 30.

Ces notes datent du jour de la validation. À savoir :

- il faut 3 ou 4 épisodes d'une émission pour voir une tendance, et un recul
  ponctuel est normal ;
- les films sont tous différents : n'y cherchez pas une progression régulière ;
- une seule limite très mal placée peut donner plusieurs minutes d'erreur.

En tête de chaque chaîne, une ligne donne les corrections des 10 derniers
enregistrements, avec et sans vos validations (conclusion à partir de 3).
Pour ceux validés avant cette version, la comparaison est calculée au démarrage
de l'outil, en arrière-plan.

### Analyser les enregistrements déjà sur le disque

Sur une installation neuve, rien n'est encore appris, et il faut attendre les
prochains enregistrements pour avoir de quoi valider. Les enregistrements
qu'Emby a déjà faits peuvent servir tout de suite : à la fin d'une
**installation neuve réussie**, le script d'installation propose de les faire
analyser (seulement si quelqu'un est là pour répondre ; jamais pendant une mise
à jour).

**Ce qui est proposé** : les enregistrements dont Emby donne encore la chaîne
(minuterie terminée, chaîne toujours connue d'Emby). Ce sont le nom et le
numéro qu'Emby passe au post-traitement (`{channelname}`, `{channelnumber}`) :
l'analyse est ainsi rangée sous la même chaîne que les enregistrements
suivants, et sert au même profil. Sans chaîne connue, rien n'est proposé. Au
plus 4 par chaîne, les plus récents, une émission différente d'abord, les
émissions jeunesse en dernier.

**Laissés de côté** : déjà analysés (ou en attente d'analyse), avec un `.VPrj`
(projet VideoReDo ou validation), en cours d'enregistrement, moins de 10 min.
La liste dit combien pour chaque raison.

**Déjà avec un `.edl`** (Comskip ou un autre outil) : proposés à part, avec
« non » par défaut. Si vous acceptez, l'ancien `.edl` est gardé sous
`<nom>.edl.avant-detecteur`, puis remplacé par celui du détecteur ; Emby
utilise le nouveau tout de suite. Pour revenir à l'ancien : renommer
`<nom>.edl.avant-detecteur` en `<nom>.edl`.

Les analyses passent par la file du post-traitement : une à la fois, à
priorité basse, en arrière-plan (fermer la fenêtre ne les arrête pas). Compter
environ 3 à 13 min par heure de vidéo selon le processeur ; un nouvel
enregistrement d'Emby attend son tour. Chaque enregistrement apparaît ensuite
dans l'outil : **le profil de sa chaîne s'apprend quand vous le validez**,
l'analyse seule n'apprend rien.

Pour le faire plus tard (réponse « non » à l'installation, Emby branché après) :

```sh
# Ubuntu
cd /opt/detecteur && sudo -u emby env HOME=/var/lib/detecteur .venv/bin/python analyser_existants.py
# Docker (depuis detecteur/docker)
docker compose exec detecteur python analyser_existants.py
```

```powershell
# Windows
cd "C:\Program Files\Detecteur"; .\.venv\Scripts\python.exe analyser_existants.py
```

`--liste` montre ce qui serait proposé sans rien lancer ; `--par-chaine N`
change le nombre par chaîne. Un enregistrement déjà analysé n'est jamais
proposé de nouveau.

### Sans validation : réglages par défaut

Le détecteur reste utilisable sans jamais valider. Tant qu'une chaîne n'a rien
appris, il applique des règles prudentes, mesurées sur des enregistrements
réels, qui ne touchent que le `.edl` (l'outil montre toujours toutes les
pauses) :

- délai du logo de 4 s (le logo revient quelques secondes après la reprise) ;
- une pause de moins de 120 s au milieu de l'émission n'est pas mise dans le
  `.edl` (marquée « suspecte » dans l'outil) ;
- si le programme semble commencer plus de 2 min avant l'heure prévue par
  Emby, la première pause du `.edl` va jusqu'à l'heure prévue.

Dès qu'une chaîne a assez de validations, ce qu'elle a appris remplace ces
règles. Rien à régler d'habitude. Pour changer une valeur, ajouter seulement la
clé voulue dans `config.json` (ou `reglages-outil.json`) :

| Clé | Défaut | Effet |
|---|---|---|
| `delai_logo_defaut` | `4.0` | délai du logo d'une chaîne sans profil, en secondes (0 : aucun) |
| `pause_min_defaut` | `120.0` | pause intérieure plus courte hors du `.edl`, chaîne sans bornes apprises (0 : règle désactivée) |

N'ajoutez ces clés que pour changer la valeur : absentes, elles suivent les
valeurs par défaut des versions futures.

### Lire la page

- **Liste** : l'état de chaque enregistrement est une icône (survoler pour le
  mot) : ○ à valider, ◐ validé à intégrer, ✎ modifié depuis l'intégration,
  ✓ intégré, ⊘ vidéo absente.
- **En-tête d'un enregistrement**, trois lignes : la fiche (chaîne, cadence,
  durée, profil, logo, émission, état), la confiance des limites du détecteur
  et les pauses suspectes, puis les pubs déjà entendues.
- **Zones grises de la ligne de temps** : les marges d'Emby, avant l'heure
  prévue du début et après celle de la fin (absentes sans minuterie). Le
  programme commence souvent un peu après l'heure prévue.
- **Confiance d'une limite** : ● sûre, ◆ probable, ▲ douteuse (forme et
  couleur), d'après l'exactitude mesurée sur vos validations de la règle qui a
  posé la limite. « À vérifier suiv. » (touche `U`) va à la prochaine limite
  qui n'est pas sûre.
- **Bande d'images** : `▶ début` sur la première image d'une pause, `fin ◀`
  sur la dernière ; la couleur dit qui a posé la limite (légende au-dessus de
  la bande : détecteur, votre version, marque).
- **« ? Guide »** ouvre ce guide, pour la version installée.

### Langue de l'interface

Réglage `langue` (`config.json`, `reglages-outil.json`, ou `DETECTEUR_LANGUE`
dans Docker) :

- `"auto"` (par défaut) : la langue du navigateur pour la page et ce guide ;
  **l'anglais** si cette langue n'a pas de traduction ;
- un code fixe : `"fr"`, `"en"`.

Langues fournies : français, anglais (ce guide aussi : `GUIDE.md`,
`GUIDE.en.md`). Les traductions de la page sont dans le dossier `langues/` du
code (`fr.json`, `en.json`) ; une langue s'ajoute avec un fichier de plus.
Après un changement du réglage, relancer l'outil. Les messages du serveur
affichés par la page suivent la langue de l'outil. Le journal (post-traitement,
détection, copies, recalcul) est écrit dans la langue du réglage ; avec `"auto"`,
dans celle du système, sinon en anglais. Les noms de fichiers, d'émissions, de
chaînes, de repères et de profils y restent tels quels. Restent en français :
les commandes en ligne (`acces.py`…) et leur aide.

<!-- page: utilisation/exemples | Utilisation / Exemples pas à pas -->

## Exemples pas à pas

Ces exemples viennent d'un vrai essai : un documentaire hebdomadaire d'une
heure (720p, 59,94 images/s), 6 pauses, sur une chaîne dont plusieurs
épisodes étaient déjà validés. Les noms sont remplacés par des noms
d'exemple (`WXYZ`, « Mon émission »).

### Valider un enregistrement

Touches de la bande d'images :

| Touche | Effet |
|---|---|
| `N` / `P` | limite suivante / précédente |
| `U` | prochaine limite du détecteur qui n'est pas « sûre » |
| `D` | prochain désaccord entre le détecteur et votre version |
| `←` / `→` | 1 image (`Maj` : 1 s ; `Ctrl` : 3 s ; `Alt` : une bande) |
| `Page préc.` / `Page suiv.` | 10 s |
| `M` | passer à l'onglet « 2. Marques » et revenir |

1. **Ouvrir** : dans la liste, filtre « à valider », puis cliquer sur
   l'enregistrement. L'en-tête dit le profil utilisé, la confiance des limites
   du détecteur et les pauses suspectes ([Lire la page](#lire-la-page)).
2. **Rester sur l'onglet « 1. Pauses »**. Le tableau des pauses donne chaque
   pause du détecteur ; un clic sur un temps s'y rend.
3. **Aller d'une limite à l'autre** (touches ci-dessus) et regarder la bande
   d'images autour.
4. **Corriger une limite** : cliquer sur l'image qui doit être la 1re image de
   la pause, puis `[` (« Début de la pause ») ; sur sa dernière image, `]`
   (« Fin de la pause »). La pause modifiée est celle qui contient l'image,
   sinon la plus proche. `Ctrl+Z` annule.
   - Début de pause : la 1re image de pub, ou le court noir qui la précède.
   - Fin de pause : la dernière image avant le retour de l'émission.
   - Un court noir (2 s au plus) entre la pub et l'émission peut aller d'un
     côté ou de l'autre : les deux comptent comme exacts. Restez constant.
   - Un bumper de l'émission (court habillage qui ouvre ou ferme la pause) :
     décidez une fois s'il fait partie de la pause, puis faites toujours
     pareil. Ce choix compte pour les repères ([Marquer un bumper ou un générique](#marquer-un-bumper-ou-un-générique)).
     Une fois la règle choisie (étape 6), elle est rappelée dans l'en-tête de
     l'enregistrement et sur la ligne des boutons (📏 « Bumpers : dans la
     pause »).
5. **Pause en trop** : « Supprimer la pause ». **Pause manquée** : sur sa
   1re image, « + Nouvelle pause ici », puis `]` sur sa dernière image.
6. **« ✓ Valider »** (`Ctrl+S` enregistre seulement). La fenêtre demande si
   l'émission est **régulière** (même format à chaque épisode) ou **unique** ;
   cochez « spécial » pour un épisode au format inhabituel. Pour une émission
   régulière, elle demande aussi sa **règle de validation** : bumpers « dans
   la pause », « dans l'émission » ou « aucun bumper », et, si un générique a
   été marqué dans un épisode, générique d'ouverture « dans l'émission » ou
   « dans la pause ». Le choix est demandé une fois, puis montré déjà coché ;
   il se change dans « ⚙ Gestion » (émissions de la chaîne). Il ne change pas
   la détection : il sert à valider chaque épisode comme les précédents. Une
   émission unique (film) n'a pas de règle. Le résultat donne
   le score du détecteur sur cette vidéo, par exemple « Détecteur sur cette
   vidéo : 6/10 limites exactes (manquées : 0 · en trop : 0) » : aucune pause
   manquée ni en trop, 6 limites exactes à l'image près, 4 à recaler (jusqu'à
   30 s d'écart).
7. Le profil de la chaîne est recalculé environ 30 minutes plus tard ; le haut
   de la page montre l'heure prévue, puis le score avant et après.

Dans l'essai, la validation a pris une dizaine de minutes, marques comprises :
les 6 pauses étaient toutes trouvées, il a suffi de recaler 4 limites.

### Marquer un bumper ou un générique

Une **marque** est un clip découpé dans l'enregistrement : bumper, générique ou
identifiant de chaîne. C'est d'abord un **candidat**. Il ne sert à la
détection qu'une fois testé et installé comme **repère** ([Tester un candidat](#tester-un-candidat)).
La plupart des bumpers n'en ont pas besoin : l'apprentissage retrouve seul ceux
qui reviennent avec le même son. Marquez surtout ce qui revient à chaque pause
avec la même image mais un son différent.

1. Onglet **« 2. Marques »** (touche `M`).
2. Aller à la 1re image du bumper, cliquer dessus, puis **« Début de
   bumper »**. Aller à sa dernière image, cliquer, puis `]` (ou « Fin du
   bumper »).
3. Le clip est découpé à l'image près, avec le son, et vérifié : « Bumper :
   clip de 180 images (3,0 s, avec le son) ». Il apparaît dans la liste des
   marques ; le × le supprime avec ses fichiers.
4. Même chose pour un générique (« Début de générique ») ou un identifiant de
   chaîne. « Encadrer un logo » : tracer un cadre autour du logo sur l'image
   agrandie. « Note… » : un mot sur une image.

**Quel bumper donne un bon repère ?** Un repère de pause fait commencer la
pause au début du clip, ou la fait finir à la fin du clip : le clip est
toujours compté **dans la pause**. Il convient donc à un bumper que vous
coupez avec la pause. Un bumper que vous gardez dans l'émission ferait couper
quelques secondes d'émission. C'est ce que montre l'essai ci-dessous.

**Quel générique donne un bon repère ?** Un générique d'ouverture qui revient
à l'identique au début de chaque épisode. Il est utile surtout quand le
détecteur place mal le début de l'émission, par exemple quand le logo de la
chaîne est instable pendant l'ouverture. Installé sans rôle et limité à
l'émission, il fait commencer le programme **à la fin du clip** : le générique
reste hors du programme. Choisissez alors la règle de l'émission « Générique
d'ouverture : dans la pause » ([Valider un enregistrement](#valider-un-enregistrement),
étape 6) et validez les prochains épisodes ainsi : vos validations
concorderont avec le repère.

### Tester un candidat

**Sans Claude, bouton « Tester »** : dans la liste des marques (onglet
« 2. Marques »), chaque bumper, générique ou identifiant a un bouton
« Tester ». L'outil fait à la suite, en arrière-plan, ce que fait Claude
ci-dessous (environ 12 minutes ; le haut de la page suit l'étape, fermer la
page ne l'arrête pas) :

1. **règle de l'émission** : un bumper ne devient un repère de pause que si
   ses bumpers sont « dans la pause » ([Valider un enregistrement](#valider-un-enregistrement),
   étape 6) ; « dans l'émission » arrête le test, avec l'explication. Un
   générique ou un identifiant borne le programme ;
2. **recherche** dans vos enregistrements validés de la chaîne, par le son
   puis par l'image ; **réglages choisis** : le son s'il ne se trompe nulle
   part, sinon l'image avec un seuil au-dessus du meilleur faux résultat ;
   limité à l'émission s'il n'est retrouvé que là. Le test s'arrête, en
   disant pourquoi, si le clip n'est retrouvé nulle part ailleurs, si ses
   faux résultats ressemblent trop aux vrais, ou si un repère installé le
   trouve déjà. Un bumper à **image fixe** (un titre sur fond noir, par
   exemple) n'est reconnaissable que par le son. S'il ne l'est pas, le
   test le dit, et indique si le détecteur a déjà appris la durée des
   bumpers de l'émission : dans ce cas, il n'y a rien à faire ;
3. **validation croisée**, avec et sans le repère ; pour un générique,
   écart du début du programme dans chaque épisode où il revient ;
4. **résultat** sous la liste des marques : réglages, où le clip revient,
   tableau avant → après du profil en service de chaque chaîne, verdict.
   **« Installer »** seulement si aucune chaîne ne recule ; **« Écarter »**
   le note comme écarté. Quand le test s'arrête, « Tester avec Claude »
   reste possible.

Avec l'assistant Claude ([Assistant Claude](#assistant-claude-facultatif)) :
bouton « ✦ Claude », puis **« Tester les candidats »** (le bouton, plutôt
qu'une question : il donne à Claude la marche à suivre). Une précision peut
être ajoutée dans le champ, par exemple « seulement les marques de Mon
émission ». Comptez 10 à 20 minutes, surtout pour la validation croisée.

Ce que fait Claude, visible dans le fil :

1. il mesure chaque candidat et le cherche dans vos enregistrements validés,
   par le son et par l'image ;
2. il écarte un candidat retrouvé nulle part ailleurs, ou qui double un
   repère existant ;
3. il choisit les réglages du repère (son ou image, seuil, rôle, émission) ;
4. il refait la **validation croisée** de toutes les chaînes, avec et sans
   les nouveaux repères, et montre le tableau avant → après ;
5. si aucune chaîne ne recule, il demande « Installer ces repères ? » ; rien
   n'est installé avant votre oui.

**Résultat de l'essai** (un générique et un bumper marqués dans le même
épisode) :

- **Générique de 1,7 s : écarté.** Il n'était que dans cet épisode, et son
  image ressemblait à trop d'autres passages.
- **Bumper de 3,0 s : réglé**, puis jugé. Il revenait dans les 3 épisodes
  validés de l'émission, par l'image seulement (le son change), toujours au
  retour de la 4e pause. Réglages : mode image, seuil 0,999, rôle « pauses »,
  émission « Mon émission ». Validation croisée :

```
WXYZ délai+modèles    198/266 -> 196/266  RECUL
Mon émission S01E10   5/10 -> 4/10
Mon émission S01E11   2/10 -> 1/10
autres chaînes        inchangées
VERDICT : RECUL — ne pas installer
```

**Pourquoi** : ce bumper était gardé dans l'émission à la validation. Comme
repère de pause, il faisait finir la pause à la fin du clip, 3 s trop tard.
Pas installé : la marque reste un candidat, sans effet.

**Deuxième essai, un générique d'ouverture** (4 s, marqué dans un épisode de
« Mon autre émission » ; les épisodes déjà validés gardaient le générique dans
l'émission). Le détecteur plaçait le début du programme 80 à 100 s trop tard
dans les 4 épisodes validés. Claude l'a retrouvé par le son au début de ces
4 épisodes seulement, puis l'a réglé en mode son, sans rôle, limité à
l'émission. Verdict : **aucun recul**, mais aucune limite exacte de plus. Ce
n'est pas un échec : avec le repère, le début tombe à la fin du générique,
soit 4 s après le début validé (le générique y était compté dans l'émission),
au lieu de 80 à 100 s. Une limite à 4 s n'est pas « exacte » : il faut alors
regarder l'écart du début du programme, épisode par épisode. Installé, avec
la règle « générique dans la pause » pour les épisodes suivants.

Les autres verdicts : « aucun recul » avec un gain (on installe, puis les
profils sont recalculés) ; « IMPOSSIBLE » quand la validation croisée n'a
rien pu juger, par exemple sans aucun enregistrement validé de la chaîne
(rien n'est proposé).

**Repères qui ne servent plus** (série terminée, habillage des Fêtes) :
« ⚙ Gestion », repères de la chaîne. Chaque repère affiche sa dernière
utilisation par la détection (« utilisé le … ») ; après 60 jours sans servir,
la ligne le signale (« à désactiver ? »). Rien n'est fait d'office : à vous
de décider. « Désactiver » le range sans l'effacer ; un repère saisonnier se
réactive l'année suivante. La date est notée depuis cette version : un repère
plus ancien affiche « pas encore utilisé » jusqu'à son prochain passage.

**Un repère ne sert qu'aux vidéos de sa cadence.** « ⚙ Gestion » affiche la
cadence de chaque repère (23,98, 25, 29,97, 50 ou 59,94 images/s). Si une chaîne
change de cadence, par exemple en passant du profil « mobile » au profil
« heavy » d'un HDHomeRun Extend, ses anciens repères sont laissés de côté : vos
validations refont les automatiques, les autres sont à marquer de nouveau. Un
gabarit de logo sert à toutes les cadences.

**Sans Claude**, les mêmes étapes se font à la main, dans le dossier du code,
avec le Python de l'installation (le clip se désigne comme le liste
`candidats`) :

```
python outil/assistant_outils.py candidats
python outil/assistant_outils.py preparer
python outil/assistant_outils.py mesurer "<dossier>/bumper_0201638-0201817.mp4" WXYZ-bumper-monemission
python outil/assistant_outils.py chercher WXYZ-bumper-monemission
python outil/assistant_outils.py regler WXYZ-bumper-monemission mode=image seuil_image=0.999 role=pauses "serie=Mon émission"
python outil/assistant_outils.py cv
python outil/assistant_outils.py installer WXYZ-bumper-monemission "<dossier>/bumper_0201638-0201817.mp4"
python matin.py --recalibrer-tout
```

N'installez que si le verdict de `cv` est « aucun recul ».

<!-- page: utilisation/export | Utilisation / Export sans pubs -->

## Export sans pubs

Bouton « ⇩ Exporter » : conversion en H.264 (MP4 ou MKV), coupes **exactes à
l'image près**, toutes les pistes audio avec leur langue, sous-titres codés
conservés. Le fichier est ensuite **comparé image par image** à l'original : s'il
diffère, ou si la vérification elle-même échoue, il est mis de côté « à
vérifier » (bouton « 👁 Regarder », puis « 📂 Déplacer vers la bibliothèque »
s'il est bon) ; il n'est jamais effacé. Compter quelques minutes pour
30 minutes de vidéo.

**L'original, après un export vérifié** (bouton « 🗑 ») : sous Windows, il va
dans la corbeille de Windows (réglage `corbeille` vide) ; ailleurs, ou avec
`corbeille` réglé, dans un dossier « à effacer »
(`<ENREGISTREMENTS>/_a_effacer`), vidé après `corbeille_jours` jours (7 ; 0 :
jamais). Pour un film, tout son dossier part (affiche comprise) ; pour une
série, au choix « cet épisode » (dossiers de saison et de série vidés compris)
ou « toute la série ». La copie sans pub faite par la coupure automatique
part avec l'original ; une autre vidéo du dossier n'est jamais emportée, ni
l'export.

**Destination.** Le panneau propose les **bibliothèques d'Emby** (lues dans sa
configuration : nom, type, dossiers), puis le chemin qu'Emby a donné à
l'enregistrement : `<Série (année)>/Season N/<épisode>.mp4` ou
`<Film (année)>/<film>.mp4`. Par défaut : une bibliothèque du bon type (séries
ou films) qui a déjà le dossier de l'émission. Sans accès à la configuration
d'Emby (conteneur sans le volume `/emby`), la clé `bibliotheques` de
`config.json` (`[{"nom": "Séries", "type": "series", "dossiers": ["/media/series"]}]`)
ou, à défaut, `bibliotheque` seule. Les dossiers d'enregistrement ne sont
jamais proposés. Avant le départ, l'outil vérifie le disque, le droit
d'écrire et l'espace libre ; un dossier qui manque est créé s'il suit le
chemin d'Emby (nouvelle série, nouvelle saison, nouveau film), sinon
seulement après confirmation (faute de frappe ?). Après un export vérifié, les
fichiers qui accompagnent la vidéo sont **copiés**, sans jamais écraser ceux
déjà dans la bibliothèque : `.nfo` et vignette de l'épisode, `tvshow.nfo` et
affiches de la série et de la saison, affiches du film. Jamais : `.edl` et
`.srt` (leurs temps ne valent plus une fois les pubs retirées).

**Profils d'encodage** (bouton « ⚙ Profils ffmpeg » du panneau d'export) :
`x264` (processeur, partout), `nvenc` (carte NVIDIA), `qsv` (Intel Quick
Sync) et `vaapi` (Linux, carte AMD ou Intel ; essayé hors conteneur). Par défaut, « auto » prend NVENC s'il démarre, sinon x264. Un profil ne
règle que l'encodeur vidéo et ses options ; la découpe, le désentrelacement et
le son restent fixés (un filtre comme `-vf fps=…` est refusé, il retirerait des
images). On peut modifier un profil ou en créer un : il n'est enregistré dans
`config.json` qu'après un **essai réussi** (30 s exportées puis vérifiées image
par image, pistes audio et sous-titres compris). Si l'encodeur d'un profil ne
démarre plus (pilote, conteneur sans carte), ou si la conversion ne produit
plus aucune image pendant 10 minutes (encodeur figé), l'export reprend une
fois en x264 et le dit.

### Utiliser la carte graphique (facultatif)

La carte graphique ne sert qu'à **l'export et à la coupure automatique** : elle
rend la conversion plus rapide et soulage le processeur. L'analyse des
enregistrements n'en a pas besoin. Sans carte, tout fonctionne en x264.

Le détecteur ne configure rien lui-même : dans un conteneur (Docker, LXC/LXD),
**c'est à vous de donner la carte au conteneur**. Le détecteur s'en sert ensuite
si l'encodeur démarre.

Ce qu'il faut, selon la carte (à adapter à votre système, voir la documentation
de Docker, de LXD ou de votre carte) :
- **NVIDIA** : le pilote NVIDIA et le *NVIDIA Container Toolkit* sur l'hôte,
  puis la carte réservée au conteneur (exemple en commentaire dans
  `docker-compose.yml`). Profil `nvenc`.
- **AMD ou Intel, sous Linux** : le périphérique `/dev/dri` donné au conteneur,
  avec le droit d'y accéder (groupe `render` ou `video`) ; avec Docker, l'image
  construite avec `VAAPI=1` dans `.env` (pilotes VA-API). Profil `vaapi`.
- **Docker sur Windows (WSL2)** : une carte NVIDIA peut en principe être
  utilisée ; une carte Intel ou AMD, en pratique non (WSL2 ne donne pas
  `/dev/dri`).

**Ce qui a été essayé** : NVENC et QSV hors conteneur (Windows), VA-API dans un
conteneur LXD (Linux, carte AMD intégrée). **Pas essayé** : la carte dans un
conteneur Docker, NVIDIA dans un conteneur, Intel dans un conteneur.

**Vérifier que ça marche** (dans tous les cas) : panneau d'export, « ⚙ Profils
ffmpeg », choisir le profil de votre carte, « Tester (30 s) ». Si l'encodeur
« ne démarre pas », le conteneur ne voit pas la carte ou il manque un pilote.
Si l'essai réussit, enregistrez ce profil comme profil par défaut (et dans
`coupe_profil` pour la coupure automatique). « auto » ne prend que NVENC de
lui-même ; pour VA-API ou QSV, il faut choisir le profil.

## Coupure automatique

Facultative, réglage `coupe_auto` de `config.json` : après l'analyse d'un enregistrement, une nouvelle vidéo est faite tout de
suite, sans attendre la validation : une copie sans pubs, ou une copie à
chapitres. Un seul choix à la fois.
- `"non"` (par défaut) : rien.
- `"a_cote"` : `<nom> - sans pub.mp4` à côté de l'original (suffixe :
  `coupe_suffixe`). L'original, son `.edl` et la validation restent utilisables.
- `"remplacer"` : la copie prend la place de l'original (`<nom>.mp4`) ;
  l'original, son `.edl` et son `.VPrj` partent à la corbeille (ou dans le
  dossier « à effacer »). L'enregistrement ne peut alors plus être validé dans
  l'outil, sauf à récupérer l'original.
- `"chapitre"` : rien n'est coupé. `<nom> - chapitres.mkv` à côté de l'original
  (suffixe : `chapitre_suffixe`) : la même
  vidéo, copiée sans réencodage (quelques minutes pour une heure, surtout pour
  lire le temps de chaque image), avec un chapitre au début de chaque segment
  de l'émission (voir plus bas).

Seules les pauses du `.edl` sont coupées : les pauses sûres, rognées de
quelques secondes vers l'intérieur quand une limite est douteuse (on garde un
peu de pub plutôt que de couper l'émission). Une limite sûre ou probable est
écrite telle quelle. De même, une pause finale qui commence avant l'heure de fin
prévue n'est coupée qu'à partir de cette heure, sauf si son début est sûr,
probable ou confirmé par Claude. Si l'enregistrement a déjà été
validé, ses coupures validées servent. La copie est vérifiée image par image ;
si elle ne passe pas, elle est laissée « à vérifier » et l'original n'est pas
touché. Profil d'encodage : `coupe_profil`, sinon celui de l'export.

### Copie sans pub et validation

Avec `"a_cote"`, la copie suit le `.edl` du
moment, prudent. Quand vous validez ensuite des coupures différentes, « ✓
Valider » demande quoi faire de la copie : **Refaire** (nouvelle copie avec les
pauses validées, vérifiée, puis l'ancienne part à la corbeille), **Effacer** (le
`.edl` validé suffit pour passer la pub dans Emby) ou **Garder**. Le dernier
choix est retenu. Si l'ancienne copie est ouverte (lecture dans Emby), la
nouvelle attend jusqu'à 30 minutes, puis reste à côté, nommée
`.a-remplacer.mp4`, dans `_export_outil`.

### Copie à chapitres

Avec `"chapitre"` : pour regarder l'enregistrement dans Emby
en sautant les pubs vous-même. Les chapitres s'appellent « Marge » (avant
l'émission), puis « Segment 1 », « Segment 2 »… Chacun commence à la fin d'une
pause, à l'image près ; la pub est à la fin du chapitre qui la précède. Quand
une pub commence, « chapitre suivant » vous amène au début du segment suivant,
jamais dans une pub : un seul appui suffit. Attention : pendant l'émission, le
même bouton saute le reste du segment en cours.
- La copie a son propre `.edl`, tenu à jour avec celui de l'original (aussi
  quand vous validez). Avec ComSkipper (ou Emby 4.11), la pub est donc aussi
  sautée toute seule ; si le saut tarde, le chapitre suivant le rattrape.
- La copie suit le `.edl` du moment. À la validation, si les pauses validées
  diffèrent, « ✓ Valider » demande quoi en faire : **Refaire** (en
  arrière-plan, quelques minutes ; elle remplace l'ancienne d'un coup),
  **Effacer** (corbeille ; le `.edl` validé suffit pour passer la pub dans
  Emby) ou **Garder** (ses chapitres restent ceux d'avant la validation). Le
  dernier choix est retenu, à part de celui de la copie sans pub. Si l'ancienne
  copie est ouverte (lecture dans Emby), la nouvelle attend jusqu'à 30
  minutes ; sinon l'ancienne est gardée, et il suffit de revalider plus tard.
  Si vous comptez exporter puis effacer l'original, **Effacer** (ou
  **Garder**) évite de refaire une copie pour rien.
- Chaque chapitre est vérifié dans la copie, image par image ; une copie mal
  placée n'est pas gardée.
- Elle prend autant de place que l'original. Elle part avec l'original quand
  vous l'envoyez à la corbeille après l'export ; elle n'est jamais copiée dans
  la bibliothèque.

<!-- page: utilisation/assistant | Utilisation / Assistant Claude -->

## Assistant Claude (facultatif)

**L'outil fonctionne entièrement sans lui.** Détection, validation,
apprentissage (profils, gabarits des émissions, bumpers de durée fixe,
empreintes sonores des bumpers, pubs déjà entendues), export et coupure
automatique ne l'utilisent pas. Une option à part, désactivée par défaut, fait
relire les limites incertaines par Claude :
[aide de Claude à la détection](#aide-de-claude-à-la-détection-facultative).

Il peut être utile dans quelques cas, depuis le bouton « ✦ Claude ». Il répond
dans la [langue de l'interface](#langue-de-linterface).

| Tâche | Quand s'en servir | Sans lui |
|---|---|---|
| **Tester les candidats** | Vous avez marqué un bumper ou un habillage que l'apprentissage ne trouve pas seul (surtout ceux qui changent de son, reconnaissables seulement par l'image). Il le transforme en repère, vérifie qu'aucune chaîne ne recule, puis demande votre accord avant de l'installer. | Le bouton « Tester » de la marque fait le même essai, sans Claude ([Tester un candidat](#tester-un-candidat)) ; ou bien, à la main : `measure.py` sur le clip, `outils/repere.py`, `outils/cv.py`, copie dans `reperes/`. |
| Expliquer la validation | Comprendre pourquoi le détecteur s'est trompé sur un enregistrement. | Le tableau des pauses montre déjà les écarts. |
| Examiner un export « à vérifier » | Savoir si c'est une fausse alerte. | « 👁 Regarder » montre les jonctions. |
| Questions libres | Sur les scores, règles, repères du projet. | — |

**Pour l'activer** : [Connecter Claude](#connecter-claude-facultatif), par un
abonnement ou une clé API.

**Coût et sécurité** : chaque tâche compte dans l'abonnement, ou est facturée
sur la clé (ordre de grandeur : quelques dizaines de cents pour une question,
plus pour « Tester les candidats »). Fixez un plafond de dépenses dans la
console d'Anthropic. L'assistant lit les fichiers du détecteur, ne touche
jamais aux vidéos, et demande votre accord avant toute modification ; mais
quiconque se connecte à l'outil peut le lancer.

## Aide de Claude à la détection (facultative)

**Désactivée par défaut.** Une fois activée, elle relit les limites dont le
détecteur n'est pas sûr, juste après chaque détection, avant l'écriture du
`.edl` et du `.VPrj`. Elle ne dépend pas du bouton « ✦ Claude ».

**Ce qu'elle fait**
- Au plus **8 limites par heure de vidéo** (8 au moins, 16 pour un film de 2 heures),
  douteuses ou probables, jamais les sûres. Pour chacune, Claude (modèle Opus) reçoit des images prises autour de
  la limite, à plusieurs positions possibles.
- Si aucune de ces positions ne convient, il cherche **plus loin** : 48 images
  réparties sur plusieurs minutes, puis des positions précises à l'endroit trouvé.
- **Début du programme** : si le détecteur n'en trouve pas, ou le place loin de
  l'heure prévue, Claude le cherche autour de cette heure, d'après la marge de
  la minuterie d'Emby (3 minutes, 0…), puis un peu plus loin si le
  programme est reporté. S'il est déjà en cours au début du fichier, rien ne change.
- Il reçoit aussi une **planche d'exemples** : des images d'un autre
  enregistrement que vous avez validé, de la même émission si possible, sinon
  de la même chaîne ; et la règle de validation de l'émission (bumpers,
  générique), si vous l'avez choisie.
- **Premier enregistrement d'une chaîne** : il n'y a pas encore d'exemple, et
  Claude juge sans lui. Essai sur 11 enregistrements de 7 chaînes, traités comme si
  rien n'avait jamais été validé : 103 limites exactes sur 131, au lieu de 74, et
  aucune bonne limite déplacée. Votre première validation lui donne ensuite son exemple.
- Une limite n'est déplacée que si Claude se dit **sûr** et que la pause reste
  cohérente. Il n'ajoute aucune pause, sauf celle d'avant le programme.
- Si la limite qu'il trouve touche une pause voisine, les pauses sont **réunies ou
  corrigées** : le détecteur coupe parfois une seule pause en deux.
- S'il ne voit aucune vraie limite **aux deux bouts** d'une même pause, elle
  est marquée « suspecte » : absente du `.edl`, donc jamais sautée dans Emby, mais
  gardée dans l'outil pour votre validation. Sur 257 pauses vérifiées, 2 dans ce
  cas, toutes deux fausses.
- Une pause **plus courte que d'habitude** est normalement laissée hors du `.edl`.
  Elle y est quand même écrite si Claude est sûr de ses deux bouts, et si elle dure au moins 2 minutes et
  au moins la moitié de la plus courte pause validée de la chaîne. Utile surtout quand
  la chaîne n'a encore qu'un ou deux enregistrements validés.
- Dans l'outil, une limite déplacée est ◆ probable, avec l'origine « Claude »
  au survol. Vous validez comme d'habitude.

**Ce qu'elle rapporte, ce qu'elle coûte**

| | Sans Claude | Avec Claude |
|---|---|---|
| Limites exactes (45 enregistrements validés, 408 limites) | 333 (82 %) | 362 (89 %) |
| Limites à corriger à la validation | 75 | 46 |
| Temps en plus, ordinateur de bureau récent (12 cœurs) | — | de 30 secondes à 6 minutes, selon le nombre de limites douteuses |
| Temps en plus, petit processeur (4 cœurs, 8 fils) | — | environ 5 minutes pour 7 limites, plus que la mesure de la vidéo (3 min 20 s pour 30 minutes d'émission) |
| Abonnement Claude (mesuré avec Pro) | — | de 0,04 à 0,085 % de la fenêtre de 5 heures par question |
| Clé API (mesuré en décembre 2026) | — | environ 0,024 $ US par question, 0,13 $ US par enregistrement |

- **Bénéfice** : 19 enregistrements meilleurs, 1 moins bon, 25 pareils. Moins de
  corrections à la validation, et un `.edl` plus juste si vous regardez avant de valider.
- **D'où vient le coût** : Claude réfléchit chez Anthropic, mais c'est votre
  machine qui prépare ses planches. Il faut décoder la vidéo autour de chaque
  limite : le processeur est très occupé pendant cette étape. Elle tourne en
  priorité basse (Emby passe avant) et s'arrête après 10 minutes ; les limites
  pas encore vues restent alors celles du détecteur.
- **L'abonnement Pro suffit.** Un enregistrement demande en moyenne 4 questions,
  soit 0,2 à 0,3 % de la fenêtre de 5 heures : peu pour un usage familial d'Emby.
  Un long film sur une chaîne encore peu connue en demande plus (jusqu'à 24 limites
  pour 3 heures, et des recherches plus larges). Cet usage s'ajoute à tout ce que vous faites avec Claude.
- **Avec une clé API**, chaque question est facturée : 0,91 $ US pour
  7 enregistrements et environ 38 questions, soit 4 $ US par mois pour un
  enregistrement par jour, 12 $ US pour trois. C'est une estimation : le montant
  dépend du nombre de limites douteuses et des tarifs d'Anthropic. Si vous avez
  déjà un abonnement, il évite cette facture.
- **Rien à juger, rien à payer** : sans limite douteuse et avec un début de
  programme proche de l'heure prévue, aucune question n'est posée.

**Elle vaut la peine** si vous regardez souvent avant de valider, ou si le
détecteur hésite encore sur vos chaînes. **Elle apporte peu** si vos limites sont
déjà presque toutes sûres, ou si la machine est petite et sert en même temps à
convertir des vidéos pour la lecture.

**Pour l'activer** : [Connecter Claude](#connecter-claude-facultatif), sous Ubuntu,
sous Windows ou avec Docker.

**Sans crédit, sans réponse après 2 minutes ou en cas d'erreur** : la détection
se termine sans Claude, avec un message au journal ; elle lui redemandera au
prochain enregistrement.

**Ce qui est envoyé à Anthropic** : des images de l'enregistrement et de la
planche d'exemples, et la règle de l'émission ; jamais la vidéo ni le son.

<!-- page: utilisation/scripts | Utilisation / Scripts personnels -->

## Scripts personnels (facultatif)

Le détecteur peut lancer **votre propre script Python** à la fin d'une étape,
comme le post-traitement d'Emby. Par exemple : copier un fichier ailleurs,
garder une liste, ou appeler votre propre programme.

**Un script présent dans le dossier `scripts`, avec le bon nom, est exécuté.
Sinon, rien ne se passe.** Il n'y a aucun réglage à activer.

| Script | Quand il est lancé |
|---|---|
| `apres_analyse.py` | à la fin de l'analyse d'un enregistrement, réussie ou non, une fois la copie automatique finie |
| `apres_validation.py` | après « ✓ Valider » ; si vous avez choisi de refaire la copie, une fois qu'elle est finie |
| `apres_export.py` | après un export vérifié et rangé à sa destination, ou un export « à vérifier » que vous avez accepté |

**Attention** : un script a les mêmes droits que le détecteur, y compris celui
d'effacer des vidéos. N'y mettez que du code que vous comprenez, et essayez-le
d'abord sur des copies.

### Activer un script

Le dossier `exemples_scripts` contient un modèle pour chaque étape. Le détecteur
n'exécute jamais ce dossier : il faut copier le modèle dans `scripts`. Exemple
avec `apres_export.py` :

1. **Copiez le modèle.**

   Ubuntu :

   ```sh
   cd /opt/detecteur
   sudo mkdir -p scripts
   sudo cp exemples_scripts/apres_export.py scripts/
   ```

   Windows, dans PowerShell en administrateur :

   ```powershell
   cd "C:\Program Files\Detecteur"
   mkdir scripts -Force
   copy exemples_scripts\apres_export.py scripts
   ```

   Docker, depuis `detecteur/docker` (le dossier `scripts` est alors dans vos
   données) :

   ```sh
   docker compose exec detecteur mkdir -p /donnees/scripts
   docker compose exec detecteur cp exemples_scripts/apres_export.py /donnees/scripts/
   ```

2. **Essayez-le** sur un enregistrement. Le script est lancé pour vrai, tout de
   suite, et ce qu'il affiche apparaît à l'écran.

   Ubuntu :

   ```sh
   cd /opt/detecteur && sudo -u emby env HOME=/var/lib/detecteur .venv/bin/python scripts_usager.py essayer export "<vidéo>"
   ```

   Windows, dans la même fenêtre :

   ```powershell
   .venv\Scripts\python.exe scripts_usager.py essayer export "<vidéo>"
   ```

   Docker (chemin de la vidéo vu du conteneur, `/enregistrements/…`) :

   ```sh
   docker compose exec detecteur python scripts_usager.py essayer export "<vidéo>"
   ```

   Pour les autres scripts, remplacez `export` par `analyse` ou `validation`.
3. **Vérifiez** : « ⚙ Gestion » montre la liste des scripts actifs.

Pour arrêter un script, renommez-le ou retirez-le du dossier `scripts`.

### Modifier un script

Tel quel, un modèle n'écrit qu'une ligne au journal. **Modifiez votre copie dans
`scripts`**, jamais le modèle : une mise à jour remplace `exemples_scripts`, mais
ne touche pas à `scripts`.

Chaque modèle est son propre mode d'emploi : il donne tous les paramètres reçus
(vidéo, chaîne, émission, pauses, copie, fichier exporté…), avec un exemple pour
chacun, puis quelques idées en commentaire. Pour activer une idée, retirez le
`#` au début de ses lignes de code et mettez vos propres dossiers.

Si vous préférez un `.bat`, PowerShell ou bash, le script Python peut
simplement l'appeler :

```python
import subprocess
subprocess.run([r"C:\Mes scripts\mon_script.bat", infos["video"]], check=True)
```

Votre `.bat` reçoit alors le chemin de la vidéo dans `%1`. Les modèles montrent
aussi la ligne pour PowerShell et pour bash.

### À savoir

- **Journal** : ce que le script affiche, et ses erreurs, vont au
  [journal du jour](#dépannage), `AAAA-MM-JJ_detecteur.txt`.
- **Aucun effet sur le détecteur** : un script lent ou en erreur ne change ni les
  pauses, ni les fichiers du détecteur, sauf si votre script les modifie lui-même.
- **Durée** : il est arrêté après 30 minutes.
- **Il peut être lancé plus d'une fois** pour le même enregistrement, par exemple
  si vous le validez de nouveau.
- **Désinstallation** : sous Ubuntu et Windows, vos scripts sont copiés dans les
  données avant le retrait du code.

<!-- page: reference/depannage | Référence / Dépannage -->

## Dépannage

| Symptôme | Où regarder |
|---|---|
| La page ne répond pas | `docker ps`, `docker logs detecteur` ; sous WSL, Debian est-elle allumée (`wsl -l -v`) ? |
| « Aucun mot de passe défini » | `MOT_DE_PASSE_FICHIER` au premier démarrage, ou `outil/acces.py definir` |
| Aucune analyse après un enregistrement | `<DONNEES>/demandes/` (demande en attente ? dans `echecs/` ?), journal du jour. Une analyse interrompue (Emby qui redémarre pendant son post-traitement, machine éteinte) reste dans `en_cours/` : l'outil la reprend de lui-même dans les 2 minutes ; après 2 interruptions, elle part dans `echecs/` |
| « Fichier vidéo introuvable » | `CHEMINS` ([Chemins](#chemins)) |
| Images indisponibles dans la page | enregistrement abîmé ou déplacé ; le journal donne la cause |
| Export « à vérifier » | « 👁 Regarder » : les jonctions en rouge montrent où |
| La page montre des noms comme `liste.compte` au lieu des textes | l'outil n'a pas été relancé après une mise à jour : le relancer (service, tâche planifiée ou conteneur) |
| La page n'est pas dans la bonne langue | réglage `langue` ([Langue de l'interface](#langue-de-linterface)), puis relancer l'outil |
| Journal : « Modèles de transition appris à une autre cadence… : ignorés » ou « Repères d'une autre cadence… non utilisés » | une même chaîne arrive à deux cadences (29,97 et 59,94 images/s) : tuner qui réencode (profil « mobile » d'un HDHomeRun Extend), deux sources pour la chaîne, vidéos copiées d'une autre installation. La détection continue, un peu moins précise aux limites. Garder un seul format par chaîne |

Journal du jour, `AAAA-MM-JJ_detecteur.txt` : dans le dossier des journaux
d'Emby (installation directe ; sous Ubuntu `/var/lib/emby/logs`), sinon dans
`<DONNEES>/journaux`. Versions au démarrage (Docker) : la première ligne de
`docker logs detecteur`.

<!-- page: reference/securite | Référence / Sécurité -->

## Sécurité

- La page exige un mot de passe dès qu'elle est ouverte au réseau ; elle
  **refuse de démarrer** sans mot de passe défini.
- Elle ne fait **pas de HTTPS** d'elle-même : avant d'ouvrir le port au réseau
  (`PUBLIER=0.0.0.0`), placer un relais HTTPS devant (Caddy, nginx, Traefik), ou
  donner un certificat (`DETECTEUR_TLS_CERTIFICAT`, `DETECTEUR_TLS_CLE`).
  **Ne jamais l'exposer à Internet sans relais HTTPS.**
- Un seul compte, sans niveaux d'accès : qui se connecte peut tout faire, y
  compris mettre des originaux « à effacer ».

<!-- page: reference/entretien | Référence / Sauvegarde et mise à jour -->

## Sauvegarde, mise à jour, désinstallation

Installation sans Docker ([Ubuntu](#ubuntu-sans-docker), [Windows](#windows-sans-docker)) : mise à jour et désinstallation par le
script, voir ces pages. Ce qui suit vaut pour Docker.

- **Sauvegarde** : le dossier `DONNEES` contient tout ce qui a été appris
  (validations, profils, repères, mot de passe). Le copier conteneur arrêté
  (`docker compose stop`).
- **Mise à jour** : `sh installation/docker.sh --mettre-a-jour` (voir
  [Docker : avec le script](#docker-avec-le-script)), ou remplacer le code par la
  nouvelle archive (garder `.env` et `DONNEES`), puis `docker compose up -d --build`. La construction refuse une
  version de FFmpeg d'une autre série que celle qui a été vérifiée ; voir
  `outils/comparer_mesures.py` pour comparer les mesures avant de forcer.
- **Désinstallation** : `docker compose down`, puis supprimer l'image
  (`docker rmi detecteur:local`) et, si voulu, `DONNEES`. Retirer le programme
  de post-traitement dans Emby. Les `.edl` à côté des vidéos restent.

<!-- page: reference/licences | Référence / Licences -->

## Licences

Le détecteur est dans le **domaine public** (licence *Unlicense*, fichier
`LICENSE`) : chacun peut l'utiliser, le copier, le modifier et le redistribuer,
sans condition et sans garantie. Les logiciels de l'image Docker gardent leur
propre licence : voir `LICENCES-TIERS.md`. **Ne jamais partager** les dossiers `reperes`,
`mesures`, `verites` ou `pubs` : ils contiennent des extraits et des mesures
d'émissions des diffuseurs.

Ce projet est indépendant : il n'est ni affilié à Emby LLC, ni commandité ou
approuvé par elle. Emby est une marque de son propriétaire ; le nom ne sert
qu'à indiquer avec quel serveur multimédia le détecteur fonctionne.
