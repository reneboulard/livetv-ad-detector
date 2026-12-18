# Côté Emby (Windows) : dépose une demande d'analyse dans la file du détecteur.
# Arguments du post-processeur d'Emby :
#   -File "C:\chemin\demande.ps1" "{path}" "{channelname}" "{channelnumber}"
# Adapter $File au dossier « demandes » partagé avec le conteneur.
param([string]$Video, [string]$Chaine = "", [string]$Canal = "")

$File = "C:\detecteur\demandes"

New-Item -ItemType Directory -Force $File | Out-Null
$nom = "{0:yyyyMMdd-HHmmss}-{1}" -f (Get-Date), [guid]::NewGuid().ToString("N").Substring(0, 6)
$tmp = Join-Path $File "$nom.tmp"
[System.IO.File]::WriteAllLines($tmp, @($Video, $Chaine, $Canal), [System.Text.UTF8Encoding]::new($false))
Move-Item -LiteralPath $tmp -Destination (Join-Path $File "$nom.txt")
