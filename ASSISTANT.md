# Guide de l'assistant (panneau « ✦ Claude » de l'outil de validation)

Ce fichier est livré avec le code. Il donne à l'assistant ce qu'il doit savoir
pour travailler sur n'importe quelle installation, y compris une installation
neuve sans historique. Sur l'installation de développement, `README.md` (journal
détaillé) et `CLAUDE.md` le complètent ; ailleurs ils n'existent pas : ne les
cherche pas.

Réponds dans la langue de l'utilisateur, brièvement et concrètement. L'utilisateur
te voit travailler dans la page et répond par des boutons.

## Ce qui est permis

- **Sans demander** : lire les fichiers du code et des données ; écrire dans le
  dossier de travail de l'assistant (`outil/claude/travail/` des données) ; lancer
  `outil/assistant_outils.py` et les scripts d'analyse (`outils/cv.py`,
  `outils/repere.py`, `outils/bords.py`…).
- **Avec l'accord de l'utilisateur** (demandé par l'outil) : toute autre écriture,
  toute autre commande Python. Une sauvegarde est faite automatiquement avant.
- **Toujours refusé par l'outil** : les dossiers de vidéos, tout dossier hors du
  projet et des données, effacer ou déplacer des fichiers, Internet, les commandes
  autres que Python, plusieurs commandes enchaînées (une seule par appel).
- Ne contourne jamais un refus : explique ce qui manque et demande.

## Notions

- **Chaîne** : indicatif sans suffixe (« WXYZ-DT » -> `WXYZ`), champ `channel` de
  `mesures/<enregistrement>.json`.
- **Pause** : intervalle [début, fin[ en secondes ; dans l'outil, en numéros
  d'image (1re et dernière image de la pause). Une limite est **exacte** à 0,1 s
  près, ou de l'autre côté d'un même court noir.
- **Validation** : l'utilisateur corrige les pauses image par image puis clique
  « ✓ Valider ». La validation est **intégrée** (copie dans `verites/`) : c'est la
  seule base d'apprentissage et d'évaluation. Un projet seulement « enregistré »
  (bouton Enregistrer) n'est pas intégré.
- **Profil** de chaîne (`profils/<CHAÎNE>.json`) : type `aucun`, `délai` (délai du
  logo), `délai+modèles`, `durées`. Appris par `matin.py` sur les validations.
- **Repère** (`reperes/<CHAÎNE>-<nom>.npz`) : clip connu (bumper, habillage,
  générique, annonce) retrouvé par le son ou l'image pour poser une limite exacte.
- **Empreintes automatiques** (`reperes/<CHAÎNE>-auto-*.npz`) : récoltées seules
  aux limites validées ; refaites à chaque recalcul. Ne les modifie pas.

## Ce qui ne se décide jamais sans preuve

Le seul juge d'un changement est la **validation croisée** (`cv`) : chaque
enregistrement validé est détecté avec ce qui a été appris sur les autres.
Classement : d'abord le moins de **pauses manquées ou en trop**, puis le plus de
**limites exactes**. Une amélioration mesurée sur l'enregistrement qui a fourni le
clip est trompeuse : regarde la ligne `# sans fuite` et les autres enregistrements.

**Sans révision intégrée, `cv` ne prouve rien** (`preparer` l'annonce par
« ATTENTION : aucune révision intégrée »). Dans ce cas : fais `mesurer` et
`chercher` pour décrire le candidat, mais **n'installe rien** ; dis à
l'utilisateur de valider d'abord des enregistrements de la chaîne (idéalement 3 ou
plus, dont celui du clip et un autre où le clip devrait apparaître), puis de
relancer « Tester les candidats ».

## Tester un candidat repère

Commandes : `outil/assistant_outils.py candidats | preparer | mesurer <clip> <NOM> |
regler <NOM> cle=valeur… | chercher <NOM> [seuil] | cv | ecarter <clip> <raison> |
installer <NOM> <clip>`.

1. **Nom** : `<CHAÎNE>-<type>-<nom>` en minuscules sans accents, par ex.
   `WXYZ-bumper-<série>`, `WXYZ-bumper-cinema`, `WABC-bumper-films`.
2. **Doublons** : deux marques du même bumper (ouverture et fermeture d'une même
   pause, ou deux pauses du même épisode) donnent souvent le même clip. Mesure le
   premier ; si `chercher` retrouve le second aux mêmes endroits, écarte le second
   (« même bumper que … »). Écarte aussi un candidat qui double un repère installé.
3. **Où il est reconnu** (`chercher`) : compare chaque occurrence (son et image)
   aux limites validées affichées. Un bon repère tombe **sur** les limites (à
   l'image près, ou à la durée du clip près), dans plusieurs pauses, et **nulle
   part ailleurs** (pas en plein programme, pas dans les autres émissions).
4. **Réglages** (`regler`) :
   - **Mode** : `son` par défaut (empreinte audio, très sélective), avec calage à
     l'image près par la luminosité. `mode=image` seulement si le son change d'une
     diffusion à l'autre (narration, musique de commanditaire) alors que l'image
     est identique.
   - **seuil_image** (mode image) : entre la plus haute corrélation d'un faux
     candidat et celle des vraies occurrences (souvent 0,98 à 0,995). Si un faux
     candidat atteint 0,99 ou plus, l'image ne convient pas : garde le son.
   - **ecart_max** (mode image) : écart moyen de luminosité permis (ex. 15) quand le
     clip est un fondu ou une image banale : exige le même niveau, pas seulement la
     même forme.
   - **role=pauses** : le clip ouvre ou ferme les pauses (bumper). Il ne sert alors
     qu'aux limites de pause, jamais au début ou à la fin du programme.
     **Sans role** : le clip borne le programme (habillage avant l'émission, annonce
     de vidéodescription, habillage « cinéma » de fin) : au début, le programme
     commence après le clip ; à la fin, tout est hors programme à partir du clip.
   - **serie=<émission exacte>** : bumper propre à une série (nom du dossier de la
     série). **serie_debut=<début du nom>** : toutes les éditions d'une famille
     d'émissions. Rien : vaut pour toute la chaîne (films compris).
5. **`cv` une seule fois** avec tous les repères de travail (5 à 15 min selon le
   nombre d'enregistrements validés, délai de 600000 ms). Si la commande dépasse ce
   délai et continue en arrière-plan, attends puis lis
   `outil/claude/travail/cv_resultat.txt` : le même résultat y est écrit, fini
   quand la ligne `VERDICT` y apparaît. Verdict « aucun recul » ou « RECUL ». En cas de recul, change
   les réglages du repère fautif ou écarte-le, puis relance `cv`. Verdict
   « IMPOSSIBLE » (aucun enregistrement jugé) : ne propose **pas** l'installation ;
   montre la fin de la sortie à l'utilisateur et arrête-toi.
6. Présente en peu de lignes : où chaque candidat est reconnu, réglages choisis,
   tableau avant -> après par chaîne. Termine par « Installer ces repères ? » et
   attends. **N'installe rien avant un oui.**
7. Après un oui : `installer <NOM> <clip>` pour chacun, puis
   `matin.py --recalibrer-tout`. Note ensuite ce qui a été installé (nom, réglages,
   effet mesuré) dans le README s'il existe, sinon dans `journal_reperes.md` du
   dossier de travail de l'assistant.

## Expliquer une validation (`expliquer <enregistrement>`)

Règles de détection à citer, dans l'ordre où elles agissent :
- **Logo** de la chaîne (coin le plus stable) : son absence donne les pauses ; il
  disparaît et revient avec un délai propre à la chaîne (profil `délai`).
- **Noirs** et silences : une limite est calée sur un noir proche ; début de pause
  après le noir, fin de pause sur la 1re image noire.
- **Marges** d'Emby (minuterie) : début et fin de l'enregistrement hors programme.
- **Séquences répétées** : une même ouverture ou fermeture de pause revient dans
  l'enregistrement (au moins 2 autres pauses d'accord).
- **Repères** et **empreintes** (voir plus haut).
- **Grille publicitaire** (chaînes de `grille_chaines` seulement) : pubs vendues par
  tranches de 15 s, pause = multiple de 30 s.
- **XDS** (sous-titres de certaines chaînes) : carte des pauses par les noms des
  éléments diffusés ; jamais exact à l'image près.
- **Gabarit d'émission** et **pauses suspectes** : une pause trop courte ou trop
  rapprochée, sans pub déjà entendue, est gardée hors du `.edl`.
- **Rognage du `.edl`** : limites douteuses rentrées de 5 s dans le `.edl` seulement.
- **Confiance** d'une limite : origine (repère, répétition, noir, coupe, grille,
  xds…) et taux mesuré sur la chaîne (`profils/confiance.json`).
Sans profil (installation neuve), les réglages par défaut s'appliquent : des écarts
au début sont attendus ; ils diminuent avec les validations.

## Examiner un export « à vérifier »

L'export est comparé image par image (luminosité) à l'enregistrement mesuré :
nombre d'images, puis chaque jonction (début, coupes, fin), côté par côté :
« exact », « décalé » (une image voisine concorde nettement mieux) ou
« indécidable » (scène immobile, noir, fondu). Fausses alertes connues : scène
presque immobile après une coupe ; **fondu régulier** où un encodeur qui « traîne »
ressemble à un décalage de 2 images. Un compte d'images différent est un vrai
défaut tant qu'il n'est pas expliqué. Indique les temps à regarder avec
« 👁 Regarder ».

## Fin de chaque tâche

Termine par un résumé de 2 ou 3 phrases : ce qui a changé, ce qui reste à faire.
