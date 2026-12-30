#!/bin/sh
# Installation du détecteur de publicités dans Docker (Linux, ou WSL sous Windows),
# pour un Emby installé hors de Docker (sur Linux, ou sous Windows avec WSL).
# Emby aussi dans Docker : voir docker/docker-compose.emby.yml (GUIDE.md, 4.4).
#
# À lancer depuis le dossier du code décompressé :
#     sh installation/docker.sh [options]
# Les réglages manquants sont demandés. Relancer le script reconstruit l'image et
# redémarre le conteneur (mise à jour) : docker/.env et les données sont gardés.
#
# Options :
#   --enregistrements D  dossier où Emby enregistre (vu d'ici ; WSL : /mnt/e…)
#   --bibliotheque D     dossier des exports sans pubs
#   --donnees D          données du détecteur, hors du dossier du code pour les mises à jour
#                        (défaut : ~/detecteur-donnees, aussi sous sudo ; WSL : /mnt/c/detecteur-donnees)
#   --emby D             données d'Emby, lues seulement (défaut : /var/lib/emby
#                        s'il existe ; WSL : le dossier Emby-Server de Windows)
#   --reseau             outil ouvert au réseau local (sinon cette machine seulement)
#   --port N             port de l'outil (défaut : 8765)
#   --vaapi              export par une carte AMD ou Intel (/dev/dri)
#   --sans-bibliotheques ne pas monter les bibliothèques d'Emby (exports vers --bibliotheque seulement)
#   --essai              affiche ce qui serait fait, sans rien changer
#   --verifier           ne fait que le bilan de l'installation en place (rien n'est changé)
#   --mettre-a-jour, --update  met à jour depuis GitHub (installation/mettre-a-jour.sh),
#                        avec le compte qui a installé : sh installation/docker.sh --mettre-a-jour
#                        avec --check (vérifier seulement), --force, --version <étiquette>
#
# Code de sortie : 0 si le bilan final est bon, 1 sinon.
set -eu

ENREG=; BIBLIO=; DONNEES=; EMBY=; PUBLIER=127.0.0.1; PORT=8765; VAAPI=0; ESSAI=0; VERIFIER=0; SANS_BIB=0
MAJ=0; MAJ_ARGS=
NEUF=0     # installation neuve (pas de docker/.env) : analyse des enregistrements proposée à la fin
while [ $# -gt 0 ]; do
  case "$1" in
    --enregistrements) ENREG=$2; shift ;;
    --bibliotheque) BIBLIO=$2; shift ;;
    --donnees) DONNEES=$2; shift ;;
    --emby) EMBY=$2; shift ;;
    --reseau) PUBLIER=0.0.0.0 ;;
    --port) PORT=$2; shift ;;
    --vaapi) VAAPI=1 ;;
    --sans-bibliotheques) SANS_BIB=1 ;;
    --essai) ESSAI=1 ;;
    --verifier) VERIFIER=1 ;;
    --mettre-a-jour|--update) MAJ=1 ;;
    -c|--check) MAJ_ARGS="$MAJ_ARGS --check" ;;
    -f|--force) MAJ_ARGS="$MAJ_ARGS --force" ;;
    --version) MAJ_ARGS="$MAJ_ARGS --version $2"; shift ;;
    -h|--help) sed -n '2,/^set /p' "$0" | sed '$d'; exit 0 ;;
    *) printf '%s\n' "Option inconnue : $1 (--help)"; exit 2 ;;
  esac
  shift
done
# Mise à jour : confiée à mettre-a-jour.sh (il relance ensuite ce script).
if [ "$MAJ" = 1 ]; then
  # shellcheck disable=SC2086 # options simples, sans espaces
  exec sh "$(dirname "$0")/mettre-a-jour.sh" --dossier "$(cd "$(dirname "$0")/.." && pwd)" $MAJ_ARGS
fi
[ -z "$MAJ_ARGS" ] || { printf '%s\n' "--check, --force et --version vont avec --mettre-a-jour (--help)"; exit 2; }

etape() { echo; printf '%s\n' "== $*"; }
ok() { printf '%s\n' "   ok : $*"; }
avis() { printf '%s\n' "   ATTENTION : $*"; }
# Adresse de cette machine sur le réseau : celle de l'interface de la route par
# défaut (hostname -I peut donner d'abord un pont Docker ou un VPN).
adresse() {
  [ "$PUBLIER" = 0.0.0.0 ] || { printf '%s' localhost; return; }
  a=$(ip route get 1.1.1.1 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p')
  [ -n "$a" ] || a=$(hostname -I 2>/dev/null | awk '{print $1}')
  printf '%s' "${a:-localhost}"
}
arret() { printf '%s\n' "   ARRÊT : $*"; exit 1; }
demander() {  # demander VARIABLE "question" [défaut]
  eval "v=\${$1}"
  [ -n "$v" ] && return
  if [ -t 0 ] && [ "$ESSAI" = 0 ]; then
    printf "   %s%s : " "$2" "${3:+ [$3]}"; read -r v; [ -n "$v" ] || v=${3:-}
  else
    v=${3:-}
  fi
  eval "$1=\$v"
}
# /mnt/e/Enregistrements -> E:\Enregistrements\ (WSL : chemin vu par un Emby Windows)
windows() { printf '%s\n' "$1" | sed -E 's#^/mnt/([a-zA-Z])(/|$)#\U\1:\\#; s#/#\\#g; s#\\*$#\\#'; }

# Indice pour un dossier de la machine où le conteneur (PUID:PGID) ne peut pas écrire
remede() {
  U=$(getent passwd "$2" 2>/dev/null | cut -d: -f1); [ -n "$U" ] || U=$2
  printf '%s\n' "     dossier sur la machine : $1 ($(stat -c 'propriétaire %U:%G, droits %A' "$1" 2>/dev/null || echo introuvable))"
  printf '%s\n' "     le conteneur écrit sous le compte $U ($2:$3, PUID/PGID de docker/.env)."
  case "$1" in
    /mnt/[a-zA-Z]|/mnt/[a-zA-Z]/*)
      printf '%s\n' "     disque Windows (WSL) : donnez l'écriture dans Windows (Propriétés > Sécurité)," \
        "     ou montez le disque avec metadata (/etc/wsl.conf : [automount] options = \"metadata\")" ;;
    *)
      printf '%s\n' "     pour lui donner ce droit sans changer le propriétaire (paquet acl : sudo apt install acl) :" \
        "       sudo setfacl -R -m u:$U:rwX -m d:u:$U:rwX \"$1\"" \
        "     ou changer le propriétaire : sudo chown -R $2:$3 \"$1\"" \
        "     puis : sh $CODE/installation/docker.sh --verifier" ;;
  esac
}

CODE=$(cd "$(dirname "$0")/.." && pwd)
DK=$CODE/docker

# Bilan : refait toutes les vérifications sur l'installation en place.
bilan() {
  etape "Bilan"
  B_ERR=0
  erreur() { printf '%s\n' "   ERREUR : $*"; B_ERR=1; }
  E=$DK/.env
  [ -f "$E" ] && ok "réglages : $E" || erreur "$E absent (installation à faire)"
  D=$(sed -n 's/^DONNEES=//p' "$E" 2>/dev/null | tail -1)
  P=$(sed -n 's/^PORT=//p' "$E" 2>/dev/null | tail -1); P=${P:-8765}
  # Sans mot de passe, l'outil refuse de démarrer et le conteneur redémarre en
  # boucle : le dire d'abord, les autres contrôles n'auraient pas de sens.
  if [ -n "$D" ] && [ ! -f "$D/acces.json" ]; then
    erreur "aucun mot de passe : l'outil refuse de démarrer et le conteneur redémarre en boucle"
    printf '%s\n' "     cd $DK && $COMPOSE run --rm --entrypoint python detecteur outil/acces.py definir <nom>"
    printf '%s\n' "     puis : $COMPOSE restart"
  elif [ "$(docker inspect -f '{{.State.Running}}' detecteur 2>/dev/null)" = true ]; then
    ok "mot de passe défini"
    R=$(docker inspect -f '{{.RestartCount}}' detecteur)
    ok "conteneur en marche (redémarrages : $R)"
    [ "${R:-0}" -le 3 ] || avis "le conteneur redémarre souvent : docker logs detecteur"
    V=$(docker exec detecteur sh -c 'ffmpeg -hide_banner -version | head -1' 2>/dev/null | sed 's/ Copyright.*//')
    case "$V" in
      *"version 5.1"*) ok "$V" ;;
      "") erreur "ffmpeg ne démarre pas dans le conteneur" ;;
      *) avis "$V : pas la série 5.1 attendue" ;;
    esac
    PU=$(sed -n 's/^PUID=//p' "$E" | tail -1); PG=$(sed -n 's/^PGID=//p' "$E" | tail -1)
    for d in /enregistrements:ENREGISTREMENTS /bibliotheque:BIBLIOTHEQUE /donnees:DONNEES; do
      c=${d%%:*}; h=$(sed -n "s/^${d#*:}=//p" "$E" | tail -1)
      if docker exec detecteur sh -c "touch $c/.essai-ecriture && rm $c/.essai-ecriture" 2>/dev/null; then
        ok "écriture possible dans $c"
      else
        erreur "le conteneur ne peut pas écrire dans $c"
        remede "$h" "${PU:-1000}" "${PG:-1000}"
      fi
    done
    # Bibliothèques d'Emby montées (docker-compose.bibliotheques.yml) : destination des exports
    if [ -f "$DK/docker-compose.bibliotheques.yml" ]; then
      sed -n 's/^ *- "\(.*\):\(.*\)"$/\1|\2/p' "$DK/docker-compose.bibliotheques.yml" > "$DK/.bib.tmp"
      while IFS='|' read -r h c; do
        if docker exec detecteur sh -c 'touch "$1/.essai-ecriture" && rm "$1/.essai-ecriture"' sh "$c" 2>/dev/null; then
          ok "bibliothèque : écriture possible dans $c"
        elif docker exec detecteur test -d "$c" 2>/dev/null; then
          erreur "bibliothèque : le conteneur ne peut pas écrire dans $c (export impossible vers elle)"
          remede "$h" "${PU:-1000}" "${PG:-1000}"
        else
          erreur "bibliothèque : $c absent ou inaccessible dans le conteneur (dossier parent fermé au compte du conteneur, ou conteneur à recréer : cd $DK && $COMPOSE up -d --force-recreate)"
        fi
      done < "$DK/.bib.tmp"
      rm -f "$DK/.bib.tmp"
    fi
    C=$(docker exec detecteur python -c '
import time, urllib.error, urllib.request
for _ in range(15):
    try:
        print(urllib.request.urlopen("http://127.0.0.1:8765/", timeout=5).status); break
    except urllib.error.HTTPError as e:
        print(e.code); break
    except Exception:
        time.sleep(2)
' 2>/dev/null)
    if [ -n "$C" ]; then
      ok "l'outil répond dans le conteneur (HTTP $C), publié sur le port $P de cette machine"
    else
      erreur "l'outil ne répond pas ; dernières lignes :"
      docker logs --tail 5 detecteur 2>&1 | sed 's/^/     /'
    fi
  else
    erreur "conteneur arrêté ou absent ; dernières lignes :"
    docker logs --tail 10 detecteur 2>&1 | sed 's/^/     /'
  fi
  if [ -n "$D" ]; then
    if [ -f "$D/demande.sh" ] || [ -f "$D/demande.ps1" ]; then
      ok "script de demande pour Emby : $D/demande.*"
      # Emby (compte « emby », même machine) doit pouvoir lancer demande.sh et
      # écrire dans demandes/ : un /home/<compte> fermé aux autres l'en empêche.
      if [ -f "$D/demande.sh" ] && id emby >/dev/null 2>&1; then
        if [ "$(id -u)" != 0 ]; then
          avis "accès d'Emby à $D/demandes non vérifié (relancer avec sudo pour le vérifier)"
        elif runuser -u emby -- sh -c "test -r '$D/demande.sh' && test -w '$D/demandes'" 2>/dev/null; then
          ok "Emby peut déposer ses demandes dans $D/demandes"
        else
          erreur "Emby (compte emby) ne peut pas lire $D/demande.sh ou écrire dans $D/demandes : analyses jamais lancées"
          printf '%s\n' "     par exemple : sudo setfacl -m u:emby:x $(dirname "$D") && sudo setfacl -R -m u:emby:rwX $D/demandes && sudo setfacl -m u:emby:r $D/demande.sh"
          printf '%s\n' "     (ou choisir --donnees hors de votre dossier personnel, par exemple /srv/detecteur)"
        fi
      fi
    else
      avis "aucun script de demande pour Emby dans $D"
    fi
  fi
  echo
  if [ "$B_ERR" = 0 ]; then printf '%s\n' "   INSTALLATION RÉUSSIE"; else printf '%s\n' "   INSTALLATION À CORRIGER : voir les lignes ERREUR ci-dessus"; fi
  return $B_ERR
}
[ -f "$DK/docker-compose.yml" ] || arret "docker-compose.yml introuvable dans $DK"

# ---------------------------------------------------------------- 1. Docker
etape "1. Docker"
command -v docker >/dev/null 2>&1 || arret "Docker absent (Ubuntu ou Debian : sudo apt install docker.io docker-compose-v2, ou docker-compose)"
if docker compose version >/dev/null 2>&1; then COMPOSE="docker compose"
elif command -v docker-compose >/dev/null 2>&1; then COMPOSE="docker-compose"
else arret "Docker Compose absent (sudo apt install docker-compose-v2, ou docker-compose)"; fi
docker info >/dev/null 2>&1 || arret "Docker ne répond pas : démarrez-le, ou ajoutez-vous au groupe docker (sudo usermod -aG docker \$USER, puis rouvrir la session)"
ok "$(docker --version) ; $($COMPOSE version | head -1)"
WSL=0
grep -qi microsoft /proc/version 2>/dev/null && WSL=1
[ "$WSL" = 1 ] && ok "WSL : Emby sous Windows, chemins /mnt/<lettre> traduits pour lui"
if [ "$VERIFIER" = 1 ]; then B=0; bilan || B=$?; exit $B; fi

# ---------------------------------------------------------------- 2. réglages
etape "2. Réglages (docker/.env)"
ENV=$DK/.env
if [ -f "$ENV" ]; then
  ok ".env existant gardé"
  DONNEES=$(sed -n 's/^DONNEES=//p' "$ENV" | tail -1)
  case "$DONNEES" in ""|./*) DONNEES=$DK/${DONNEES#./}; [ "$DONNEES" = "$DK/" ] && DONNEES=$DK/donnees ;; esac
  ENREG=$(sed -n 's/^ENREGISTREMENTS=//p' "$ENV" | tail -1)
  BIBLIO=$(sed -n 's/^BIBLIOTHEQUE=//p' "$ENV" | tail -1)
  PORT=$(sed -n 's/^PORT=//p' "$ENV" | tail -1); PORT=${PORT:-8765}
  PUBLIER=$(sed -n 's/^PUBLIER=//p' "$ENV" | tail -1); PUBLIER=${PUBLIER:-127.0.0.1}
else
  NEUF=1
  if [ -z "$EMBY" ]; then
    if [ -d /var/lib/emby ]; then EMBY=/var/lib/emby
    elif [ "$WSL" = 1 ]; then
      for d in /mnt/c/Users/*/AppData/Roaming/Emby-Server /mnt/c/ProgramData/Emby-Server; do
        [ -d "$d/programdata" ] && EMBY=$d && break
      done
    fi
  fi
  [ -n "$EMBY" ] && [ ! -d "$EMBY" ] && arret "données d'Emby introuvables : $EMBY"
  [ -n "$EMBY" ] && ok "données d'Emby : $EMBY" || avis "données d'Emby introuvables (--emby) : marges et bibliothèques ne seront pas lues"
  [ -z "$ENREG" ] && [ -d /var/lib/emby/data/livetv/recordings ] && ENREG=/var/lib/emby/data/livetv/recordings
  demander ENREG "Dossier où Emby enregistre (vu d'ici)"
  # sous sudo, ~ serait /root : dossier de l'utilisateur qui a lancé sudo
  H=$HOME; [ -n "${SUDO_USER:-}" ] && H=$(getent passwd "$SUDO_USER" | cut -d: -f6)
  DEF=${H:-$HOME}/detecteur-donnees; [ "$WSL" = 1 ] && DEF=/mnt/c/detecteur-donnees
  demander DONNEES "Données du détecteur (à sauvegarder)" "$DEF"
  demander BIBLIO "Dossier des exports sans pubs" "$DONNEES/exports"
  for v in "$ENREG" "$BIBLIO" "$DONNEES"; do
    case "$v" in /*) ;; *) arret "chemin absolu attendu (commençant par /) : « $v »" ;; esac
  done
  [ -n "$ENREG" ] && [ -d "$ENREG" ] || arret "dossier des enregistrements introuvable : « $ENREG »"
  # Les .edl sont écrits à côté des vidéos : même propriétaire que les enregistrements
  PUID=$(stat -c %u "$ENREG"); PGID=$(stat -c %g "$ENREG")
  ok "enregistrements : $ENREG (propriétaire $PUID:$PGID, repris pour le conteneur)"
  # Chemins vus par Emby -> chemins vus par le conteneur
  if [ "$WSL" = 1 ] && printf '%s\n' "$ENREG" | grep -q '^/mnt/[a-zA-Z]'; then
    E=$(windows "$ENREG" | sed 's#\\#\\\\#g'); B=$(windows "$BIBLIO" | sed 's#\\#\\\\#g')
    CHEMINS="[[\"$E\",\"/enregistrements/\"],[\"$B\",\"/bibliotheque/\"]]"
  else
    CHEMINS="[[\"${ENREG%/}/\",\"/enregistrements/\"],[\"${BIBLIO%/}/\",\"/bibliotheque/\"]]"
  fi
  RENDER_GID=$(getent group render 2>/dev/null | cut -d: -f3 || true)
  CONTENU="# Écrit par installation/docker.sh ; modifiable (voir .env.exemple et GUIDE.md, section 3).
ENREGISTREMENTS=$ENREG
BIBLIOTHEQUE=$BIBLIO
DONNEES=$DONNEES
EMBY=${EMBY:-$DONNEES/vide}
CHEMINS=$CHEMINS
UTILISATEUR=admin
PORT=$PORT
PUBLIER=$PUBLIER
TZ=$(cat /etc/timezone 2>/dev/null || echo America/Toronto)
PUID=$PUID
PGID=$PGID
VAAPI=$VAAPI
RENDER_GID=${RENDER_GID:-109}
#ASSISTANT=1
#ASSISTANT_ACTIF=oui
#CLAUDE_DETECTION=oui
#ANTHROPIC_API_KEY=
#CLAUDE_CODE_OAUTH_TOKEN="
  if [ "$ESSAI" = 1 ]; then printf '%s\n' "$CONTENU" | sed 's/^/   (essai) /'
  else printf '%s\n' "$CONTENU" > "$ENV"; chmod 600 "$ENV"; ok ".env écrit"; fi
fi
PUID=$(sed -n 's/^PUID=//p' "$ENV" 2>/dev/null | tail -1); PUID=${PUID:-1000}
PGID=$(sed -n 's/^PGID=//p' "$ENV" 2>/dev/null | tail -1); PGID=${PGID:-1000}
VAAPI=$(sed -n 's/^VAAPI=//p' "$ENV" 2>/dev/null | tail -1); VAAPI=${VAAPI:-0}

# Carte graphique : fichier docker-compose.override.yml (lu par Compose avec le principal)
if [ "$VAAPI" = 1 ]; then
  [ -d /dev/dri ] || avis "/dev/dri absent : pas de carte graphique visible ici"
  OVR="# Écrit par installation/docker.sh : export par la carte graphique (VA-API).
services:
  detecteur:
    devices:
      - /dev/dri:/dev/dri
    group_add:
      - \"\${RENDER_GID:-109}\""
  [ "$ESSAI" = 1 ] || printf '%s\n' "$OVR" > "$DK/docker-compose.override.yml"
  ok "carte graphique : docker-compose.override.yml"
fi

# ---------------------------------------------------------------- 3. données
etape "3. Données ($DONNEES)"
if [ "$ESSAI" = 0 ]; then
  # Le conteneur tourne sous PUID:PGID : il doit pouvoir écrire ses données, et dans
  # la bibliothèque d'export si c'est ce script qui la crée
  donner() {
    if [ "$(id -u)" = 0 ]; then chown -R "$PUID:$PGID" "$1"
    else sudo chown -R "$PUID:$PGID" "$1" || avis "donnez $1 à $PUID:$PGID (chown)"; fi
  }
  mkdir -p "$DONNEES/demandes" "$DONNEES/vide"
  [ "$(stat -c %u "$DONNEES")" = "$PUID" ] || donner "$DONNEES"
  # (un dossier absent au démarrage du conteneur serait créé par Docker, au nom de root)
  if [ -n "$BIBLIO" ]; then
    mkdir -p "$BIBLIO"
    if [ "$(stat -c %u "$BIBLIO")" != "$PUID" ] && [ -z "$(ls -A "$BIBLIO")" ]; then donner "$BIBLIO"; fi
  fi
  ok "dossier prêt"
fi

# ---------------------------------------------------------------- 4. image
etape "4. Construction de l'image"
cd "$DK"
if [ "$ESSAI" = 1 ]; then printf '%s\n' "   (essai) $COMPOSE build"
else $COMPOSE build -q || arret "construction de l'image"; ok "image detecteur:local"; fi

# ---------------------------------------------------------------- 4b. bibliothèques
# Les exports vont dans les bibliothèques d'Emby : le conteneur ne voit que les
# dossiers montés. Chaque dossier de bibliothèque est monté AU MÊME CHEMIN (aucune
# traduction à faire), dans docker-compose.bibliotheques.yml ; COMPOSE_FILE de .env
# le fait lire aussi par un « docker compose » lancé à la main.
etape "4b. Bibliothèques d'Emby (destination des exports)"
BIB=$DK/docker-compose.bibliotheques.yml
if [ "$SANS_BIB" = 1 ]; then ok "non montées (--sans-bibliotheques) : exports vers $BIBLIO seulement"
elif [ "$ESSAI" = 1 ]; then printf '%s\n' "   (essai) lecture des bibliothèques d'Emby dans un conteneur temporaire"
else
  # fichier principal seulement : un dossier disparu ne doit pas être recréé par Docker
  $COMPOSE -f docker-compose.yml run --rm --no-deps -T --entrypoint python detecteur -c '
import sys
sys.path[:0] = ["/app", "/app/outil"]
import bibliotheques
for b in bibliotheques._emby():
    for d in b["dossiers"]:
        # traduits par CHEMINS : déjà montés (enregistrements, export)
        if not d.startswith(("/enregistrements", "/bibliotheque")):
            print(b["nom"] + "|" + d)' > "$DK/.bib.tmp" 2>/dev/null || true
  VOL=; AJ=; N=0
  while IFS='|' read -r nom d; do
    [ -n "$d" ] || continue
    w=
    if [ "$WSL" = 1 ] && printf '%s' "$d" | grep -qE '^[A-Za-z]:\\'; then
      w=$d
      h=$(printf '%s' "$d" | sed -E 's#^([A-Za-z]):#/mnt/\L\1#; s#\\#/#g; s#/+$##')
    else
      h=${d%/}
    fi
    case "$h/" in "${ENREG%/}/"*|"${BIBLIO%/}/"*) continue ;; esac   # déjà monté
    case "${ENREG%/}/" in "$h/"*) continue ;; esac                    # contient les enregistrements
    if [ ! -d "$h" ]; then
      avis "« $nom » : $h introuvable sur cette machine (disque non monté ?) : pas d'export vers lui"
      continue
    fi
    printf '%s\n' "     $nom : $h"
    VOL="$VOL
      - \"$h:$h\""
    [ -n "$w" ] && AJ="$AJ|$w|$h"
    N=$((N+1))
  done < "$DK/.bib.tmp"
  rm -f "$DK/.bib.tmp"
  if [ "$N" = 0 ]; then
    ok "aucune bibliothèque d'Emby à monter : exports vers $BIBLIO"
    rm -f "$BIB"
  else
    R=o
    if [ -t 0 ]; then printf "   Monter ces %s dossier(s) dans le conteneur, au même chemin ? [O/n] " "$N"; read -r R; R=${R:-o}; fi
    case "$R" in
      [nN]*) rm -f "$BIB"; ok "non montées : exports vers $BIBLIO seulement" ;;
      *)
        printf '%s\n' "# Écrit par installation/docker.sh : bibliothèques d'Emby (exports), au même chemin." \
          "# Refait à chaque passage du script ; --sans-bibliotheques pour s'en passer." \
          "services:" "  detecteur:" "    volumes:$VOL" > "$BIB"
        # WSL : Emby (Windows) nomme F:\Series, le conteneur /mnt/f/Series
        printf '%s' "$AJ" | tr '|' '\n' | sed '/^$/d' | paste - - | while IFS="$(printf '\t')" read -r w h; do
          W=$(printf '%s' "$w" | sed 's#\\#\\\\#g; s#\\*$#\\\\#')
          W2=$(printf '%s' "$W" | sed 's#\\#\\\\#g')     # pour le remplacement de sed
          grep -qF "\"$W\"" "$ENV" || sed -i "s#^CHEMINS=\(.*\)]\$#CHEMINS=\1,[\"$W2\",\"$h/\"]]#" "$ENV"
        done
        ok "montées : $BIB" ;;
    esac
  fi
  # Fichiers lus par Compose (l'override de la carte graphique n'est plus lu
  # d'office quand COMPOSE_FILE est donné)
  CF=docker-compose.yml
  [ -f "$DK/docker-compose.override.yml" ] && CF=$CF:docker-compose.override.yml
  [ -f "$BIB" ] && CF=$CF:docker-compose.bibliotheques.yml
  sed -i '/^COMPOSE_FILE=/d' "$ENV"
  [ "$CF" = docker-compose.yml ] || printf 'COMPOSE_FILE=%s\n' "$CF" >> "$ENV"
fi

# ---------------------------------------------------------------- 5. mot de passe
etape "5. Mot de passe de l'outil"
if [ -f "$DONNEES/acces.json" ]; then ok "déjà défini"
elif [ "$ESSAI" = 1 ]; then printf '%s\n' "   (essai) $COMPOSE run --rm detecteur outil/acces.py definir <nom>"
elif [ -t 0 ]; then
  printf "   Nom d'utilisateur pour l'outil [admin] : "; read -r NOM
  $COMPOSE run --rm --no-deps --entrypoint python detecteur outil/acces.py definir "${NOM:-admin}"
else
  avis "à faire : cd $DK && $COMPOSE run --rm --entrypoint python detecteur outil/acces.py definir <nom>"
fi

# ---------------------------------------------------------------- 6. démarrage
etape "6. Démarrage"
if [ "$ESSAI" = 0 ]; then
  $COMPOSE up -d --force-recreate || arret "démarrage du conteneur"
  i=0; while [ $i -lt 30 ] && ! docker logs detecteur 2>&1 | grep -q "Outil de validation"; do sleep 2; i=$((i+1)); done
  # « Outil de validation : http://0.0.0.0:8765/ » est l'adresse VUE DU CONTENEUR : remplacée
  docker logs detecteur 2>&1 | grep -E "Versions|Accès|refus|Erreur" | tail -3 | sed 's/^/   /'
  ok "outil : http://$(adresse):$PORT"
fi

# ---------------------------------------------------------------- 7. Emby
# Texte de remplacement de sed : sans cela, sed avale les « \ » d'un chemin Windows.
pour_sed() { printf '%s' "$1" | sed 's/[\\&#]/\\&/g'; }
etape "7. Brancher Emby (post-traitement : dépôt d'une demande dans $DONNEES/demandes)"
if [ "$WSL" = 1 ] && printf '%s\n' "$DONNEES" | grep -q '^/mnt/[a-zA-Z]'; then
  DW=$(windows "$DONNEES")
  PS1="$DONNEES/demande.ps1"
  if [ "$ESSAI" = 0 ]; then
    sed "s#^\\\$File = .*#\$File = \"$(pour_sed "${DW}demandes")\"#" "$CODE/scripts_emby/demande.ps1" > "$PS1"
  fi
  printf '%s\n' "   Emby sous Windows, Télé en direct > Post-traitement :"
  printf '%s\n' "     Application : powershell.exe"
  printf '%s\n' "     Arguments   : -NoProfile -ExecutionPolicy Bypass -File \"${DW}demande.ps1\" \"{path}\" \"{channelname}\" \"{channelnumber}\""
  printf '%s\n' "   ATTENTION (WSL) : Debian s'éteint quelques minutes après la dernière fenêtre WSL ;"
  printf '%s\n' "   les demandes attendent alors. Voir GUIDE.md, 2.4 (tâche planifiée « sleep infinity »)."
else
  SH="$DONNEES/demande.sh"
  if [ "$ESSAI" = 0 ]; then
    sed "s#^FILE=.*#FILE=\"$(pour_sed "$DONNEES/demandes")\"#" "$CODE/scripts_emby/demande.sh" > "$SH"
    chmod 755 "$SH"
  fi
  printf '%s\n' "   Emby sous Linux (même machine), Télé en direct > Post-traitement (deux champs) :"
  printf '%s\n' "     Application : /bin/sh"
  printf '%s\n' "     Arguments   : $SH \"{path}\" \"{channelname}\" \"{channelnumber}\""
  printf '%s\n' "   L'utilisateur d'Emby doit pouvoir écrire dans $DONNEES/demandes."
fi

etape "Terminé"
printf '%s\n' "   Outil : http://$(adresse):$PORT"
printf '%s\n' "   Mise à jour depuis GitHub : sh $CODE/installation/docker.sh --mettre-a-jour (--check pour seulement vérifier)"
printf '%s\n' "   Revérifier plus tard : sh $CODE/installation/docker.sh --verifier"

if [ "$ESSAI" = 0 ]; then
  B=0; bilan || B=$?
  # Installation neuve réussie : analyse proposée des enregistrements d'Emby déjà
  # sur le disque, dans le conteneur (il lit les minuteries et la base d'Emby
  # sous /emby, s'il est monté ; la question est posée par analyser_existants.py).
  if [ "$B" = 0 ] && [ "$NEUF" = 1 ] && [ -t 0 ]; then
    etape "Enregistrements déjà sur le disque"
    (cd "$DK" && $COMPOSE exec detecteur python -W ignore analyser_existants.py) \
      || avis "analyse des enregistrements existants : échec (installation non touchée)"
    # WSL éteint Debian (donc Docker) après la dernière fenêtre WSL : une analyse
    # interrompue est reprise au redémarrage, mais abandonnée après 2 interruptions.
    [ "$WSL" = 1 ] && avis "WSL : gardez une fenêtre WSL ouverte jusqu'à la fin des analyses (journal : $DONNEES/journaux) ; sinon elles s'arrêtent avec Debian"
  fi
  exit $B
fi
