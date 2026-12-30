# apres_analyse.py
#
# MODÈLE : ne le modifiez pas ici, copiez-le d'abord ; une mise à jour le remplace.
# TEMPLATE: do not edit it here, copy it first; an update replaces it.
#
# --- Français ----------------------------------------------------------
# Appelé à la fin de l'analyse d'un enregistrement, quand le .edl et la copie
# automatique (s'il y en a une) sont prêts. Appelé aussi quand l'analyse a échoué :
# regardez infos["resultat"].
#
# Activer  : copier ce fichier dans le dossier « scripts » du détecteur, sous ce nom.
# Arrêter  : renommer ou retirer cette copie. Aucun redémarrage n'est nécessaire.
# Essayer  : dans le dossier du détecteur, avec son Python :
#            python scripts_usager.py essayer analyse "<vidéo>"
# Journal  : tout ce qui est affiché par print() va au journal du détecteur.
# Limites  : arrêté après 30 minutes. Une erreur ne change rien au résultat du détecteur.
# ATTENTION : ce script a les mêmes droits que le détecteur, y compris celui d'effacer
#            des vidéos. Essayez d'abord sur des copies.
#
# --- English -----------------------------------------------------------
# Called at the end of a recording's analysis, once the .edl and the automatic copy
# (if any) are ready. Also called when the analysis failed: check
# infos["resultat"].
#
# Turn on  : copy this file into the detector's « scripts » folder, under this name.
# Turn off : rename or remove that copy. No restart is needed.
# Test     : in the detector's folder, with its Python:
#            python scripts_usager.py essayer analyse "<video>"
# Log      : everything shown by print() goes to the detector's log.
# Limits   : stopped after 30 minutes. An error never changes the detector's result.
# WARNING  : this script has the same permissions as the detector, including deleting
#            videos. Try it on copies first.
#
# --- Paramètres / Parameters -------------------------------------------
# None si l'information n'existe pas / None when there is no such information.
#
#   infos["evenement"]  "analyse"
#                       étape terminée / step that just ended
#   infos["resultat"]   "reussi" / "echec"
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
#                       pauses du .edl, en secondes : début, fin / breaks of the .edl, in seconds: start, end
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

print("Analyse finie |", infos["resultat"], "|", infos["nom"],
      "| pauses dans le .edl :", len(infos["pauses"] or []))

# --- Idées / Ideas -----------------------------------------------------
# Retirez le « # » du début de chaque ligne de code pour l'activer.
# Remove the leading « # » of each code line to turn it on.

## Copier le .edl dans un autre dossier
## Copy the .edl to another folder
# import shutil
# if infos["edl"]:
#     shutil.copy2(infos["edl"], r"D:\Sauvegarde")

## Garder la liste des analyses en échec
## Keep a list of the failed analyses
# if infos["resultat"] == "echec":
#     with open(r"D:\Sauvegarde\echecs.txt", "a", encoding="utf-8") as f:
#         f.write(f'{infos["date"]} {infos["nom"]}\n')

## Appeler votre propre script (.bat, PowerShell, bash) : il reçoit le fichier en paramètre
## Call your own script (.bat, PowerShell, bash): it receives the file as a parameter
# import subprocess
# subprocess.run([r"C:\Mes scripts\mon_script.bat", infos["video"]], check=True)
## PowerShell : ["powershell.exe", "-ExecutionPolicy", "Bypass", "-File", r"C:\Mes scripts\mon_script.ps1", infos["video"]]
## Linux      : ["bash", "/opt/mes-scripts/mon_script.sh", infos["video"]]
