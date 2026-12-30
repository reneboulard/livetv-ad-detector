# Changements

Ce qui a changé depuis la dernière version officielle, en bref. La liste
complète de chaque version est dans ses notes sur GitHub (Releases).

## Depuis la dernière version (bab8281)

- Ajout : date de dernière utilisation de chaque repère (⚙ Gestion), avec « à désactiver ? » après 60 jours sans servir
- Ajout : bouton « Tester » des candidats (bumper, générique, identifiant), sans Claude
- Ajout : règle de validation par émission (bumpers et générique d'ouverture), demandée à « ✓ Valider »
- Ajout : aide de Claude à la détection pour les limites incertaines (facultative, désactivée par défaut)
- Ajout : ce que vos validations apportent, à « ✓ Valider » et par chaîne dans ⚙ Gestion (corrections à faire avec et sans elles)
- Ajout : ⚙ Gestion, enregistrements validés par émission et par date, avec le temps en erreur (minutes et %)
- Correction : la note donnée à « ✓ Valider » ignorait le bumper appris de l'émission et le délai du logo par défaut d'une chaîne neuve
- Ajout : scripts personnels (facultatif), votre propre script Python lancé après l'analyse, la validation ou l'export, avec trois modèles
- Guide : page « Scripts personnels »
- Guide : page « Exemples pas à pas » ; générique d'ouverture comme repère du début du programme
- Guide : versions d'essai (« Pre-release ») sur GitHub
- Guide : essai sur un Raspberry Pi 5 (4 cœurs, 4 Go) et ses réserves
- Guide : page « Connecter Claude » (abonnement ou clé API ; Ubuntu, Windows, Docker), coût mesuré avec une clé API
- Correction : « Tester les candidats » de l'assistant Claude échouait toujours (copie de travail incomplète)
- Correction : la page pouvait garder une ancienne version des scripts dans le navigateur
- Correction : la détection plantait quand une même chaîne arrivait à deux cadences (29,97 et 59,94 images/s, par exemple avec un tuner qui réencode)
- Correction : une analyse interrompue (Emby qui redémarre pendant son post-traitement, machine éteinte) est reprise par l'outil dans les 2 minutes, au lieu d'attendre le prochain enregistrement
- Correction : aucune pause détectée quand une émission voisine porte un nom qui commence par celui de l'émission (« Titre » et « Titre : la suite »), sur une chaîne qui diffuse seulement le nom des émissions
- Ajout : aide de Claude, début du programme cherché autour de l'heure prévue quand le détecteur ne le trouve pas, selon la marge d'Emby
- Ajout : aide de Claude dès le premier enregistrement d'une chaîne, sans exemple validé
- Ajout : aide de Claude, une pause sans vraie limite aux deux bouts est « suspecte », hors du `.edl`
- Ajout : fin du programme coupée dans le `.edl` seulement à partir de l'heure prévue, sauf si la limite est sûre, probable ou confirmée par Claude
- Ajout : marges d'Emby en gris sur la ligne de temps
- Ajout : Docker, jeton d'abonnement Claude et aide à la détection réglables dans `docker/.env`
- Correction : fenêtre « ✓ Valider » plus haute que l'écran, son contenu défile et ses boutons restent visibles
- Correction : Docker sous Windows (WSL), le script `demande.ps1` créé par l'installation visait un mauvais dossier
- Correction : installation sous Windows, message « Caractères non conformes dans le chemin d'accès » et dossier par défaut d'Emby pas trouvé quand Emby n'a encore rien enregistré
- Correction : début et fin habituels d'une émission faussés quand la marge d'enregistrement change
- Correction : images introuvables dans un enregistrement qui a perdu plus de 20 secondes (mauvaise réception), dans l'outil et pour l'aide de Claude
- Correction : un repère ne sert plus qu'aux vidéos de sa cadence (chaîne reçue à deux cadences) ; cadence affichée dans Gestion
- Changement : la copie à chapitres s'appelle « - chapitres.mkv » (réglage `chapitre_suffixe`), avec son propre `.edl`, pour la reconnaître dans Emby
- Correction : effacer une copie du détecteur laissait sa fiche `.nfo`
- Correction : chaîne dont la cadence change pendant la diffusion (24 et 29,97 ou 59,94 images/s) : temps faux dans le `.edl`, images introuvables dans l'outil et réparation lancée pour rien
- Correction : dernière pause prolongée jusqu'à la fin du fichier quand l'émission reprenait moins de 5 minutes avant la fin de l'enregistrement
- Changement : `.edl` avant la validation, les limites sûres et probables sont écrites telles quelles ; seules les limites douteuses sont raccourcies
- Correction : copie à chapitres refusée à tort (« chapitres mal placés ») quand l'image de l'enregistrement commence avant le son
- Correction : export ffmpeg et copie sans pub, son en avance dans le premier segment quand l'image de l'enregistrement commence avant le son et que le début du fichier est gardé
- Correction : affichage du guide (étapes numérotées qui repartaient à 1, blocs de code sortis de leur étape)
- Correction : Windows, des fenêtres s'ouvraient et se fermaient pendant l'analyse
- Correction : Windows, mise à jour refusée à tort (« l'outil travaille »)
- Guide : quoi faire quand cette mise à jour est refusée
