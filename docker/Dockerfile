# Détecteur de publicités : outil de validation, analyse des enregistrements, apprentissage.
# Construire depuis le dossier du projet :  docker build -f docker/Dockerfile -t detecteur .
# Debian 12 : Python 3.11 et ffmpeg 5.1, comme sur l'installation Windows d'origine.
FROM python:3.11-slim-bookworm

# ASSISTANT=1 ajoute le module de Claude (il faut ensuite une clé API ou un jeton d'abonnement, et
# DETECTEUR_ASSISTANT=oui ou DETECTEUR_CLAUDE_DETECTION=oui)
ARG ASSISTANT=0
# VAAPI=1 ajoute les pilotes VA-API (cartes AMD : mesa ; Intel : intel-media) pour le profil
# d'export « vaapi » ; il faut aussi donner /dev/dri au conteneur (docker-compose.yml). Pas essayé.
ARG VAAPI=0

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/tmp \
    TZ=America/Toronto \
    DETECTEUR_DONNEES=/donnees \
    DETECTEUR_SCRIPTS=/donnees/scripts \
    DETECTEUR_ENREGISTREMENTS=/enregistrements \
    DETECTEUR_BIBLIOTHEQUE=/bibliotheque \
    DETECTEUR_ARCHIVE=/donnees/archive \
    DETECTEUR_EMBY=/emby \
    DETECTEUR_FFMPEG=/usr/bin/ffmpeg \
    DETECTEUR_FFPROBE=/usr/bin/ffprobe \
    DETECTEUR_ECOUTE=0.0.0.0

# ffmpeg 5.1 : celui avec lequel les mesures ont été comparées à Windows (étape 8 :
# mêmes pauses détectées). Debian 12 ne reçoit que des correctifs dans cette série ;
# la construction échoue si une autre série arrivait (refaire alors la comparaison :
# outils/comparer_mesures.py).
ARG FFMPEG_SERIE=5.1
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg tini tzdata ca-certificates \
 && if [ "$VAAPI" = "1" ]; then apt-get install -y --no-install-recommends mesa-va-drivers intel-media-va-driver vainfo; fi \
 && rm -rf /var/lib/apt/lists/* \
 && ffmpeg -version | head -1 | grep -q "version ${FFMPEG_SERIE}\." \
 || { echo "ffmpeg n'est pas de la série ${FFMPEG_SERIE} : $(ffmpeg -version | head -1)"; exit 1; }

COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
 && if [ "$ASSISTANT" = "1" ]; then pip install --no-cache-dir claude-agent-sdk; fi

WORKDIR /app
COPY . /app

# Les données vivent dans le volume /donnees ; les enregistrements, la bibliothèque et les
# données d'Emby (lecture seule, facultatif) sont montés par docker-compose.
RUN mkdir -p /donnees && chmod 777 /donnees
VOLUME ["/donnees"]
EXPOSE 8765

# Le serveur répond (n'importe quel code HTTP) : il est vivant
HEALTHCHECK --interval=60s --timeout=5s --start-period=30s \
  CMD python -c "import socket; socket.create_connection(('127.0.0.1', 8765), 3).close()"

ENTRYPOINT ["tini", "--"]
CMD ["python", "docker/entree.py"]
