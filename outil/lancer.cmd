@echo off
rem Outil de validation des pauses : ouvre http://localhost:8765 dans le navigateur.
rem Fermer cette fenetre arrete l'outil.
title Outil de validation des pauses
cd /d "%~dp0"
"C:\Program Files\Python311\python.exe" serveur.py
pause
