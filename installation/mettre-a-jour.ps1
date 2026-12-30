<#
mettre-a-jour.ps1 : met à jour le détecteur (installation Windows sans Docker)
depuis les versions publiées sur GitHub. Lancé à la main, dans PowerShell en
administrateur, avec le compte qui a fait l'installation :

    powershell -ExecutionPolicy Bypass -File "C:\Program Files\Detecteur\installation\mettre-a-jour.ps1" [options]

  1. Demande à GitHub la dernière version publiée, la compare à la version
     installée (fichier VERSION du dossier du code).
  2. Télécharge l'archive, SHA256SUMS, sa signature et la clé publique ;
     vérifie que la clé est bien celle de l'auteur (empreinte inscrite dans
     ce script), la signature (ssh-keygen d'OpenSSH), puis la somme.
  3. S'arrête sans rien changer si un traitement tourne (analyse, coupure,
     recalcul, export ou réparation dans l'outil) ou si Emby enregistre.
  4. Sauvegarde le code en place, relance installation\windows.ps1 de la
     nouvelle version avec les mêmes options que l'installation d'origine
     (relues dans config.json et la tâche planifiée), retire les fichiers qui
     n'existent plus dans la nouvelle version.
  5. Si l'installation ou son bilan échoue : remet l'ancienne version.

Options :
  -Check          affiche l'état, ne change rien ; code 2 si une mise à jour existe
  -Force          réinstalle même si la version installée est à jour
  -Version TAG    installe cette version (ex. v2026.12.18-0c6d234) plutôt que la dernière
  -Dossier D      dossier du code (défaut : C:\Program Files\Detecteur)

Variable d'environnement (facultative) : GITHUB_TOKEN, si la limite d'appels
anonymes de GitHub est atteinte.

Ce que la mise à jour garde : config.json, les données (validations, profils,
repères, mot de passe), l'environnement Python et la tâche planifiée.
Sauvegardes du code : <données>\sauvegardes-code (les 5 dernières).
Journal : <données>\journaux\mise-a-jour.log

Codes de sortie :
  0  à jour, ou mise à jour faite
  1  erreur (rien n'est changé, ou l'ancienne version a été remise)
  2  mise à jour disponible (-Check seulement)
  3  traitement en cours : réessayer plus tard (rien n'est changé)
#>
[CmdletBinding()]
param(
    [switch]$Check,
    [switch]$Force,
    [string]$Version = '',
    [string]$Dossier = (Join-Path $env:ProgramFiles 'Detecteur')
)
$ErrorActionPreference = 'Continue'
$Depot = 'reneboulard/livetv-ad-detector'
# Empreinte de la clé qui signe les versions. Elle vient de l'installation
# d'origine (vérifiée à la main), jamais du téléchargement.
$Empreinte = 'SHA256:rhgwt8UI4Xj83+UG369HpQ9W3UObdE/GkSspKmiuu3A'
$Api = "https://api.github.com/repos/$Depot/releases"
$Telechargement = "https://github.com/$Depot/releases/download"
# Pour les essais seulement (dépôt et clé d'essai) ; jamais en usage normal.
if ($env:DETECTEUR_MAJ_ESSAI_API) { $Api = $env:DETECTEUR_MAJ_ESSAI_API }
if ($env:DETECTEUR_MAJ_ESSAI_TELECHARGEMENT) { $Telechargement = $env:DETECTEUR_MAJ_ESSAI_TELECHARGEMENT }
if ($env:DETECTEUR_MAJ_ESSAI_EMPREINTE) { $Empreinte = $env:DETECTEUR_MAJ_ESSAI_EMPREINTE }
$Garder = 5
$Tache = 'Détecteur de publicités - outil web'
$Journal = $null

function Noter($t) {
    if ($Journal) { try { Add-Content -LiteralPath $Journal -Encoding UTF8 "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $t" } catch {} }
}
function Log($t) { Write-Host ">> $t"; Noter $t }
function Ok($t) { Write-Host ">> OK : $t" -ForegroundColor Green; Noter "OK : $t" }
function Avis($t) { Write-Host ">> ATTENTION : $t" -ForegroundColor Yellow; Noter "ATTENTION : $t" }
function Fin($code, $t) {
    if ($t) { Write-Host ">> ERREUR : $t" -ForegroundColor Red; Noter "ERREUR : $t" }
    if ($Travail -and (Test-Path $Travail)) { Remove-Item -Recurse -Force $Travail -ErrorAction SilentlyContinue }
    if ($Verrou) { $Verrou.Close() }
    exit $code
}

# ------------------------------------------------------------ préalables
$Dossier = [IO.Path]::GetFullPath($Dossier).TrimEnd('\')
if (-not (Test-Path (Join-Path $Dossier 'postprocess.py')) -or
    -not (Test-Path (Join-Path $Dossier 'installation\windows.ps1'))) {
    Fin 1 "$Dossier n'est pas une installation du détecteur (postprocess.py ou installation\windows.ps1 absent)"
}
$VPy = Join-Path $Dossier '.venv\Scripts\python.exe'
if (-not (Test-Path $VPy)) { Fin 1 "environnement Python absent ($VPy) : installation incomplète, relancez installation\windows.ps1" }
$SshKeygen = (Get-Command ssh-keygen.exe -ErrorAction SilentlyContinue).Source
if (-not $SshKeygen) { $SshKeygen = Join-Path $env:SystemRoot 'System32\OpenSSH\ssh-keygen.exe' }
if (-not (Test-Path $SshKeygen)) {
    Fin 1 "ssh-keygen introuvable : ajoutez le « Client OpenSSH » (Paramètres > Système > Fonctionnalités facultatives)"
}
$Tar = Join-Path $env:SystemRoot 'System32\tar.exe'
if (-not (Test-Path $Tar)) { Fin 1 "tar.exe introuvable (Windows 10 version 1803 ou plus récent requis)" }

# Réglages de l'installation : relus dans config.json, pour relancer windows.ps1 avec les mêmes choix
$Config = Join-Path $Dossier 'config.json'
$cfg = $null
if (Test-Path $Config) {
    try { $cfg = Get-Content $Config -Raw -Encoding UTF8 | ConvertFrom-Json } catch { Fin 1 "config.json illisible : $Config" }
}
function Reglage($cle, $defaut) {
    if ($cfg -and $cfg.PSObject.Properties[$cle] -and "$($cfg.$cle)" -ne '') { return $cfg.$cle }
    return $defaut
}
$Donnees = [string](Reglage 'donnees' (Join-Path $env:ProgramData 'Detecteur'))
$Port = [int](Reglage 'port' 8765)
$Emby = [string](Reglage 'emby' '')
$Enreg = [string](Reglage 'enregistrements' '')
$Reseau = ([string](Reglage 'ecoute' '127.0.0.1')) -eq '0.0.0.0'
$AvecAssistant = (Reglage 'assistant' $false) -eq $true

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
    ).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
foreach ($d in @($Dossier, $Donnees)) {
    if (-not $admin -and ($d.StartsWith($env:ProgramFiles, 'OrdinalIgnoreCase') -or $d.StartsWith($env:ProgramData, 'OrdinalIgnoreCase'))) {
        Fin 1 "lancez PowerShell en administrateur (le code est dans $d)"
    }
}
New-Item -ItemType Directory -Force (Join-Path $Donnees 'journaux') -ErrorAction SilentlyContinue | Out-Null
$Journal = Join-Path $Donnees 'journaux\mise-a-jour.log'

# Un seul à la fois
try {
    $Verrou = [IO.File]::Open((Join-Path $Donnees 'mise-a-jour.verrou'), 'OpenOrCreate', 'ReadWrite', 'None')
} catch { Fin 1 'une autre mise à jour est déjà en cours' }

$Travail = Join-Path $env:TEMP ("detecteur-maj-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory $Travail | Out-Null

# Version installée. Un VERSION en JSON est celui de deployer.py (installation
# gérée par l'auteur, mise à jour depuis son dépôt) : ne pas y toucher.
$Installee = ''
$FichierVersion = Join-Path $Dossier 'VERSION'
if (Test-Path $FichierVersion) {
    $v = (Get-Content $FichierVersion -Raw).Trim()
    if ($v.StartsWith('{')) { Fin 1 'cette installation est mise à jour par deployer.py (VERSION en JSON) : ne pas utiliser ce script ici' }
    if ($v -match '^[0-9a-f]{7,40}$') { $Installee = $v }
}

# ------------------------------------------------------------ 1. version publiée
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$Entetes = @{ 'User-Agent' = 'detecteur-maj'; 'Accept' = 'application/vnd.github+json' }
if ($env:GITHUB_TOKEN) { $Entetes['Authorization'] = "Bearer $env:GITHUB_TOKEN" }
$Url = if ($Version) { "$Api/tags/$Version" } else { "$Api/latest" }
Log "Version publiée : $Url"
try { $Rel = Invoke-RestMethod -Uri $Url -Headers $Entetes -UseBasicParsing -TimeoutSec 60 }
catch { Fin 1 "GitHub ne répond pas ($($_.Exception.Message)) ; réseau, version inexistante, ou limite d'appels (GITHUB_TOKEN)" }
$Tag = [string]$Rel.tag_name
if ($Tag -notmatch '^v[0-9]{4}\.[0-9]{2}\.[0-9]{2}-([0-9a-f]{7,40})$') { Fin 1 "étiquette inattendue : $Tag" }
$Publiee = $Matches[1]
$Archive = "detecteur-$Publiee.tar.gz"
$Noms = @($Rel.assets | ForEach-Object { $_.name })
foreach ($f in @($Archive, 'SHA256SUMS', 'SHA256SUMS.sig', 'signataires')) {
    if ($Noms -notcontains $f) { Fin 1 "la version $Tag n'a pas le fichier $f" }
}
Log "Version publiée : $Publiee ($Tag)"
if ($Installee) { Log "Version installée : $Installee" }
else { Avis 'version installée inconnue (pas de fichier VERSION : installation faite avant les scripts de mise à jour)' }
if (-not $Force -and $Installee -and $Publiee.StartsWith($Installee)) { Ok "déjà à jour ($Installee)"; Fin 0 }
Log "Mise à jour disponible : $(if ($Installee) { $Installee } else { 'inconnue' }) -> $Publiee"
if ($Check) { Log '-Check : rien n''est changé'; Fin 2 }

# ------------------------------------------------------------ 2. téléchargement et vérification
$Maj = Join-Path $Travail 'maj'
New-Item -ItemType Directory $Maj | Out-Null
foreach ($f in @($Archive, 'SHA256SUMS', 'SHA256SUMS.sig', 'signataires')) {
    try { Invoke-WebRequest -Uri "$Telechargement/$Tag/$f" -OutFile (Join-Path $Maj $f) -Headers @{ 'User-Agent' = 'detecteur-maj' } -UseBasicParsing -TimeoutSec 600 }
    catch { Fin 1 "téléchargement de $f impossible ($($_.Exception.Message))" }
}
# La clé publiée doit être celle de l'auteur : sinon une archive et une clé
# remplacées ensemble passeraient la vérification de signature.
$ligne = (Get-Content (Join-Path $Maj 'signataires') -TotalCount 1)
$cle = ($ligne -split ' ', 3)[2]
Set-Content -LiteralPath (Join-Path $Travail 'cle.pub') -Value $cle -Encoding Ascii
$lu = & $SshKeygen -lf (Join-Path $Travail 'cle.pub') 2>$null
$EmpreinteLue = if ($lu) { ([string]$lu -split ' ')[1] } else { '' }
if ($EmpreinteLue -ne $Empreinte) { Fin 1 "clé de signature inconnue ($EmpreinteLue ; attendue $Empreinte) : rien n'est installé" }
$p = Start-Process -FilePath $SshKeygen -NoNewWindow -Wait -PassThru `
    -ArgumentList @('-Y', 'verify', '-f', "`"$(Join-Path $Maj 'signataires')`"", '-I', 'detecteur@publication',
                    '-n', 'detecteur', '-s', "`"$(Join-Path $Maj 'SHA256SUMS.sig')`"") `
    -RedirectStandardInput (Join-Path $Maj 'SHA256SUMS') `
    -RedirectStandardOutput (Join-Path $Travail 'sig.txt') -RedirectStandardError (Join-Path $Travail 'sig.err')
if ($p.ExitCode -ne 0) {
    Fin 1 "signature invalide : $((Get-Content (Join-Path $Travail 'sig.err') -TotalCount 1)) ; rien n'est installé"
}
$attendue = ''
foreach ($l in Get-Content (Join-Path $Maj 'SHA256SUMS')) {
    if ($l -match '^([0-9a-f]{64})\s+\*?(.+)$' -and $Matches[2].Trim() -eq $Archive) { $attendue = $Matches[1] }
}
if (-not $attendue) { Fin 1 "$Archive absent de SHA256SUMS ; rien n'est installé" }
$calculee = (Get-FileHash -Algorithm SHA256 (Join-Path $Maj $Archive)).Hash.ToLower()
if ($calculee -ne $attendue) { Fin 1 "somme de contrôle fausse pour $Archive ; rien n'est installé" }
Ok "signature et somme vérifiées (clé $Empreinte)"
$Nouveau = Join-Path $Travail 'nouveau'
New-Item -ItemType Directory $Nouveau | Out-Null
& $Tar -xzf (Join-Path $Maj $Archive) -C $Nouveau
if ($LASTEXITCODE) { Fin 1 'archive illisible' }
$Source = Join-Path $Nouveau 'detecteur'
if (-not (Test-Path (Join-Path $Source 'installation\windows.ps1')) -or -not (Test-Path (Join-Path $Source 'postprocess.py'))) {
    Fin 1 'archive incomplète'
}
$Fichiers = @(& $Tar -tzf (Join-Path $Maj $Archive) | ForEach-Object { $_ -replace '^detecteur/', '' } |
    Where-Object { $_ -and -not $_.EndsWith('/') } | ForEach-Object { $_ -replace '/', '\' } | Sort-Object)

# ------------------------------------------------------------ 3. options de l'installation
$Arguments = @('-Dossier', $Dossier, '-Donnees', $Donnees, '-Port', $Port)
if ($Emby) { $Arguments += @('-Emby', $Emby) }
if ($Reseau) { $Arguments += '-Reseau' }
if ($AvecAssistant) { $Arguments += '-Assistant' }
$t = Get-ScheduledTask -TaskName $Tache -ErrorAction SilentlyContinue
if (-not $t) { $Arguments += '-SansTache' }
elseif ($t.Principal.UserId -match '^(SYSTEM|NT AUTHORITY\\SYSTEM|S-1-5-18)$') { $Arguments += '-AuDemarrage' }
else {
    # windows.ps1 recrée la tâche pour le compte qui le lance : ce doit être le même.
    $proprio = ($t.Principal.UserId -split '\\')[-1]
    if ($proprio -and $proprio -ne $env:USERNAME) {
        Fin 1 "la tâche « $Tache » appartient à $($t.Principal.UserId) : lancez la mise à jour avec ce compte (en administrateur)"
    }
}
Log "Options de l'installation : $($Arguments -join ' ')"

# ------------------------------------------------------------ 4. rien ne doit tourner
$Occupe = ''
$procs = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue)
$traitement = $procs | Where-Object {
    $_.Name -like 'python*' -and $_.CommandLine -like "*$Dossier*" -and
    $_.CommandLine -match '(postprocess|measure|detect|coupure|recalcul|matin|chapitres)\.py'
} | Select-Object -First 1
if ($traitement) { $Occupe = "traitement du détecteur en cours : $($traitement.CommandLine)" }
if (-not $Occupe -and (Get-ChildItem (Join-Path $Donnees 'demandes\en_cours') -ErrorAction SilentlyContinue | Select-Object -First 1)) {
    $Occupe = "demande d'analyse en cours ($Donnees\demandes\en_cours)"
}
if (-not $Occupe) {
    # L'outil tourne en deux processus : le lanceur de l'environnement Python (.venv)
    # et le vrai Python, qu'il lance avec la même commande. Seul un autre enfant de
    # l'un des deux est un travail (conhost.exe : console de Windows).
    $outil = @($procs | Where-Object { $_.Name -like 'python*' -and $_.CommandLine -like "*serveur.py*" -and $_.ExecutablePath -like "$Dossier\*" })
    $ids = @($outil | ForEach-Object { $_.ProcessId })
    $outil += @($procs | Where-Object { $_.Name -like 'python*' -and $_.CommandLine -like "*serveur.py*" -and $ids -contains $_.ParentProcessId })
    $ids = @($outil | ForEach-Object { $_.ProcessId })
    $enfant = $procs | Where-Object { $ids -contains $_.ParentProcessId -and $ids -notcontains $_.ProcessId -and $_.Name -ne 'conhost.exe' } | Select-Object -First 1
    if ($enfant) { $Occupe = "l'outil travaille (export, réparation ou assistant) : $($enfant.Name)" }
}
if (-not $Occupe -and $Enreg -and (Test-Path -LiteralPath $Enreg -PathType Container)) {
    $limite = (Get-Date).AddMinutes(-2)
    $f = Get-ChildItem -LiteralPath $Enreg -Recurse -File -Include *.ts, *.mkv, *.mp4 -ErrorAction SilentlyContinue |
        Where-Object { $_.LastWriteTime -gt $limite } | Select-Object -First 1
    if ($f) { $Occupe = "Emby enregistre (fichier modifié il y a moins de 2 min : $($f.FullName))" }
}
if ($Occupe) {
    Avis $Occupe
    Log 'rien n''est changé : relancez la mise à jour plus tard'
    Fin 3
}
Ok 'aucun traitement en cours'

# ------------------------------------------------------------ 5. sauvegarde
$Sauvegardes = Join-Path $Donnees 'sauvegardes-code'
New-Item -ItemType Directory -Force $Sauvegardes | Out-Null
$Sauv = Join-Path $Sauvegardes ("detecteur-$(if ($Installee) { $Installee } else { 'inconnue' })-$(Get-Date -Format yyyyMMdd-HHmmss).tgz")
& $Tar -czf $Sauv --exclude=./.venv --exclude=__pycache__ -C $Dossier .
if ($LASTEXITCODE) { Remove-Item $Sauv -ErrorAction SilentlyContinue; Fin 1 "sauvegarde impossible ($Sauv) ; rien n'est changé" }
Ok "code en place sauvegardé : $Sauv"
Get-ChildItem (Join-Path $Sauvegardes 'detecteur-*.tgz') | Sort-Object LastWriteTime -Descending |
    Select-Object -Skip $Garder | Remove-Item -ErrorAction SilentlyContinue

function Remettre {
    Avis "remise de l'ancienne version ($Sauv)…"
    Stop-ScheduledTask -TaskName $Tache -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 2
    # Le code de la nouvelle version part (sauf l'environnement Python), puis l'ancien revient.
    foreach ($f in $Fichiers) {
        if ($f -match '\.\.' -or [IO.Path]::IsPathRooted($f)) { continue }
        Remove-Item -LiteralPath (Join-Path $Dossier $f) -Force -ErrorAction SilentlyContinue
    }
    Remove-Item -LiteralPath (Join-Path $Dossier 'VERSION'), (Join-Path $Dossier '.fichiers-installes') -ErrorAction SilentlyContinue
    & $Tar -xzf $Sauv -C $Dossier
    if ($LASTEXITCODE) { Avis "remise incomplète : décompressez $Sauv dans $Dossier à la main (tar -xzf)" }
    if (Get-ScheduledTask -TaskName $Tache -ErrorAction SilentlyContinue) { Start-ScheduledTask -TaskName $Tache -ErrorAction SilentlyContinue }
    Avis "ancienne version remise ($(if ($Installee) { $Installee } else { 'inconnue' }))"
}

# ------------------------------------------------------------ 6. installation (bilan compris)
Log "Installation de $Publiee par installation\windows.ps1…"
$PS = (Get-Process -Id $PID).Path
$sortie = Join-Path $Travail 'installation.txt'
& $PS -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $Source 'installation\windows.ps1') @Arguments *> $sortie
$code = $LASTEXITCODE
if ($code -ne 0) {
    Get-Content $sortie -Tail 25 | Out-Host
    Remettre
    Fin 1 "installation ou bilan de $Publiee en échec (voir ci-dessus) : ancienne version remise"
}
Ok 'installation\windows.ps1 : INSTALLATION RÉUSSIE'

# Fichiers de l'ancienne version qui n'existent plus dans la nouvelle
$Liste = Join-Path $Dossier '.fichiers-installes'
if (Test-Path $Liste) {
    $nouveaux = @{}; foreach ($f in $Fichiers) { $nouveaux[$f.ToLower()] = 1 }
    foreach ($f in Get-Content $Liste) {
        if (-not $f -or $f -match '\.\.' -or [IO.Path]::IsPathRooted($f) -or $f -in @('config.json', 'VERSION')) { continue }
        if (-not $nouveaux.ContainsKey($f.ToLower()) -and (Test-Path -LiteralPath (Join-Path $Dossier $f) -PathType Leaf)) {
            Remove-Item -LiteralPath (Join-Path $Dossier $f) -Force
            Log "retiré (plus dans la version $Publiee) : $f"
        }
    }
} else {
    Log 'première mise à jour par ce script : la liste des fichiers installés commence maintenant'
}
[IO.File]::WriteAllLines($Liste, [string[]]$Fichiers)
[IO.File]::WriteAllText($FichierVersion, "$Publiee`n")

Ok "détecteur mis à jour : $(if ($Installee) { $Installee } else { 'inconnue' }) -> $Publiee"
Log "Sauvegarde de l'ancienne version : $Sauv"
Log 'À la prochaine analyse d''Emby, vérifiez le journal du jour et le .edl de l''enregistrement.'
Fin 0
