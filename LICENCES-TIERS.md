# Composants tiers

Le code du détecteur lui-même est dans le domaine public (fichier `LICENSE`,
*Unlicense*). Les composants ci-dessous gardent leur propre licence.

Le détecteur s'appuie sur les logiciels suivants. L'image Docker les contient ;
le code source du détecteur ne les contient pas.

| Composant | Rôle | Licence | Source |
|---|---|---|---|
| FFmpeg 5.1 (paquet Debian 12) | décodage, mesure, export | GPL v2 ou ultérieure (le paquet Debian est compilé avec des parties GPL, dont x264) | https://packages.debian.org/source/bookworm/ffmpeg |
| Python 3.11 (image `python:3.11-slim-bookworm`) | exécution | PSF License | https://www.python.org/ |
| Debian 12 (base de l'image) | système | licences libres des paquets Debian | https://www.debian.org/ |
| numpy 2.4.6 | calculs | BSD 3 clauses | https://numpy.org/ |
| Pillow 12.2.0 | planches d'images de l'aide de Claude à la détection | MIT-CMU | https://python-pillow.github.io/ |
| tini | processus principal du conteneur | MIT | https://github.com/krallin/tini |
| claude-agent-sdk (facultatif, `ASSISTANT=1`) | assistant Claude | régi par les conditions commerciales d'Anthropic ; clé API de l'utilisateur | https://code.claude.com/docs/en/agent-sdk/overview |

**Qui distribue l'image Docker distribue aussi FFmpeg** : la GPL demande alors de
rendre son code source accessible (le paquet source Debian ci-dessus) et de
garder cette mention. Ce tableau est un aide-mémoire, pas un avis juridique.

**Contenu à ne jamais distribuer** : les repères (`reperes/*.npz` et leurs
`.source.mp4`), les mesures, les validations et les bibliothèques de pubs. Ils
proviennent d'émissions des diffuseurs et sont propres à chaque installation.
Le code et l'image ne les contiennent pas ; chaque installation les apprend à
partir de ses propres enregistrements.
