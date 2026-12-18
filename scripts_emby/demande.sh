#!/bin/sh
# Côté Emby (Linux) : dépose une demande d'analyse dans la file du détecteur.
# Arguments du post-processeur d'Emby : "{path}" "{channelname}" "{channelnumber}"
# Adapter FILE au dossier « demandes » partagé avec le conteneur.
FILE="${DETECTEUR_DEMANDES:-/srv/detecteur/demandes}"

mkdir -p "$FILE"
nom="$(date +%Y%m%d-%H%M%S)-$$"
printf '%s\n%s\n%s\n' "$1" "$2" "$3" > "$FILE/$nom.tmp"
mv "$FILE/$nom.tmp" "$FILE/$nom.txt"
