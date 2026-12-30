<#
Installation du détecteur de publicités sous Windows (sans Docker).

À lancer depuis le dossier du code décompressé, dans PowerShell :
    powershell -ExecutionPolicy Bypass -File installation\windows.ps1 [options]

Relancer le script met le code à jour : config.json, données, environnement
Python et mot de passe sont gardés.

Options :
  -Dossier D          dossier du code         (défaut : C:\Program Files\Detecteur)
  -Donnees D          dossier des données     (défaut : C:\ProgramData\Detecteur)
  -Emby D             données d'Emby          (défaut : %APPDATA%\Emby-Server, sinon C:\ProgramData\Emby-Server)
  -Enregistrements D  dossier des enregistrements d'Emby (défaut : déduit des minuteries d'Emby)
  -Reseau             outil ouvert au réseau local (mot de passe obligatoire, règle du pare-feu)
  -Port N             port de l'outil         (défaut : 8765)
  -Assistant          installe aussi l'assistant Claude (claude-agent-sdk)
  -AuDemarrage        outil lancé au démarrage de Windows (compte SYSTEM) plutôt qu'à l'ouverture de session
  -SansTache          ne crée pas la tâche planifiée qui lance l'outil
  -Essai              affiche ce qui serait fait, sans rien changer
  -Verifier           ne fait que le bilan d'une installation existante (rien n'est changé)
  -Desinstaller       retire la tâche, la règle du pare-feu et le code ; les données
                      seulement après confirmation (Emby n'est jamais modifié)
  -Forcer             installe même si un autre détecteur semble déjà en place
  -MettreAJour, -Update  met à jour depuis GitHub (installation\mettre-a-jour.ps1), en administrateur :
                      powershell -ExecutionPolicy Bypass -File "C:\Program Files\Detecteur\installation\windows.ps1" -MettreAJour
                      avec -Check (vérifier seulement), -Force, -Version <étiquette>

Code de sortie : 0 si le bilan final est bon, 1 sinon (mise à jour : voir
l'aide de mettre-a-jour.ps1).
#>
[CmdletBinding()]
param(
    [string]$Dossier = (Join-Path $env:ProgramFiles 'Detecteur'),
    [string]$Donnees = (Join-Path $env:ProgramData 'Detecteur'),
    [string]$Emby = '',
    [string]$Enregistrements = '',
    [switch]$Reseau,
    [int]$Port = 8765,
    [switch]$Assistant,
    [switch]$AuDemarrage,
    [switch]$SansTache,
    [switch]$Essai,
    [switch]$Verifier,
    [switch]$Desinstaller,
    [switch]$Forcer,
    [Alias('Update')][switch]$MettreAJour,
    [switch]$Check,
    [switch]$Force,
    [string]$Version = ''
)
# « Continue » : sous PowerShell 5.1, « Stop » ferait d'un simple message d'un
# programme sur stderr (py.exe, pip, ffmpeg) une erreur fatale. Les échecs sont
# vérifiés un par un ($LASTEXITCODE, Test-Path).
$ErrorActionPreference = 'Continue'
# Mise à jour : confiée à mettre-a-jour.ps1 (il installe ensuite la nouvelle
# version en relançant le windows.ps1 de celle-ci).
if ($MettreAJour) {
    $maj = @{}
    # Sans -Dossier : celui de ce script s'il est installé, sinon (script tiré
    # d'une archive décompressée ailleurs) l'emplacement par défaut.
    $ici = Split-Path -Parent $PSScriptRoot
    if (-not $PSBoundParameters.ContainsKey('Dossier') -and (Test-Path (Join-Path $ici 'config.json')) -and
        (Test-Path (Join-Path $ici '.venv\Scripts\python.exe'))) { $Dossier = $ici }
    $maj['Dossier'] = $Dossier
    if ($Check) { $maj['Check'] = $true }
    if ($Force) { $maj['Force'] = $true }
    if ($Version) { $maj['Version'] = $Version }
    & (Join-Path $PSScriptRoot 'mettre-a-jour.ps1') @maj
    exit $LASTEXITCODE
}
if ($Check -or $Force -or $Version) {
    Write-Host '-Check, -Force et -Version vont avec -MettreAJour' -ForegroundColor Red; exit 2
}
$Tache = 'Détecteur de publicités - outil web'

function Etape($t) { Write-Host ""; Write-Host "== $t" -ForegroundColor Cyan }
function Ok($t) { Write-Host "   ok : $t" }
function Avis($t) { Write-Host "   ATTENTION : $t" -ForegroundColor Yellow }
function Arret($t) { Write-Host "   ARRÊT : $t" -ForegroundColor Red; exit 1 }
function Faire([string]$quoi, [scriptblock]$bloc) {
    if ($Essai) { Write-Host "   (essai) $quoi" } else { & $bloc }
}
function Est-Admin {
    ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
    ).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}
function Ecrire-Texte($chemin, $texte) {     # UTF-8 sans BOM (lu par Python)
    [IO.File]::WriteAllText($chemin, $texte, (New-Object Text.UTF8Encoding $false))
}

# Bilan : refait toutes les vérifications sur l'installation en place.
function Bilan {
    Etape 'Bilan'
    $err = 0
    $vpy = Join-Path $Dossier '.venv\Scripts\python.exe'
    $web = @()
    $t = Get-ScheduledTask -TaskName $Tache -ErrorAction SilentlyContinue
    if (-not $t) {
        Avis "tâche planifiée « $Tache » absente : l'outil web n'est pas vérifié"; $web = @('--sans-web')
    } else {
        if ($t.State -eq 'Disabled') { Write-Host "   ERREUR : tâche planifiée désactivée" -ForegroundColor Red; $err = 1 }
        else { Ok "tâche planifiée « $Tache » présente" }
        if ($t.State -eq 'Running') { Ok 'outil en marche' }
        else {
            Write-Host "   ERREUR : l'outil ne tourne pas (tâche : $($t.State)) ; Start-ScheduledTask `"$Tache`"" -ForegroundColor Red
            $err = 1; $web = @('--sans-web')
        }
    }
    if ((Test-Path $vpy) -and (Test-Path (Join-Path $Dossier 'installation\verifier.py'))) {
        Push-Location $Dossier
        $enc = [Console]::OutputEncoding
        [Console]::OutputEncoding = [Text.Encoding]::UTF8; $env:PYTHONIOENCODING = 'utf-8'
        & $vpy -W ignore installation\verifier.py @web | Out-Host
        [Console]::OutputEncoding = $enc; Remove-Item Env:PYTHONIOENCODING -ErrorAction SilentlyContinue
        if ($LASTEXITCODE) { $err = 1 }
        Pop-Location
    } else {
        Write-Host "   ERREUR : installation absente ou incomplète dans $Dossier" -ForegroundColor Red; $err = 1
    }
    Write-Host ''
    if ($err) { Write-Host '   INSTALLATION À CORRIGER : voir les lignes ERREUR ci-dessus' -ForegroundColor Red }
    else { Write-Host '   INSTALLATION RÉUSSIE' -ForegroundColor Green }
    return $err
}

if ($Verifier) { exit (Bilan) }

# Processus Python du détecteur (outil web ou traitement) : [pid, commande]
function Processus-Detecteur {
    Get-CimInstance Win32_Process -Filter "Name like 'python%'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -match 'serveur\.py|postprocess\.py|measure\.py|detect\.py' }
}

# ---------------------------------------------------------------- désinstallation
if ($Desinstaller) {
    Etape "Désinstallation ($Dossier)"
    if (-not (Est-Admin) -and ($Dossier.StartsWith($env:ProgramFiles, 'OrdinalIgnoreCase') -or
                               $Donnees.StartsWith($env:ProgramData, 'OrdinalIgnoreCase'))) {
        Arret 'lancez PowerShell en administrateur'
    }
    if ((Test-Path $Dossier) -and -not (Test-Path (Join-Path $Dossier 'postprocess.py'))) {
        Arret "$Dossier ne contient pas le détecteur : rien n'est effacé"
    }
    $t = Get-ScheduledTask -TaskName $Tache -ErrorAction SilentlyContinue
    if ($t -and -not ($t.Actions | Where-Object { $_.WorkingDirectory -eq $Dossier -or $_.Execute -like "$Dossier\*" })) {
        Avis "la tâche « $Tache » lance une autre installation ($($t.Actions[0].Execute)) : gardée"
    } elseif ($t) {
        Faire "tâche « $Tache » arrêtée et retirée" {
            Stop-ScheduledTask -TaskName $Tache -ErrorAction SilentlyContinue
            Unregister-ScheduledTask -TaskName $Tache -Confirm:$false
        }
        Ok "tâche « $Tache » retirée"
    } else { Ok 'aucune tâche planifiée' }
    $pr = @(Processus-Detecteur | Where-Object { $_.CommandLine -like "*$Dossier*" })
    foreach ($p in $pr) {
        Faire "arrêt du processus $($p.ProcessId)" { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
        Ok "processus $($p.ProcessId) arrêté"
    }
    if ($pr) { Start-Sleep -Seconds 2 }
    if (Get-NetFirewallRule -DisplayName $Tache -ErrorAction SilentlyContinue) {
        Faire 'règle du pare-feu retirée' { Get-NetFirewallRule -DisplayName $Tache | Remove-NetFirewallRule }
        Ok 'règle du pare-feu retirée'
    }
    # Scripts de l'utilisateur (dossier « scripts », à côté du code) : mis à l'abri
    # dans les données, où ils ne sont plus exécutés. Copie impossible : on s'arrête.
    $Gardes = ''
    $Perso = Join-Path $Dossier 'scripts'
    if ((Test-Path -LiteralPath $Perso) -and (Get-ChildItem -LiteralPath $Perso -Force)) {
        $Gardes = Join-Path $Donnees "scripts-sauvegardes-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
        if (-not $Essai) {
            try {
                New-Item -ItemType Directory -Force $Donnees -ErrorAction Stop | Out-Null
                Copy-Item -LiteralPath $Perso -Destination $Gardes -Recurse -Force -ErrorAction Stop
                $a = @(Get-ChildItem -LiteralPath $Perso -Recurse -File -Force).Count
                $b = @(Get-ChildItem -LiteralPath $Gardes -Recurse -File -Force).Count
                if ($a -ne $b) { throw "$b fichiers copiés sur $a" }
            } catch { Arret "vos scripts n'ont pas pu être copiés dans $Gardes ($_) : le code n'est pas effacé" }
        }
        Ok "vos scripts sont gardés dans $Gardes (plus exécutés)"
    }
    if (Test-Path $Dossier) {
        Faire "code retiré : $Dossier" { Remove-Item -Recurse -Force $Dossier }
        if ($Essai -or -not (Test-Path $Dossier)) { Ok "code retiré : $Dossier" }
        else { Avis "$Dossier n'a pas pu être retiré entièrement (fichier ouvert ?)" }
    } else { Ok "aucun code dans $Dossier" }
    if (Test-Path $Donnees) {
        $n = (Get-ChildItem $Donnees -Recurse -File -ErrorAction SilentlyContinue | Measure-Object).Count
        Write-Host "   Données : $Donnees ($n fichiers : mesures, validations, profils, mot de passe…)"
        if ($Gardes) { Write-Host '   Vos scripts gardés sont dans ce dossier : copiez-les ailleurs avant d''effacer les données.' }
        $r = 'n'
        if ([Environment]::UserInteractive -and -not $Essai) {
            try { $r = Read-Host '   Les effacer aussi ? Elles ne pourront pas être récupérées [o/N]' } catch { $r = 'n' }
        }
        if ($r -match '^[oOyY]') {
            Remove-Item -Recurse -Force $Donnees; Ok "données effacées : $Donnees"
        } else { Ok "données gardées : $Donnees (une réinstallation les reprendra)" }
    }
    Write-Host ''
    Write-Host '   Dans Emby (Télé en direct > Post-traitement), retirez le programme du détecteur'
    Write-Host '   s''il y est encore : ce script ne modifie jamais Emby.'
    Write-Host '   Les .edl déjà écrits à côté des vidéos restent (Emby s''en sert).'
    exit 0
}

$Source = Split-Path -Parent $PSScriptRoot

# ---------------------------------------------------------------- 1. système
Etape '1. Système'
if (-not (Test-Path (Join-Path $Source 'postprocess.py'))) {
    Arret "code introuvable dans $Source (lancez le script depuis le dossier décompressé)"
}
if ((Resolve-Path $Source).Path.TrimEnd('\') -eq [IO.Path]::GetFullPath($Dossier).TrimEnd('\')) {
    Arret "décompressez le code ailleurs que dans $Dossier"
}
Ok ((Get-CimInstance Win32_OperatingSystem).Caption)
$admin = Est-Admin
$besoinAdmin = @()
foreach ($d in @($Dossier, $Donnees)) {
    if ($d.StartsWith($env:ProgramFiles, 'OrdinalIgnoreCase') -or $d.StartsWith($env:ProgramData, 'OrdinalIgnoreCase')) {
        $besoinAdmin += $d
    }
}
if ($Reseau) { $besoinAdmin += 'règle du pare-feu' }
if ($AuDemarrage) { $besoinAdmin += 'tâche au démarrage' }
if ($besoinAdmin -and -not $admin) {
    Arret ("lancez PowerShell en administrateur (nécessaire pour : " + ($besoinAdmin -join ', ') + ")")
}
Ok ("droits : " + $(if ($admin) { 'administrateur' } else { 'utilisateur' }))

# Un autre détecteur déjà en place sur cette machine ? (pas une mise à jour de $Dossier)
# L'outil installé tourne en deux processus : celui de l'environnement Python (.venv,
# dans $Dossier) et le vrai Python, qu'il lance et dont la commande ne cite pas $Dossier.
function De-Ce-Dossier($p) {
    if (-not $p) { return $false }
    if ($p.CommandLine -like "*$Dossier*") { return $true }
    $parent = Get-CimInstance Win32_Process -Filter "ProcessId=$($p.ParentProcessId)" -ErrorAction SilentlyContinue
    return [bool]($parent -and $parent.ExecutablePath -like "$Dossier\*")
}
$autres = @()
foreach ($p in Processus-Detecteur) {
    if (-not (De-Ce-Dossier $p)) { $autres += "processus $($p.ProcessId) : $($p.CommandLine)" }
}
$ecoute = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if ($ecoute) {
    $q = Get-CimInstance Win32_Process -Filter "ProcessId=$($ecoute.OwningProcess)" -ErrorAction SilentlyContinue
    if (-not (De-Ce-Dossier $q)) {
        $autres += "port $Port déjà utilisé par : $(if ($q) { $q.CommandLine } else { "pid $($ecoute.OwningProcess)" })"
    }
}
$autres = @($autres | Select-Object -Unique)
if ($autres) {
    foreach ($a in $autres) { Avis $a }
    if (-not $Forcer) {
        Arret ("un détecteur (ou un autre programme) semble déjà en place sur cette machine. " +
               "Vérifiez que c'est bien la machine voulue ; pour installer quand même : -Forcer " +
               "(et -Port N si le port est pris), ou désinstallez l'autre d'abord")
    }
    Avis 'installation forcée (-Forcer)'
} else { Ok 'aucun autre détecteur en marche sur cette machine' }
if ($Enregistrements -and -not (Test-Path -LiteralPath $Enregistrements -PathType Container)) {
    Arret ("dossier des enregistrements introuvable : $Enregistrements " +
           "(Emby : Tableau de bord > Télé en direct > dossier d'enregistrement)")
}

# ---------------------------------------------------------------- 2. Python
Etape '2. Python 3.11 ou plus'
function Chercher-Python {
    $cands = @()
    if (Get-Command py.exe -ErrorAction SilentlyContinue) {
        foreach ($v in '3.13', '3.12', '3.11') {
            $p = (& py.exe "-$v" -c 'import sys; print(sys.executable)' 2>$null)
            if ($LASTEXITCODE -eq 0 -and $p) { $cands += $p.Trim() }
        }
    }
    foreach ($c in Get-Command python.exe -All -ErrorAction SilentlyContinue) { $cands += $c.Source }
    foreach ($racine in @($env:ProgramFiles, (Join-Path $env:LOCALAPPDATA 'Programs\Python'))) {
        $cands += (Get-ChildItem (Join-Path $racine 'Python3*\python.exe') -ErrorAction SilentlyContinue).FullName
    }
    foreach ($p in $cands) {
        # Le raccourci du Microsoft Store (WindowsApps) ne marche pas sous Emby
        if (-not $p -or $p -like '*\WindowsApps\*') { continue }
        & $p -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>$null
        if ($LASTEXITCODE -eq 0) { return $p }
    }
    return $null
}
$Py = Chercher-Python
if (-not $Py) {
    if (-not (Get-Command winget.exe -ErrorAction SilentlyContinue)) {
        Arret "aucun Python 3.11+ ; installez-le depuis python.org (« Install for all users »), puis relancez"
    }
    if (-not $admin) { Arret "aucun Python 3.11+ ; relancez en administrateur pour l'installer, ou installez-le depuis python.org" }
    Faire 'winget install Python.Python.3.12 (pour tous les utilisateurs)' {
        winget install --id Python.Python.3.12 --scope machine --silent --accept-package-agreements --accept-source-agreements
    }
    $Py = Chercher-Python
    if (-not $Py -and -not $Essai) { Arret "Python installé mais introuvable : rouvrez PowerShell et relancez le script" }
}
if ($Py) { Ok "$Py ($(& $Py -c 'import platform; print(platform.python_version())'))" }

# ---------------------------------------------------------------- 3. Emby
Etape '3. Emby'
if (-not $Emby) {
    foreach ($c in @((Join-Path $env:APPDATA 'Emby-Server'), (Join-Path $env:ProgramData 'Emby-Server'))) {
        if (Test-Path (Join-Path $c 'programdata')) { $Emby = $c; break }
    }
}
if ($Emby -and (Test-Path $Emby)) { Ok "données d'Emby : $Emby" }
else { Avis "Emby introuvable (option -Emby) : minuteries, marges et bibliothèques ne seront pas lues"; $Emby = '' }
$Ffmpeg = if ($Emby) { Join-Path $Emby 'system\ffmpeg.exe' } else { '' }
$Ffprobe = if ($Emby) { Join-Path $Emby 'system\ffprobe.exe' } else { '' }
if ($Ffmpeg -and (Test-Path $Ffmpeg)) {
    Ok ((& $Ffmpeg -hide_banner -version 2>$null | Select-Object -First 1))
} else {
    Avis "ffmpeg d'Emby introuvable : installez ffmpeg et mettez son chemin dans config.json (« ffmpeg », « ffprobe »)"
    $Ffmpeg = ''; $Ffprobe = ''
}
$VideoReDo = Test-Path 'Registry::HKEY_CLASSES_ROOT\VideoReDo6.VideoReDoSilent'
Ok ("VideoReDo : " + $(if ($VideoReDo) { 'installé (export et réparation possibles)' } else { 'absent (export par ffmpeg)' }))

# ---------------------------------------------------------------- 4. code
Etape "4. Code dans $Dossier"
Faire "copie de $Source vers $Dossier" {
    New-Item -ItemType Directory -Force $Dossier | Out-Null
    $null = & robocopy.exe $Source $Dossier /E /NFL /NDL /NJH /NJS /NP `
        /XF config.json '*.bak*' /XD .venv __pycache__ .git
    if ($LASTEXITCODE -ge 8) { Arret "robocopy a échoué (code $LASTEXITCODE)" }
    $global:LASTEXITCODE = 0
}
Ok 'code copié'

# ---------------------------------------------------------------- 5. environnement Python
$Venv = Join-Path $Dossier '.venv'
$VPy = Join-Path $Venv 'Scripts\python.exe'
$VPyw = Join-Path $Venv 'Scripts\pythonw.exe'
Etape "5. Environnement Python ($Venv)"
Faire 'python -m venv, pip install -r requirements.txt' {
    if (-not (Test-Path $VPy)) { & $Py -m venv $Venv; if ($LASTEXITCODE) { Arret 'création du venv' } }
    & $VPy -m pip install -q --upgrade pip
    & $VPy -m pip install -q -r (Join-Path $Dossier 'requirements.txt')
    if ($LASTEXITCODE) { Arret 'pip install a échoué' }
    if ($Assistant) { & $VPy -m pip install -q claude-agent-sdk; if ($LASTEXITCODE) { Arret 'claude-agent-sdk' } }
    Ok ("numpy " + (& $VPy -c 'import numpy; print(numpy.__version__)'))
}

# ---------------------------------------------------------------- 6. données et réglages
Etape "6. Données ($Donnees) et config.json"
Faire "dossier $Donnees, droits de modification pour les utilisateurs" {
    New-Item -ItemType Directory -Force (Join-Path $Donnees 'exports') | Out-Null
    # Emby (compte de l'utilisateur ou service) et l'outil doivent pouvoir y écrire
    $null = & icacls.exe $Donnees /grant '*S-1-5-32-545:(OI)(CI)M' /grant '*S-1-5-18:(OI)(CI)F' /Q
}
$Config = Join-Path $Dossier 'config.json'
$Neuf = -not (Test-Path $Config)        # installation neuve : analyse des enregistrements proposée à la fin
if (Test-Path $Config) {
    Ok 'config.json existant gardé'
    # -Enregistrements donné, ou clé absente ou vide : mise à jour de cette clé seulement
    $actuel = ''
    try { $actuel = [string]((Get-Content $Config -Raw -Encoding UTF8 | ConvertFrom-Json).enregistrements) } catch {}
    if ($Enregistrements -and $Enregistrements -ne $actuel) {
        Faire "config.json : « enregistrements » = $Enregistrements" {
            Copy-Item $Config "$Config.bak-$(Get-Date -Format yyyy-MM-dd-HHmmss)-avant-enregistrements"
            & $VPy -c @"
import json, sys
p, v = sys.argv[1], sys.argv[2]
c = json.load(open(p, encoding='utf-8-sig'))
c = {'enregistrements': v, **{k: x for k, x in c.items() if k != 'enregistrements'}}
open(p, 'w', encoding='utf-8').write(json.dumps(c, ensure_ascii=False, indent=2))
"@ $Config $Enregistrements
        }
        Ok "config.json : « enregistrements » = $Enregistrements (sauvegarde .bak faite)"
    } elseif (-not $actuel) {
        Avis 'dossier des enregistrements non réglé : relancez avec -Enregistrements <dossier où Emby enregistre>'
    }
} else {
    $trouves = @()
    if (-not $Enregistrements -and $Emby -and $Py -and -not $Essai) {
        # Dossiers où Emby a réellement enregistré (minuteries) : leur parent commun
        $env:DETECTEUR_EMBY = $Emby
        $env:DETECTEUR_DONNEES = $Donnees
        $sortie = & $VPy -c @"
import os, sys
sys.path[:0] = [r'$Dossier', r'$Dossier\outil']
import bibliotheques
d = [x for x in bibliotheques._minuteries() if os.path.isdir(x)]
print('|'.join(d))
if d:
    # Disque du dossier le plus récemment modifié (enregistrements actuels), puis
    # le parent commun de ses dossiers (ex. E:\Films et E:\Series -> E:\)
    r = max(d, key=os.path.getmtime)
    m = [x for x in d if os.path.splitdrive(x)[0].lower() == os.path.splitdrive(r)[0].lower()]
    print(os.path.commonpath(m))
else:
    print('')
"@ 2>$null
        Remove-Item Env:DETECTEUR_EMBY, Env:DETECTEUR_DONNEES -ErrorAction SilentlyContinue
        if ($sortie -and $sortie.Count -ge 2) {
            $trouves = @($sortie[0] -split '\|' | Where-Object { $_ })
            if ($trouves) { Ok ("Emby enregistre dans : " + ($trouves -join ', ')) }
            if ($sortie[1]) { $Enregistrements = $sortie[1] }
        }
    }
    # Sans enregistrement dans les minuteries : le dossier par défaut d'Emby, s'il existe
    if (-not $Enregistrements -and $Emby) {
        $defaut = Join-Path $Emby 'programdata\data\livetv\recordings'
        if (Test-Path -LiteralPath $defaut -PathType Container) {
            $Enregistrements = $defaut; Ok "dossier d'enregistrement par défaut d'Emby : $defaut"
        }
    }
    if (-not $Enregistrements -and [Environment]::UserInteractive -and -not $Essai) {
        $Enregistrements = Read-Host '   Dossier des enregistrements d''Emby (vide : à régler plus tard)'
    }
    if ($Enregistrements) { Ok "enregistrements : $Enregistrements" }
    else { Avis 'dossier des enregistrements inconnu : à mettre dans config.json (« enregistrements »)' }
    $cfg = [ordered]@{
        enregistrements = $Enregistrements
        enregistrements_emby = @($trouves)
        emby            = $Emby
        bibliotheque    = (Join-Path $Donnees 'exports')
        archive         = (Join-Path $Donnees 'archive')
        donnees         = $Donnees
        ffmpeg          = $Ffmpeg
        ffprobe         = $Ffprobe
        ecoute          = $(if ($Reseau) { '0.0.0.0' } else { '127.0.0.1' })
        port            = $Port
        videoredo       = [bool]$VideoReDo
        reparation_auto = [bool]$VideoReDo
        assistant       = [bool]$Assistant
        corbeille       = ''
    }
    $json = $cfg | ConvertTo-Json
    if ($Essai) { $json -split "`n" | ForEach-Object { Write-Host "   (essai) $_" } }
    else { Ecrire-Texte $Config $json; Ok 'config.json écrit' }
}

# ---------------------------------------------------------------- 7. vérification
Etape '7. Vérification'
if (-not $Essai) {
    Push-Location $Dossier
    & $VPy -W ignore -c "import reglages, detect, matin, measure, postprocess, coupure; print('   ok : modules ; ffmpeg', reglages.ffmpeg(), '; données', reglages.donnees())"
    if ($LASTEXITCODE) { Pop-Location; Arret 'les modules ne se chargent pas' }
    Pop-Location
    $enr = (Get-Content $Config -Raw | ConvertFrom-Json).enregistrements
    foreach ($d in @($enr, $Donnees)) {
        if (-not $d) { continue }
        if (-not (Test-Path -LiteralPath $d -PathType Container)) { Avis "dossier introuvable : $d"; continue }
        try {
            $f = Join-Path $d '.essai-ecriture'
            Set-Content -LiteralPath $f 'x' -ErrorAction Stop; Remove-Item -LiteralPath $f -ErrorAction Stop
            Ok "écriture possible dans $d"
        } catch { Avis "impossible d'écrire dans $d (le .edl est écrit à côté de la vidéo)" }
    }
}

# ---------------------------------------------------------------- 8. mot de passe
Etape "8. Mot de passe de l'outil"
$Acces = Join-Path $Donnees 'acces.json'
if (Test-Path $Acces) { Ok 'déjà défini' }
elseif (-not $Reseau) { Ok 'pas nécessaire (outil sur cette machine seulement)' }
elseif ($Essai) { Write-Host '   (essai) outil\acces.py definir' }
else {
    $nom = Read-Host "   Nom d'utilisateur pour l'outil"
    if (-not $nom) { $nom = 'admin' }
    Push-Location $Dossier; & $VPy outil\acces.py definir $nom; Pop-Location
    if (-not (Test-Path $Acces)) { Avis "aucun mot de passe : l'outil ouvert au réseau refusera de démarrer" }
}

# ---------------------------------------------------------------- 9. pare-feu
if ($Reseau) {
    Etape "9. Pare-feu (port $Port, réseaux privés)"
    Faire "règle « $Tache »" {
        Get-NetFirewallRule -DisplayName $Tache -ErrorAction SilentlyContinue | Remove-NetFirewallRule
        New-NetFirewallRule -DisplayName $Tache -Direction Inbound -Protocol TCP -LocalPort $Port `
            -Profile Private -Action Allow | Out-Null
        Ok 'règle créée'
    }
}

# ---------------------------------------------------------------- 10. tâche planifiée
Etape '10. Lancement de l''outil'
if ($SansTache) {
    Write-Host "   sauté : lancez « $VPy outil\serveur.py » depuis $Dossier"
} else {
    Faire "tâche planifiée « $Tache »" {
        $action = New-ScheduledTaskAction -Execute $VPyw -Argument 'outil\serveur.py' -WorkingDirectory $Dossier
        $reglages = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) `
            -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
        if ($AuDemarrage) {
            $declencheur = New-ScheduledTaskTrigger -AtStartup
            $qui = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount
        } else {
            $declencheur = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
            $qui = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive
        }
        Stop-ScheduledTask -TaskName $Tache -ErrorAction SilentlyContinue
        Register-ScheduledTask -TaskName $Tache -Action $action -Trigger $declencheur -Principal $qui `
            -Settings $reglages -Force | Out-Null
        if (-not $Reseau -or (Test-Path $Acces)) { Start-ScheduledTask -TaskName $Tache }
        Ok ("tâche créée (" + $(if ($AuDemarrage) { 'au démarrage, compte SYSTEM' } else { "à l'ouverture de session de $env:USERNAME" }) + ")")
    }
}

# ---------------------------------------------------------------- fin
Etape 'Terminé'
$hote = 'localhost'
if ($Reseau) {
    $ip = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.PrefixOrigin -in 'Dhcp', 'Manual' -and $_.IPAddress -notlike '169.*' } |
        Select-Object -First 1).IPAddress
    if ($ip) { $hote = $ip }
}
Write-Host "   Outil : http://${hote}:$Port"
Write-Host "   Réglages : $Config (en administrateur, puis relancer l'outil)"
Write-Host '   Dans Emby, Télé en direct > Post-traitement (deux champs séparés) :'
Write-Host "     Application : $VPy"
Write-Host "     Arguments   : `"$Dossier\postprocess.py`" `"{path}`" `"{channelname}`" `"{channelnumber}`""
Write-Host '   (ou : ⚙ Gestion > Configuration avec Emby, dans l''outil)'
Write-Host "   Revérifier plus tard : powershell -ExecutionPolicy Bypass -File `"$Dossier\installation\windows.ps1`" -Verifier"
Write-Host "   Mise à jour depuis GitHub : powershell -ExecutionPolicy Bypass -File `"$Dossier\installation\windows.ps1`" -MettreAJour (-Check pour seulement vérifier)"

if (-not $Essai) {
    if (-not $SansTache) { Start-Sleep -Seconds 3 }     # le temps que l'outil démarre
    $b = Bilan
    # Installation neuve réussie : analyse proposée des enregistrements d'Emby
    # déjà sur le disque (analyser_existants.py ; la question est posée par lui).
    if ($b -eq 0 -and $Neuf -and [Environment]::UserInteractive -and
        -not ([Environment]::GetCommandLineArgs() -match '^-NonI')) {
        Etape 'Enregistrements déjà sur le disque'
        Push-Location $Dossier
        & $VPy -W ignore analyser_existants.py
        Pop-Location
    }
    exit $b
}
