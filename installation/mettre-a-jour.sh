#!/bin/sh
#
# mettre-a-jour.sh : met à jour le détecteur depuis les versions publiées sur
# GitHub. Lancé à la main, sous Linux (ou WSL), pour les deux installations :
#
#   Ubuntu sans Docker (installation/ubuntu.sh), en root :
#     sudo sh /opt/detecteur/installation/mettre-a-jour.sh [options]
#   Docker (installation/docker.sh), avec le compte qui a installé, depuis le
#   dossier du code :
#     sh installation/mettre-a-jour.sh [options]
#
#   1. Demande à GitHub la dernière version publiée, la compare à la version
#      installée (fichier VERSION du dossier du code).
#   2. Télécharge l'archive, SHA256SUMS, sa signature et la clé publique ;
#      vérifie que la clé est bien celle de l'auteur (empreinte inscrite dans
#      ce script), la signature, puis la somme de l'archive.
#   3. S'arrête sans rien changer si un traitement tourne (analyse, coupure,
#      recalcul, export ou réparation dans l'outil) ou si Emby enregistre.
#   4. Sauvegarde le code en place, puis :
#      - Ubuntu : relance installation/ubuntu.sh de la nouvelle version avec les
#        mêmes options que l'installation (relues dans config.json et le service) ;
#      - Docker : met le nouveau code dans le dossier (docker/.env et les fichiers
#        écrits par docker.sh sont gardés) et relance installation/docker.sh, qui
#        reconstruit l'image et redémarre le conteneur.
#      Les fichiers qui n'existent plus dans la nouvelle version sont retirés.
#   5. Si l'installation ou son bilan échoue : remet l'ancienne version.
#
# Options :
#   -c, --check     affiche l'état, ne change rien ; code 2 si une mise à jour existe
#   -f, --force     réinstalle même si la version installée est à jour
#   --version TAG   installe cette version (ex. v2026.12.18-0c6d234) plutôt que la dernière
#   --dossier D     dossier du code (défaut : celui de ce script s'il est installé,
#                   sinon /opt/detecteur)
#   -h, --help      cette aide
#
# Variables d'environnement (facultatives) :
#   GITHUB_TOKEN    jeton GitHub, si la limite d'appels anonymes est atteinte
#
# Ce que la mise à jour garde : config.json ou docker/.env, les données
# (validations, profils, repères, mot de passe), l'environnement Python et le service.
# Sauvegardes du code (les 5 dernières) : /var/backups/detecteur (Ubuntu),
# <dossier parent du code>/detecteur-sauvegardes (Docker).
# Journal : journalctl -t detecteur-maj
#
# Codes de sortie :
#   0  à jour, ou mise à jour faite
#   1  erreur (rien n'est changé, ou l'ancienne version a été remise)
#   2  mise à jour disponible (--check seulement)
#   3  traitement en cours : réessayer plus tard (rien n'est changé)
set -eu
export LC_ALL=C

# Ce fichier est remplacé pendant la mise à jour : le script se relance depuis une copie.
if [ -z "${DETECTEUR_MAJ_COPIE:-}" ]; then
  COPIE=$(mktemp "${TMPDIR:-/tmp}/detecteur-maj-script.XXXXXX")
  cp "$0" "$COPIE"
  DETECTEUR_MAJ_COPIE=$COPIE DETECTEUR_MAJ_ORIGINE=$0 exec sh "$COPIE" "$@"
fi
trap 'rm -f "$DETECTEUR_MAJ_COPIE"' EXIT

DEPOT="reneboulard/livetv-ad-detector"
# Empreinte de la clé qui signe les versions. Elle vient de l'installation
# d'origine (vérifiée à la main), jamais du téléchargement.
EMPREINTE="SHA256:rhgwt8UI4Xj83+UG369HpQ9W3UObdE/GkSspKmiuu3A"
GARDER=5
API="https://api.github.com/repos/$DEPOT/releases"
TELECHARGEMENT="https://github.com/$DEPOT/releases/download"
# Pour les essais seulement (dépôt et clé d'essai) ; jamais en usage normal.
[ -n "${DETECTEUR_MAJ_ESSAI_API:-}" ] && API=$DETECTEUR_MAJ_ESSAI_API
[ -n "${DETECTEUR_MAJ_ESSAI_TELECHARGEMENT:-}" ] && TELECHARGEMENT=$DETECTEUR_MAJ_ESSAI_TELECHARGEMENT
[ -n "${DETECTEUR_MAJ_ESSAI_EMPREINTE:-}" ] && EMPREINTE=$DETECTEUR_MAJ_ESSAI_EMPREINTE

DOSSIER=
CHECK=0
FORCE=0
VOULUE=

# ------------------------------------------------------------ affichage
journal() { logger -t detecteur-maj -- "$*" 2>/dev/null || true; }
log()  { printf '%s\n' ">> $*"; journal "$*"; }
ok()   { printf '%s\n' ">> OK : $*"; journal "OK : $*"; }
avis() { printf '%s\n' ">> ATTENTION : $*" >&2; journal "ATTENTION : $*"; }
die()  { printf '%s\n' ">> ERREUR : $*" >&2; journal "ERREUR : $*"; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    -c|--check) CHECK=1 ;;
    -f|--force) FORCE=1 ;;
    --version) VOULUE=${2:-}; shift ;;
    --dossier) DOSSIER=${2:-}; shift ;;
    -h|--help) sed -n '2,/^[^#]/p' "$0" | sed -n 's/^# \{0,1\}//p'; exit 0 ;;
    *) die "option inconnue : $1 (--help)" ;;
  esac
  shift
done

# ------------------------------------------------------------ installation visée
installe() {  # une installation : Ubuntu (config.json et .venv) ou Docker (docker/.env)
  { [ -f "$1/config.json" ] && [ -x "$1/.venv/bin/python" ]; } || [ -f "$1/docker/.env" ]
}
if [ -z "$DOSSIER" ]; then
  # Le dossier de ce script s'il est installé ; sinon (script tiré d'une
  # archive décompressée ailleurs) l'emplacement d'Ubuntu par défaut.
  ICI=$(cd "$(dirname "$DETECTEUR_MAJ_ORIGINE")/.." 2>/dev/null && pwd || true)
  if [ -n "$ICI" ] && installe "$ICI"; then DOSSIER=$ICI; else DOSSIER=/opt/detecteur; fi
fi
DOSSIER=${DOSSIER%/}
case "$DOSSIER" in /?*) ;; *) die "dossier du code invalide : $DOSSIER" ;; esac
[ -f "$DOSSIER/postprocess.py" ] && [ -d "$DOSSIER/installation" ] \
  || die "$DOSSIER n'est pas une installation du détecteur (postprocess.py absent) ; --dossier"
if [ -f "$DOSSIER/docker/.env" ] && ! [ -d "$DOSSIER/.venv" ]; then MODE=docker
elif [ -x "$DOSSIER/.venv/bin/python" ]; then MODE=ubuntu
else die "$DOSSIER : ni installation Ubuntu (.venv absent) ni installation Docker (docker/.env absent)"; fi

for c in curl tar sha256sum ssh-keygen flock logger; do
  command -v "$c" >/dev/null 2>&1 || die "commande absente : $c"
done
if [ "$MODE" = ubuntu ]; then
  [ "$(id -u)" = 0 ] || die "installation Ubuntu : à lancer en root (sudo sh $DETECTEUR_MAJ_ORIGINE)"
  VERROU=/run/detecteur-maj.lock
  SAUVEGARDES=/var/backups/detecteur
else
  # docker.sh se lance avec le compte qui a installé : le code lui appartient.
  [ "$(id -u)" = "$(stat -c %u "$DOSSIER")" ] \
    || die "installation Docker : lancez la mise à jour avec le compte à qui appartient $DOSSIER ($(stat -c %U "$DOSSIER")), sans sudo"
  command -v docker >/dev/null 2>&1 || die "Docker absent"
  VERROU=$DOSSIER/.mise-a-jour.verrou
  SAUVEGARDES=$(dirname "$DOSSIER")/detecteur-sauvegardes
fi
log "Installation : $DOSSIER ($MODE)"

# Un seul à la fois
exec 9>"$VERROU"
flock -n 9 || die "une autre mise à jour est déjà en cours"

TRAVAIL=$(mktemp -d "${TMPDIR:-/tmp}/detecteur-maj.XXXXXX")
trap 'rm -rf "$TRAVAIL" "$DETECTEUR_MAJ_COPIE"' EXIT
trap 'exit 1' INT TERM

# Version installée. Un VERSION en JSON est celui de deployer.py (installation
# gérée par l'auteur, mise à jour depuis son dépôt) : ne pas y toucher.
INSTALLEE=
if [ -f "$DOSSIER/VERSION" ]; then
  case "$(head -c 1 "$DOSSIER/VERSION")" in
    "{") die "cette installation est mise à jour par deployer.py (VERSION en JSON) : ne pas utiliser ce script ici" ;;
  esac
  INSTALLEE=$(tr -dc '0-9a-f' < "$DOSSIER/VERSION" | head -c 40)
fi

# ------------------------------------------------------------ 1. version publiée
api() {
  if [ -n "${GITHUB_TOKEN:-}" ]; then
    curl --fail --silent --show-error --retry 3 --location -H "Accept: application/vnd.github+json" \
      -H "User-Agent: detecteur-maj" -H "Authorization: Bearer $GITHUB_TOKEN" "$1"
  else
    curl --fail --silent --show-error --retry 3 --location -H "Accept: application/vnd.github+json" \
      -H "User-Agent: detecteur-maj" "$1"
  fi
}
if [ -n "$VOULUE" ]; then URL="$API/tags/$VOULUE"; else URL="$API/latest"; fi
log "Version publiée : $URL"
api "$URL" > "$TRAVAIL/release.json" 2> "$TRAVAIL/curl.err" \
  || die "GitHub ne répond pas ($(tail -1 "$TRAVAIL/curl.err")) ; réseau, version inexistante, ou limite d'appels (GITHUB_TOKEN)"
# Lu sans Python ni jq (un hôte Docker n'a pas toujours Python)
TAG=$(tr -d '\n' < "$TRAVAIL/release.json" | sed -n 's/.*"tag_name"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p')
printf '%s\n' "$TAG" | grep -Eqx 'v[0-9]{4}\.[0-9]{2}\.[0-9]{2}-[0-9a-f]{7,40}' || die "étiquette inattendue : $TAG"
grep -o '"name"[[:space:]]*:[[:space:]]*"[^"]*"' "$TRAVAIL/release.json" | sed 's/.*"\([^"]*\)"$/\1/' > "$TRAVAIL/noms.txt"
PUBLIEE=${TAG##*-}
ARCHIVE=detecteur-$PUBLIEE.tar.gz
for f in "$ARCHIVE" SHA256SUMS SHA256SUMS.sig signataires; do
  grep -qx "$f" "$TRAVAIL/noms.txt" || die "la version $TAG n'a pas le fichier $f"
done
log "Version publiée : $PUBLIEE ($TAG)"
if [ -n "$INSTALLEE" ]; then log "Version installée : $INSTALLEE"
else avis "version installée inconnue (pas de fichier VERSION : installation faite avant les scripts de mise à jour)"; fi

if [ "$FORCE" = 0 ] && [ -n "$INSTALLEE" ]; then
  case "$PUBLIEE" in
    "$INSTALLEE"*) ok "déjà à jour ($INSTALLEE)"; exit 0 ;;
  esac
fi
log "Mise à jour disponible : ${INSTALLEE:-inconnue} -> $PUBLIEE"
if [ "$CHECK" = 1 ]; then
  log "--check : rien n'est changé"
  exit 2
fi

# ------------------------------------------------------------ 2. téléchargement et vérification
mkdir "$TRAVAIL/maj"
for f in "$ARCHIVE" SHA256SUMS SHA256SUMS.sig signataires; do
  curl --fail --silent --show-error --retry 3 --location -H "User-Agent: detecteur-maj" \
    -o "$TRAVAIL/maj/$f" "$TELECHARGEMENT/$TAG/$f" 2> "$TRAVAIL/curl.err" \
    || die "téléchargement de $f impossible ($(tail -1 "$TRAVAIL/curl.err"))"
done
cd "$TRAVAIL/maj"
# La clé publiée doit être celle de l'auteur : sinon une archive et une clé
# remplacées ensemble passeraient la vérification de signature.
CLE=$(cut -d" " -f3- signataires | ssh-keygen -lf - 2>/dev/null | awk '{print $2}')
[ "$CLE" = "$EMPREINTE" ] || die "clé de signature inconnue ($CLE ; attendue $EMPREINTE) : rien n'est installé"
ssh-keygen -Y verify -f signataires -I detecteur@publication -n detecteur -s SHA256SUMS.sig \
  < SHA256SUMS > "$TRAVAIL/sig.txt" 2>&1 || die "signature invalide : $(head -1 "$TRAVAIL/sig.txt") ; rien n'est installé"
sha256sum -c --ignore-missing --quiet SHA256SUMS > "$TRAVAIL/somme.txt" 2>&1 \
  || die "somme de contrôle fausse pour $ARCHIVE ; rien n'est installé"
grep -q "  $ARCHIVE\$" SHA256SUMS || die "$ARCHIVE absent de SHA256SUMS ; rien n'est installé"
ok "signature et somme vérifiées (clé $EMPREINTE)"
mkdir "$TRAVAIL/nouveau"
tar -xzf "$ARCHIVE" -C "$TRAVAIL/nouveau" --no-same-owner || die "archive illisible"
NOUVEAU=$TRAVAIL/nouveau/detecteur
[ -f "$NOUVEAU/installation/ubuntu.sh" ] && [ -f "$NOUVEAU/installation/docker.sh" ] \
  && [ -f "$NOUVEAU/postprocess.py" ] || die "archive incomplète"
tar -tzf "$ARCHIVE" | sed -n 's#^detecteur/##p' | grep -v '/$' | grep -v '^$' | sort > "$TRAVAIL/fichiers.txt"

# ------------------------------------------------------------ 3. réglages de l'installation
if [ "$MODE" = ubuntu ]; then
  # Relus dans config.json et le service, pour relancer ubuntu.sh avec les mêmes choix.
  "$DOSSIER/.venv/bin/python" - "$DOSSIER" > "$TRAVAIL/reglages.txt" <<'EOF' || die "config.json illisible"
import json, os, sys
d = sys.argv[1]
try:
    c = json.load(open(os.path.join(d, "config.json"), encoding="utf-8-sig"))
except FileNotFoundError:
    c = {}
print("DONNEES=" + str(c.get("donnees") or "/var/lib/detecteur"))
print("ENREG=" + str(c.get("enregistrements") or ""))
print("PORT=" + str(c.get("port") or 8765))
print("ECOUTE=" + str(c.get("ecoute") or "127.0.0.1"))
print("ASSISTANT=" + ("1" if c.get("assistant") is True else "0"))
ff = str(c.get("ffmpeg") or "")
print("FFSYS=" + ("0" if (not ff or ff == os.path.join(d, "bin", "ffmpeg")) else "1"))
EOF
  DONNEES=$(sed -n 's/^DONNEES=//p' "$TRAVAIL/reglages.txt")
  ENREG=$(sed -n 's/^ENREG=//p' "$TRAVAIL/reglages.txt")
  PORT=$(sed -n 's/^PORT=//p' "$TRAVAIL/reglages.txt")
  ECOUTE=$(sed -n 's/^ECOUTE=//p' "$TRAVAIL/reglages.txt")
  ASSISTANT=$(sed -n 's/^ASSISTANT=//p' "$TRAVAIL/reglages.txt")
  FFSYS=$(sed -n 's/^FFSYS=//p' "$TRAVAIL/reglages.txt")
  UNITE=/etc/systemd/system/detecteur.service
  UTIL=$(sed -n 's/^User=//p' "$UNITE" 2>/dev/null | head -1)
  set -- --dossier "$DOSSIER" --donnees "$DONNEES" --port "$PORT"
  [ -n "$ENREG" ] && set -- "$@" --enregistrements "$ENREG"
  [ -n "$UTIL" ] && set -- "$@" --utilisateur "$UTIL"
  [ "$ECOUTE" = "0.0.0.0" ] && set -- "$@" --reseau
  [ "$ASSISTANT" = 1 ] && set -- "$@" --assistant
  [ "$FFSYS" = 1 ] && set -- "$@" --ffmpeg-systeme
  [ -f "$UNITE" ] || set -- "$@" --sans-service
else
  # docker.sh relit docker/.env (port, réseau, carte graphique, dossiers). Seul
  # le refus des bibliothèques d'Emby n'y est pas noté : sans leur fichier, ne
  # pas les monter (docker.sh les monterait d'office sans terminal).
  ENV=$DOSSIER/docker/.env
  DONNEES=$(sed -n 's/^DONNEES=//p' "$ENV" | tail -1)
  case "$DONNEES" in ""|./*) DONNEES=$DOSSIER/docker/${DONNEES#./} ;; esac
  ENREG=$(sed -n 's/^ENREGISTREMENTS=//p' "$ENV" | tail -1)
  set --
  [ -f "$DOSSIER/docker/docker-compose.bibliotheques.yml" ] || set -- --sans-bibliotheques
fi
log "Options de l'installation : ${*:-(celles de docker/.env)}"

# ------------------------------------------------------------ 4. rien ne doit tourner
# Les processus des conteneurs sont visibles d'ici. « postprocess.py surveiller »
# (service d'analyse du conteneur) tourne toujours : c'est son travail qui compte.
OCCUPE=
P=$(pgrep -af 'python[0-9.]* .*(postprocess|measure|detect|coupure|recalcul|matin|chapitres)\.py' 2>/dev/null \
    | grep -v -e 'surveiller' -e 'detecteur-maj' || true)
[ -n "$P" ] && OCCUPE="traitement du détecteur en cours : $(printf '%s' "$P" | head -1)"
if [ -z "$OCCUPE" ] && [ -n "$(ls -A "$DONNEES/demandes/en_cours" 2>/dev/null)" ]; then
  OCCUPE="demande d'analyse en cours ($DONNEES/demandes/en_cours)"
fi
if [ -z "$OCCUPE" ]; then
  # Un enfant fini que l'outil n'a pas encore ramassé (zombie, « <defunct> » : recalcul
  # ou copie lancés après une validation) ne travaille plus : il ne compte pas.
  for pid in $(pgrep -f 'python[0-9.]* .*outil/serveur\.py' 2>/dev/null || true); do
    E=$(ps -o stat=,pid=,args= --ppid "$pid" 2>/dev/null | awk '$1 !~ /^Z/ {$1=""; print; exit}' || true)
    [ -n "$E" ] && OCCUPE="l'outil travaille (export, réparation ou assistant) :$E" && break
  done
fi
if [ -z "$OCCUPE" ] && [ -n "$ENREG" ] && [ -d "$ENREG" ]; then
  F=$(find "$ENREG" -type f \( -name '*.ts' -o -name '*.mkv' -o -name '*.mp4' \) -mmin -2 2>/dev/null | head -1)
  [ -n "$F" ] && OCCUPE="Emby enregistre (fichier modifié il y a moins de 2 min : $F)"
fi
if [ -n "$OCCUPE" ]; then
  avis "$OCCUPE"
  log "rien n'est changé : relancez la mise à jour plus tard"
  exit 3
fi
ok "aucun traitement en cours"

# ------------------------------------------------------------ 5. sauvegarde
mkdir -p "$SAUVEGARDES"
chmod 700 "$SAUVEGARDES"
SAUV=$SAUVEGARDES/detecteur-${INSTALLEE:-inconnue}-$(date +%Y%m%d-%H%M%S).tgz
tar -czf "$SAUV" --exclude=./.venv --exclude='*/__pycache__' -C "$DOSSIER" . \
  || die "sauvegarde impossible ($SAUV) ; rien n'est changé"
ok "code en place sauvegardé : $SAUV"
ls -1t "$SAUVEGARDES"/detecteur-*.tgz 2>/dev/null | tail -n +$((GARDER + 1)) | while read -r v; do rm -f "$v"; done

remettre() {  # remettre [options de docker.sh]
  avis "remise de l'ancienne version ($SAUV)…"
  if [ "$MODE" = ubuntu ]; then systemctl stop detecteur 2>/dev/null || true; fi
  # Le code de la nouvelle version part (sauf l'environnement Python), puis l'ancien revient.
  while IFS= read -r f; do
    case "$f" in ""|/*|*..*) continue ;; esac
    rm -f "$DOSSIER/$f"
  done < "$TRAVAIL/fichiers.txt"
  rm -f "$DOSSIER/VERSION" "$DOSSIER/.fichiers-installes"
  tar -xzf "$SAUV" -C "$DOSSIER" || avis "remise incomplète : décompressez $SAUV dans $DOSSIER à la main"
  if [ "$MODE" = ubuntu ]; then
    if [ -f "$UNITE" ]; then systemctl start detecteur 2>/dev/null || true; fi
  else
    # L'image de l'ancien code est refaite (couches en cache) et le conteneur redémarré.
    sh "$DOSSIER/installation/docker.sh" "$@" < /dev/null > "$TRAVAIL/remise.txt" 2>&1 \
      || avis "l'ancienne version ne redémarre pas : relancez sh $DOSSIER/installation/docker.sh"
  fi
  avis "ancienne version remise (${INSTALLEE:-inconnue})"
}

# ------------------------------------------------------------ 6. installation
if [ "$MODE" = ubuntu ]; then
  log "Installation de $PUBLIEE par installation/ubuntu.sh…"
  sh "$NOUVEAU/installation/ubuntu.sh" "$@" < /dev/null > "$TRAVAIL/installation.txt" 2>&1 && R=0 || R=$?
else
  # Nouveau code dans le dossier : docker/.env, docker-compose.override.yml et
  # docker-compose.bibliotheques.yml ne sont pas dans l'archive, ils restent.
  log "Nouveau code dans $DOSSIER, puis installation/docker.sh (image reconstruite, conteneur redémarré)…"
  if (cd "$NOUVEAU" && tar -cf - .) | tar -xf - -C "$DOSSIER" --no-same-owner; then
    sh "$DOSSIER/installation/docker.sh" "$@" < /dev/null > "$TRAVAIL/installation.txt" 2>&1 && R=0 || R=$?
  else
    printf '%s\n' "copie du nouveau code dans $DOSSIER impossible" > "$TRAVAIL/installation.txt"; R=1
  fi
fi
if [ "$R" = 0 ]; then
  ok "installation et bilan : INSTALLATION RÉUSSIE"
else
  tail -25 "$TRAVAIL/installation.txt" >&2
  remettre "$@"
  die "installation de $PUBLIEE en échec (voir ci-dessus) : ancienne version remise"
fi

# Fichiers de l'ancienne version qui n'existent plus dans la nouvelle
LISTE=$DOSSIER/.fichiers-installes
if [ -f "$LISTE" ]; then
  sort "$LISTE" | comm -23 - "$TRAVAIL/fichiers.txt" | while IFS= read -r f; do
    case "$f" in ""|/*|*..*|config.json|VERSION|docker/.env) continue ;; esac
    [ -f "$DOSSIER/$f" ] && rm -f "$DOSSIER/$f" && log "retiré (plus dans la version $PUBLIEE) : $f"
  done
else
  log "première mise à jour par ce script : la liste des fichiers installés commence maintenant"
fi
cp "$TRAVAIL/fichiers.txt" "$LISTE"
printf '%s\n' "$PUBLIEE" > "$DOSSIER/VERSION"
chmod 644 "$LISTE" "$DOSSIER/VERSION"

# Ubuntu : bilan final de la nouvelle version (service, outil, ffmpeg, droits).
# Docker : docker.sh vient de le faire.
if [ "$MODE" = ubuntu ]; then
  if sh "$DOSSIER/installation/ubuntu.sh" --verifier --dossier "$DOSSIER" --donnees "$DONNEES" --port "$PORT" \
       < /dev/null > "$TRAVAIL/bilan.txt" 2>&1; then
    ok "bilan : INSTALLATION RÉUSSIE"
  else
    tail -20 "$TRAVAIL/bilan.txt" >&2
    remettre "$@"
    die "bilan de $PUBLIEE en échec (voir ci-dessus) : ancienne version remise"
  fi
fi

ok "détecteur mis à jour : ${INSTALLEE:-inconnue} -> $PUBLIEE"
log "Sauvegarde de l'ancienne version : $SAUV"
log "À la prochaine analyse d'Emby, vérifiez le journal du jour et le .edl de l'enregistrement."
