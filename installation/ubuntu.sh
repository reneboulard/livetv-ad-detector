#!/bin/sh
# Installation du détecteur de publicités sur Ubuntu (sans Docker).
#
# À lancer en root depuis le dossier du code décompressé :
#     sudo sh installation/ubuntu.sh [options]
#
# Relancer le script met le code à jour : config.json, données, environnement
# Python et mot de passe sont gardés.
#
# Options :
#   --dossier D        dossier du code               (défaut : /opt/detecteur)
#   --donnees D        dossier des données           (défaut : /var/lib/detecteur)
#   --utilisateur U    utilisateur du service        (défaut : emby, sinon detecteur)
#   --enregistrements D  enregistrements d'Emby      (défaut : celui d'Emby s'il existe)
#   --reseau           outil ouvert au réseau (0.0.0.0) ; sinon cette machine seulement
#   --port N           port de l'outil               (défaut : 8765)
#   --ffmpeg-systeme   ffmpeg d'Ubuntu au lieu de celui d'Emby
#   --assistant        installe aussi l'assistant Claude (claude-agent-sdk)
#   --sans-service     n'installe pas le service systemd
#   --essai            affiche ce qui serait fait, sans rien changer
#   --verifier         ne fait que le bilan d'une installation existante (rien n'est changé)
#   --desinstaller     retire le service et le code ; les données seulement après
#                      confirmation (Emby n'est jamais modifié)
#   --forcer           installe même si un autre détecteur semble déjà en place
#   --mettre-a-jour, --update  met à jour depuis GitHub (installation/mettre-a-jour.sh) :
#                      sudo sh /opt/detecteur/installation/ubuntu.sh --mettre-a-jour
#                      avec --check (vérifier seulement), --force, --version <étiquette>
#
# Code de sortie : 0 si le bilan final est bon, 1 sinon (mise à jour : voir
# mettre-a-jour.sh --help).
set -eu

DOSSIER=/opt/detecteur
DONNEES=/var/lib/detecteur
UTIL=
ENREG=
ECOUTE=127.0.0.1
PORT=8765
FFMPEG_SYSTEME=0
ASSISTANT=0
SERVICE=1
ESSAI=0
VERIFIER=0
DESINSTALLER=0
FORCER=0
MAJ=0
MAJ_ARGS=
NEUF=0     # installation neuve (pas de config.json) : analyse des enregistrements proposée à la fin

while [ $# -gt 0 ]; do
  case "$1" in
    --dossier) DOSSIER=$2; MAJ_ARGS="$MAJ_ARGS --dossier $2"; shift ;;
    --mettre-a-jour|--update) MAJ=1 ;;
    -c|--check) MAJ_ARGS="$MAJ_ARGS --check" ;;
    -f|--force) MAJ_ARGS="$MAJ_ARGS --force" ;;
    --version) MAJ_ARGS="$MAJ_ARGS --version $2"; shift ;;
    --donnees) DONNEES=$2; shift ;;
    --utilisateur) UTIL=$2; shift ;;
    --enregistrements) ENREG=$2; shift ;;
    --reseau) ECOUTE=0.0.0.0 ;;
    --port) PORT=$2; shift ;;
    --ffmpeg-systeme) FFMPEG_SYSTEME=1 ;;
    --assistant) ASSISTANT=1 ;;
    --sans-service) SERVICE=0 ;;
    --essai) ESSAI=1 ;;
    --verifier) VERIFIER=1 ;;
    --desinstaller) DESINSTALLER=1 ;;
    --forcer) FORCER=1 ;;
    -h|--help) sed -n '2,/^set /p' "$0" | sed '$d'; exit 0 ;;
    *) printf '%s\n' "Option inconnue : $1 (--help)"; exit 2 ;;
  esac
  shift
done
# Mise à jour : confiée à mettre-a-jour.sh (il installe ensuite la nouvelle
# version en relançant le ubuntu.sh de celle-ci).
if [ "$MAJ" = 1 ]; then
  # shellcheck disable=SC2086 # options simples, sans espaces (dossier compris)
  exec sh "$(dirname "$0")/mettre-a-jour.sh" $MAJ_ARGS
fi
[ -z "$MAJ_ARGS" ] || [ "$MAJ_ARGS" = " --dossier $DOSSIER" ] \
  || { printf '%s\n' "--check, --force et --version vont avec --mettre-a-jour (--help)"; exit 2; }

etape() { echo; printf '%s\n' "== $*"; }
ok() { printf '%s\n' "   ok : $*"; }
avis() { printf '%s\n' "   ATTENTION : $*"; }
arret() { printf '%s\n' "   ARRÊT : $*"; exit 1; }
faire() { if [ "$ESSAI" = 1 ]; then printf '%s\n' "   (essai) $*"; else "$@"; fi; }

# Bilan : refait toutes les vérifications sur l'installation en place.
bilan() {
  etape "Bilan"
  B_ERR=0
  UNITE=/etc/systemd/system/detecteur.service
  WEB=
  if [ -f "$UNITE" ] && [ -d /run/systemd/system ]; then
    if [ "$(systemctl is-enabled detecteur 2>/dev/null)" = enabled ]; then ok "service activé au démarrage"
    else printf '%s\n' "   ERREUR : service non activé au démarrage (systemctl enable detecteur)"; B_ERR=1; fi
    if [ "$(systemctl is-active detecteur 2>/dev/null)" = active ]; then ok "service actif"
    else
      printf '%s\n' "   ERREUR : service arrêté ($(systemctl is-active detecteur 2>/dev/null)) ; dernières lignes :"
      journalctl -u detecteur -n 10 --no-pager 2>/dev/null | sed 's/^/     /'
      B_ERR=1; WEB=--sans-web
    fi
  else
    avis "pas de service systemd : l'outil web n'est pas vérifié"; WEB=--sans-web
  fi
  if [ -x "$DOSSIER/.venv/bin/python" ] && [ -f "$DOSSIER/installation/verifier.py" ]; then
    U=$(sed -n 's/^User=//p' "$UNITE" 2>/dev/null | head -1)
    [ -n "$U" ] || U=${UTIL:-emby}
    id "$U" >/dev/null 2>&1 || U=root
    ( cd "$DOSSIER" && runuser -u "$U" -- env HOME="$DONNEES" "$DOSSIER/.venv/bin/python" -W ignore         installation/verifier.py $WEB ) || B_ERR=1
  else
    printf '%s\n' "   ERREUR : installation absente ou incomplète dans $DOSSIER"; B_ERR=1
  fi
  echo
  if [ "$B_ERR" = 0 ]; then printf '%s\n' "   INSTALLATION RÉUSSIE"; else printf '%s\n' "   INSTALLATION À CORRIGER : voir les lignes ERREUR ci-dessus"; fi
  return $B_ERR
}

if [ "$VERIFIER" = 1 ]; then
  [ "$(id -u)" = 0 ] || arret "lancez le bilan avec sudo"
  B=0; bilan || B=$?
  exit $B
fi

# ---------------------------------------------------------------- désinstallation
if [ "$DESINSTALLER" = 1 ]; then
  etape "Désinstallation ($DOSSIER)"
  [ "$(id -u)" = 0 ] || [ "$ESSAI" = 1 ] || arret "lancez la désinstallation avec sudo"
  if [ -d "$DOSSIER" ] && [ ! -f "$DOSSIER/postprocess.py" ]; then
    arret "$DOSSIER ne contient pas le détecteur : rien n'est effacé"
  fi
  UNITE=/etc/systemd/system/detecteur.service
  if [ -f "$UNITE" ] && ! grep -q "^WorkingDirectory=$DOSSIER\$" "$UNITE"; then
    avis "le service detecteur lance $(sed -n 's/^WorkingDirectory=//p' "$UNITE") , pas $DOSSIER : gardé"
  elif [ -f "$UNITE" ]; then
    faire systemctl disable --now detecteur 2>/dev/null || true
    faire rm -f "$UNITE"
    faire systemctl daemon-reload
    ok "service detecteur arrêté et retiré"
  else
    ok "aucun service detecteur"
  fi
  # Scripts de l'utilisateur (dossier « scripts », à côté du code) : mis à l'abri
  # dans les données, où ils ne sont plus exécutés. Copie impossible : on s'arrête.
  GARDES=""
  if [ -d "$DOSSIER/scripts" ] && [ -n "$(ls -A "$DOSSIER/scripts" 2>/dev/null)" ]; then
    GARDES="$DONNEES/scripts-sauvegardes-$(date +%Y%m%d-%H%M%S)"
    if [ "$ESSAI" = 0 ]; then
      { mkdir -p "$DONNEES" && cp -Rp "$DOSSIER/scripts" "$GARDES" && diff -r "$DOSSIER/scripts" "$GARDES" >/dev/null; } \
        || arret "vos scripts n'ont pas pu être copiés dans $GARDES : le code n'est pas effacé"
    fi
    ok "vos scripts sont gardés dans $GARDES (plus exécutés)"
  fi
  if [ -d "$DOSSIER" ]; then faire rm -rf "$DOSSIER"; ok "code retiré : $DOSSIER"
  else ok "aucun code dans $DOSSIER"; fi
  if [ -d "$DONNEES" ]; then
    N=$(find "$DONNEES" -type f 2>/dev/null | wc -l)
    printf '%s\n' "   Données : $DONNEES ($N fichiers : mesures, validations, profils, mot de passe…)"
    [ -z "$GARDES" ] || printf '%s\n' "   Vos scripts gardés sont dans ce dossier : copiez-les ailleurs avant d'effacer les données."
    R=n
    if [ -t 0 ] && [ "$ESSAI" = 0 ]; then
      printf '   Les effacer aussi ? Elles ne pourront pas être récupérées [o/N] '; read -r R
    fi
    case "$R" in
      [oOyY]*) rm -rf "$DONNEES"; ok "données effacées : $DONNEES" ;;
      *) ok "données gardées : $DONNEES (une réinstallation les reprendra)" ;;
    esac
  fi
  echo
  printf '%s\n' "   Dans Emby (Télé en direct > Post-traitement), retirez le programme du détecteur" \
    "   s'il y est encore : ce script ne modifie jamais Emby." \
    "   Les .edl déjà écrits à côté des vidéos restent (Emby s'en sert)."
  exit 0
fi

SOURCE=$(cd "$(dirname "$0")/.." && pwd)
EMBY_APP=/opt/emby-server
EMBY_DATA=/var/lib/emby

# ---------------------------------------------------------------- 1. système
etape "1. Système"
[ "$(id -u)" = 0 ] || arret "lancez le script avec sudo"
[ -f "$SOURCE/postprocess.py" ] && [ -f "$SOURCE/requirements.txt" ] \
  || arret "code introuvable dans $SOURCE (lancez le script depuis le dossier décompressé)"
if [ -r /etc/os-release ]; then
  . /etc/os-release
  [ "${ID:-}" = ubuntu ] || avis "système « ${PRETTY_NAME:-?} » : script prévu pour Ubuntu, on continue"
  ok "${PRETTY_NAME:-?}"
fi
[ "$SOURCE" = "$DOSSIER" ] && arret "décompressez le code ailleurs que dans $DOSSIER"

# Un autre détecteur déjà en place (pas une mise à jour de $DOSSIER) : processus du
# détecteur ailleurs, conteneur « detecteur », ou port de l'outil déjà pris.
AUTRES=$(pgrep -af 'python.*(serveur|postprocess|measure|detect)\.py' 2>/dev/null | grep -v -- "$DOSSIER/" || true)
command -v docker >/dev/null 2>&1 && docker ps --format '{{.Names}}' 2>/dev/null | grep -qx detecteur \
  && AUTRES="$AUTRES
conteneur Docker « detecteur » en marche"
P=$(ss -ltnpH "sport = :$PORT" 2>/dev/null | head -1)
if [ -n "$P" ]; then
  PID=$(printf '%s' "$P" | sed -n 's/.*pid=\([0-9]*\).*/\1/p')
  CMD=$(tr '\0' ' ' < /proc/${PID:-0}/cmdline 2>/dev/null || true)
  case "$CMD" in *"$DOSSIER/"*) ;; *) AUTRES="$AUTRES
port $PORT déjà utilisé par : ${CMD:-$P}" ;; esac
fi
AUTRES=$(printf '%s\n' "$AUTRES" | sed '/^$/d')
if [ -n "$AUTRES" ]; then
  printf '%s\n' "$AUTRES" | while read -r l; do avis "$l"; done
  [ "$FORCER" = 1 ] || arret "un détecteur (ou un autre programme) semble déjà en place sur cette machine. Vérifiez que c'est bien la machine voulue ; pour installer quand même : --forcer (et --port N si le port est pris), ou désinstallez l'autre d'abord"
  avis "installation forcée (--forcer)"
else
  ok "aucun autre détecteur en marche sur cette machine"
fi

# ---------------------------------------------------------------- 2. Python
etape "2. Python 3.11 ou plus"
chercher_python() {
  PY=
  for v in python3.13 python3.12 python3.11 python3; do
    if command -v $v >/dev/null 2>&1 && $v -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
      PY=$(command -v $v); return
    fi
  done
}
chercher_python
if [ -z "$PY" ]; then
  # Python d'Ubuntu (3.12 sur 24.04) ; sur 22.04 il est en 3.10 : python3.11 à côté
  printf '%s\n' "   Aucun Python 3.11+ : installation"
  faire apt-get update -qq
  faire apt-get install -y -qq python3 python3-venv
  chercher_python
  if [ -z "$PY" ]; then
    faire apt-get install -y -qq python3.11 python3.11-venv
    PY=/usr/bin/python3.11
  fi
fi
VER=$($PY -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")' 2>/dev/null || echo 3.11)
if ! $PY -c 'import ensurepip, venv' >/dev/null 2>&1; then
  faire apt-get install -y "python$VER-venv"
fi
ok "$PY ($VER)"

# ---------------------------------------------------------------- 3. Emby, utilisateur
etape "3. Emby et utilisateur du service"
if [ -x "$EMBY_APP/bin/ffmpeg" ]; then ok "Emby Server trouvé ($EMBY_APP)"; else avis "Emby Server absent de $EMBY_APP"; fi
if [ -z "$UTIL" ]; then
  if id emby >/dev/null 2>&1; then UTIL=emby; else UTIL=detecteur; fi
fi
if ! id "$UTIL" >/dev/null 2>&1; then
  faire useradd --system --home-dir "$DONNEES" --shell /usr/sbin/nologin "$UTIL"
fi
ok "utilisateur $UTIL"

# ---------------------------------------------------------------- 4. code
etape "4. Code dans $DOSSIER"
faire mkdir -p "$DOSSIER/bin"
# Tout le code, sauf ce qui appartient à cette installation
faire sh -c "cd '$SOURCE' && tar -cf - --exclude=./config.json --exclude=./.venv --exclude=./bin \
  --exclude='*/__pycache__' --exclude='*.bak*' . | tar -xf - -C '$DOSSIER' --no-same-owner"
faire chown -R root:root "$DOSSIER"
faire chmod -R a+rX,go-w "$DOSSIER"
ok "code copié (appartient à root : le service ne peut pas le modifier)"

# ---------------------------------------------------------------- 5. ffmpeg
etape "5. ffmpeg"
if [ "$FFMPEG_SYSTEME" = 0 ] && [ -x "$EMBY_APP/bin/emby-ffmpeg" ]; then
  # Celui d'Emby (série 5.1, comme sous Windows : mêmes mesures). Il lui faut
  # ses bibliothèques : on reprend le lanceur d'Emby pour ffmpeg et ffprobe.
  for prog in ffmpeg ffprobe; do
    faire sh -c "sed 's#bin/ffmpeg \"\\\$@\"#bin/$prog \"\\\$@\"#' '$EMBY_APP/bin/emby-ffmpeg' > '$DOSSIER/bin/$prog'"
    faire chmod 755 "$DOSSIER/bin/$prog"
  done
  FFMPEG=$DOSSIER/bin/ffmpeg; FFPROBE=$DOSSIER/bin/ffprobe
else
  [ "$FFMPEG_SYSTEME" = 1 ] || avis "ffmpeg d'Emby introuvable : ffmpeg d'Ubuntu (mesures un peu différentes d'une installation avec Emby)"
  command -v ffmpeg >/dev/null 2>&1 || faire apt-get install -y ffmpeg
  FFMPEG=$(command -v ffmpeg || echo /usr/bin/ffmpeg); FFPROBE=$(command -v ffprobe || echo /usr/bin/ffprobe)
fi
if [ "$ESSAI" = 0 ]; then
  "$FFMPEG" -hide_banner -version 2>/dev/null | head -1 | sed 's/^/   ok : /' || arret "$FFMPEG ne démarre pas"
  "$FFPROBE" -hide_banner -version >/dev/null 2>&1 || arret "$FFPROBE ne démarre pas"
fi

# ---------------------------------------------------------------- 6. Python
etape "6. Environnement Python ($DOSSIER/.venv)"
[ -x "$DOSSIER/.venv/bin/python" ] || faire "$PY" -m venv "$DOSSIER/.venv"
faire "$DOSSIER/.venv/bin/pip" install -q --upgrade pip
faire "$DOSSIER/.venv/bin/pip" install -q -r "$DOSSIER/requirements.txt"
[ "$ASSISTANT" = 1 ] && faire "$DOSSIER/.venv/bin/pip" install -q claude-agent-sdk
faire chmod -R a+rX "$DOSSIER/.venv"
ok "numpy $( [ "$ESSAI" = 1 ] || "$DOSSIER/.venv/bin/python" -c 'import numpy; print(numpy.__version__)')"

# ---------------------------------------------------------------- 7. données et réglages
etape "7. Données ($DONNEES) et config.json"
faire mkdir -p "$DONNEES/exports"
faire chown -R "$UTIL:" "$DONNEES"
# Dossier des enregistrements : donné par --enregistrements, sinon déduit des
# minuteries d'Emby (dossier au-dessus de l'émission et de « Season N » de
# chaque fichier enregistré), sinon le dossier par défaut d'Emby.
if [ -z "$ENREG" ] && [ -x "$DOSSIER/.venv/bin/python" ] && [ -d "$EMBY_DATA" ]; then
  ENREG=$(DETECTEUR_EMBY="$EMBY_DATA" DETECTEUR_DONNEES="$DONNEES" \
    "$DOSSIER/.venv/bin/python" -c 'import os, sys
sys.path[:0] = [sys.argv[1], os.path.join(sys.argv[1], "outil")]
import bibliotheques
d = [x for x in bibliotheques._minuteries() if os.path.isdir(x)]
c = os.path.commonpath(d) if d else ""
print(max(d, key=os.path.getmtime) if c == "/" else c)' "$DOSSIER" 2>/dev/null)
  [ -n "$ENREG" ] && ok "Emby enregistre dans : $ENREG (d'après ses minuteries)"
fi
if [ -z "$ENREG" ] && [ -d "$EMBY_DATA/data/livetv/recordings" ]; then
  ENREG=$EMBY_DATA/data/livetv/recordings
fi
[ -n "$ENREG" ] && ok "enregistrements : $ENREG" \
  || avis "dossier des enregistrements inconnu : à mettre dans config.json (« enregistrements »)"
if [ -f "$DOSSIER/config.json" ]; then
  ok "config.json existant gardé"
  # mise à jour : clé « enregistrements » ajoutée si elle manque (rien d'autre ne change)
  if [ -n "$ENREG" ] && ! grep -q '"enregistrements"' "$DOSSIER/config.json"; then
    faire cp -p "$DOSSIER/config.json" "$DOSSIER/config.json.bak-$(date +%Y-%m-%d)-avant-enregistrements"
    faire "$DOSSIER/.venv/bin/python" -c 'import json, sys
p, v = sys.argv[1], sys.argv[2]
c = json.load(open(p, encoding="utf-8-sig"))
c = {"enregistrements": v, **c}
json.dump(c, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)' "$DOSSIER/config.json" "$ENREG"
    ok "config.json : « enregistrements » ajouté ($ENREG)"
  fi
else
  NEUF=1
  EMBY_CLE=
  [ -d "$EMBY_DATA" ] && EMBY_CLE="\"emby\": \"$EMBY_DATA\","
  ENREG_CLE=
  [ -n "$ENREG" ] && ENREG_CLE="\"enregistrements\": \"$ENREG\","
  CONTENU="{
  $ENREG_CLE
  $EMBY_CLE
  \"bibliotheque\": \"$DONNEES/exports\",
  \"archive\": \"$DONNEES/archive\",
  \"donnees\": \"$DONNEES\",
  \"ffmpeg\": \"$FFMPEG\",
  \"ffprobe\": \"$FFPROBE\",
  \"ecoute\": \"$ECOUTE\",
  \"port\": $PORT,
  \"assistant\": $( [ "$ASSISTANT" = 1 ] && echo true || echo false )
}"
  if [ "$ESSAI" = 1 ]; then printf '%s\n' "$CONTENU" | sed 's/^/   (essai) /'
  else printf '%s\n' "$CONTENU" | grep -v '^  $' > "$DOSSIER/config.json"; chmod 644 "$DOSSIER/config.json"; fi
  ok "config.json écrit"
fi

# Carte graphique (VA-API) : l'utilisateur doit pouvoir ouvrir /dev/dri
if [ -d /dev/dri ]; then
  for g in render video; do
    getent group $g >/dev/null && faire usermod -aG $g "$UTIL"
  done
  ok "$UTIL ajouté aux groupes render et video (encodage par la carte graphique)"
fi

# ---------------------------------------------------------------- 8. vérification
etape "8. Vérification sous l'utilisateur $UTIL"
if [ "$ESSAI" = 0 ]; then
  cd "$DOSSIER"
  runuser -u "$UTIL" -- env HOME="$DONNEES" "$DOSSIER/.venv/bin/python" -W ignore -c \
    "import reglages, detect, matin, measure, postprocess, coupure; print('   ok : modules ; ffmpeg', reglages.ffmpeg(), '; données', reglages.donnees())" \
    || arret "les modules ne se chargent pas sous $UTIL"
  for d in "$ENREG" "$DONNEES"; do
    [ -n "$d" ] || continue
    if runuser -u "$UTIL" -- sh -c "touch '$d/.essai-ecriture' && rm '$d/.essai-ecriture'" 2>/dev/null; then
      ok "$UTIL peut écrire dans $d"
    else
      avis "$UTIL ne peut pas écrire dans $d (le .edl est écrit à côté de la vidéo)"
    fi
  done
fi

# ---------------------------------------------------------------- 9. service
etape "9. Service systemd « detecteur »"
if [ "$SERVICE" = 0 ]; then
  printf '%s\n' "   sauté (--sans-service)"
elif ! [ -d /run/systemd/system ]; then
  avis "systemd absent : lancez l'outil à la main ($DOSSIER/.venv/bin/python outil/serveur.py)"
else
  UNITE="[Unit]
Description=Détecteur de publicités : outil web (port $PORT)
After=network-online.target
Wants=network-online.target
ConditionPathExists=$DONNEES/acces.json

[Service]
User=$UTIL
WorkingDirectory=$DOSSIER
Environment=PYTHONUNBUFFERED=1 PYTHONWARNINGS=ignore HOME=$DONNEES
EnvironmentFile=-/etc/detecteur.env
ExecStart=$DOSSIER/.venv/bin/python outil/serveur.py
Restart=on-failure
RestartSec=10
Nice=5

[Install]
WantedBy=multi-user.target"
  if [ "$ESSAI" = 1 ]; then printf '%s\n' "   (essai) /etc/systemd/system/detecteur.service"
  else printf '%s\n' "$UNITE" > /etc/systemd/system/detecteur.service; systemctl daemon-reload; systemctl enable -q detecteur; fi
  ok "service installé"
fi

# ---------------------------------------------------------------- 10. mot de passe
etape "10. Mot de passe de l'outil"
if [ -f "$DONNEES/acces.json" ]; then
  ok "déjà défini"
elif [ "$ESSAI" = 0 ] && [ -t 0 ]; then
  printf "   Nom d'utilisateur pour l'outil : "; read -r NOM
  (cd "$DOSSIER" && runuser -u "$UTIL" -- env HOME="$DONNEES" .venv/bin/python outil/acces.py definir "${NOM:-admin}")
else
  printf '%s\n' "   À faire : cd $DOSSIER && sudo -u $UTIL env HOME=$DONNEES .venv/bin/python outil/acces.py definir <nom>"
fi
if [ "$ESSAI" = 0 ] && [ "$SERVICE" = 1 ] && [ -d /run/systemd/system ] && [ -f "$DONNEES/acces.json" ]; then
  systemctl restart detecteur; sleep 3
  ok "service : $(systemctl is-active detecteur)"
fi

# ---------------------------------------------------------------- fin
etape "Terminé"
HOTE=localhost; [ "$ECOUTE" = 0.0.0.0 ] && HOTE=$(hostname -I 2>/dev/null | awk '{print $1}')
printf '%s\n' "   Outil : http://$HOTE:$PORT"
printf '%s\n' "   Réglages : $DOSSIER/config.json (sudo, puis systemctl restart detecteur) ;"
printf '%s\n' "              ceux écrits par l'outil : $DONNEES/reglages-outil.json"
printf '%s\n' "   Dans Emby, Télé en direct > Post-traitement (deux champs séparés) :"
printf '%s\n' "     Application : $DOSSIER/.venv/bin/python"
printf '%s\n' "     Arguments   : $DOSSIER/postprocess.py \"{path}\" \"{channelname}\" \"{channelnumber}\""
printf '%s\n' "   (ou : ⚙ Gestion > Configuration avec Emby, dans l'outil)"
printf '%s\n' "   Revérifier plus tard : sudo sh $DOSSIER/installation/ubuntu.sh --verifier"
printf '%s\n' "   Mise à jour depuis GitHub : sudo sh $DOSSIER/installation/ubuntu.sh --mettre-a-jour (--check pour seulement vérifier)"

if [ "$ESSAI" = 0 ]; then
  B=0; bilan || B=$?
  # Installation neuve réussie : analyse proposée des enregistrements d'Emby déjà
  # sur le disque (analyser_existants.py, sous l'utilisateur du service ; la
  # question est posée par lui).
  if [ "$B" = 0 ] && [ "$NEUF" = 1 ] && [ -t 0 ]; then
    etape "Enregistrements déjà sur le disque"
    (cd "$DOSSIER" && runuser -u "$UTIL" -- env HOME="$DONNEES" "$DOSSIER/.venv/bin/python" -W ignore \
      analyser_existants.py) || avis "analyse des enregistrements existants : échec (installation non touchée)"
  fi
  exit $B
fi
