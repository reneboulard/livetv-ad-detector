# apres_validation.py
#
# MODÈLE : ne le modifiez pas ici, copiez-le d'abord ; une mise à jour le remplace.
# TEMPLATE: do not edit it here, copy it first; an update replaces it.
#
# --- Français ----------------------------------------------------------
# Appelé à la fin de « ✓ Valider ». Si vous avez choisi de refaire la copie (sans pub ou
# à chapitres), il est appelé seulement quand elle est finie.
# Appelé de nouveau si vous validez encore le même enregistrement.
#
# Activer  : copier ce fichier dans le dossier « scripts » du détecteur, sous ce nom.
# Arrêter  : renommer ou retirer cette copie. Aucun redémarrage n'est nécessaire.
# Essayer  : dans le dossier du détecteur, avec son Python :
#            python scripts_usager.py essayer validation "<vidéo>"
# Journal  : tout ce qui est affiché par print() va au journal du détecteur.
# Limites  : arrêté après 30 minutes. Une erreur ne change rien au résultat du détecteur.
# ATTENTION : ce script a les mêmes droits que le détecteur, y compris celui d'effacer
#            des vidéos. Essayez d'abord sur des copies.
#
# --- English -----------------------------------------------------------
# Called at the end of « ✓ Validate ». If you chose to redo the copy (ad-free or
# chaptered), it is called only once that copy is finished.
# Called again if you validate the same recording again.
#
# Turn on  : copy this file into the detector's « scripts » folder, under this name.
# Turn off : rename or remove that copy. No restart is needed.
# Test     : in the detector's folder, with its Python:
#            python scripts_usager.py essayer validation "<video>"
# Log      : everything shown by print() goes to the detector's log.
# Limits   : stopped after 30 minutes. An error never changes the detector's result.
# WARNING  : this script has the same permissions as the detector, including deleting
#            videos. Try it on copies first.
#
# --- Paramètres / Parameters -------------------------------------------
# None si l'information n'existe pas / None when there is no such information.
#
#   infos["evenement"]  "validation"
#                       étape terminée / step that just ended
#   infos["resultat"]   "reussi"
#                       résultat de l'étape / result of the step
#   infos["nom"]        "Mon émission S01E02"
#                       nom de l'enregistrement, sans extension / recording name, without extension
#   infos["video"]      "E:\Series\...\Mon émission S01E02.ts"
#                       l'enregistrement / the recording
#   infos["emission"]   "Mon émission"
#                       émission ; « films » pour un film / show; « films » for a movie
#   infos["chaine"]     "WXYZ"
#                       indicatif de la chaîne / channel call sign
#   infos["canal"]      "2.1"
#                       numéro de la chaîne / channel number
#   infos["edl"]        "E:\...\Mon émission S01E02.edl"
#                       fichier .edl / the .edl file
#   infos["pauses"]     [[0.0, 100.0], [300.0, 400.0]]
#                       pauses validées, en secondes : début, fin / validated breaks, in seconds: start, end
#   infos["copie"]      "E:\...\Mon émission S01E02 - chapitres.mkv"
#                       copie sans pub ou à chapitres / ad-free or chaptered copy
#   infos["date"]       "2026-12-26T10:55:31"
#                       date et heure / date and time
#   infos["essai"]      False
#                       True pendant un essai (« essayer ») / True during a test (« essayer »)
#   infos["version"]    1
#                       version de ces informations / version of this information

import json
import sys

infos = json.load(sys.stdin)

print("Validation finie |", infos["resultat"], "|", infos["nom"],
      "| pauses validées :", len(infos["pauses"] or []))

# --- Idées / Ideas -----------------------------------------------------
# Retirez le « # » du début de chaque ligne de code pour l'activer.
# Remove the leading « # » of each code line to turn it on.

## Copier la vidéo, le .edl, le .nfo et les images de cet enregistrement,
## sans jamais écraser un fichier
## Copy the video, .edl, .nfo and images of this recording,
## never overwriting a file
# import glob, os, shutil
# destination = r"D:\Sauvegarde"
# base = glob.escape(os.path.splitext(infos["video"])[0])
# for fichier in glob.glob(base + "*"):
#     cible = os.path.join(destination, os.path.basename(fichier))
#     if fichier.lower().endswith((".ts", ".mkv", ".mp4", ".edl", ".nfo", ".jpg")) and not os.path.exists(cible):
#         shutil.copy2(fichier, cible)
#         print("Copié / copied:", cible)

## Appeler votre propre script (.bat, PowerShell, bash) : il reçoit le fichier en paramètre
## Call your own script (.bat, PowerShell, bash): it receives the file as a parameter
# import subprocess
# subprocess.run([r"C:\Mes scripts\mon_script.bat", infos["video"]], check=True)
## PowerShell : ["powershell.exe", "-ExecutionPolicy", "Bypass", "-File", r"C:\Mes scripts\mon_script.ps1", infos["video"]]
## Linux      : ["bash", "/opt/mes-scripts/mon_script.sh", infos["video"]]
