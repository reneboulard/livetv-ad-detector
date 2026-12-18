#!/bin/sh
# Côté Emby (Linux ou conteneur emby/embyserver, qui a sh et wget de busybox) :
# demande l'analyse par l'API du détecteur (voir API.md). Pas de dossier partagé.
# Arguments du post-processeur d'Emby : "{path}" "{channelname}" "{channelnumber}"
#
#   DETECTEUR_URL            adresse de l'outil (défaut : http://detecteur:8765,
#                            nom du service dans le même docker-compose)
#   DETECTEUR_JETON_FICHIER  fichier qui contient le jeton (portée « analyser »),
#                            lisible par l'utilisateur d'Emby seulement
URL="${DETECTEUR_URL:-http://detecteur:8765}"
JETON="$(cat "${DETECTEUR_JETON_FICHIER:-/scripts/jeton}")"
echappe() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'; }
CORPS="{\"video\": \"$(echappe "$1")\", \"chaine\": \"$(echappe "$2")\", \"canal\": \"$(echappe "$3")\", \"source\": \"emby\"}"
if command -v wget >/dev/null 2>&1; then
  wget -q -O - --header "Authorization: Bearer $JETON" --header "Content-Type: application/json" \
       --post-data "$CORPS" "$URL/api/v1/analyser"
else
  curl -fsS -H "Authorization: Bearer $JETON" -H "Content-Type: application/json" \
       --data "$CORPS" "$URL/api/v1/analyser"
fi
