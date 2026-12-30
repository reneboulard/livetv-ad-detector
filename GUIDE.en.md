# Ad detector for Emby — guide

<!-- page: comment | How it works -->

The detector finds the ad breaks in Emby recordings and writes, next to each
video, an `.edl` file that Emby uses to offer **skip ad**. A web page lets you
**validate** the breaks frame by frame; each validation is used to **learn** the
channel's habits. The same page **exports** a copy of the video without the
ads.

It has been tested with North American over-the-air television (ATSC
signal). It should work with other Emby recordings (DVB, IPTV…), but without
guarantee: those formats have not been tested. It is not tied to any channel:
everything is learned from **your** validated recordings.

> This is the English version of `GUIDE.md`. The page, its server messages
> and the log follow the [language setting](#interface-language); only the
> command-line tools (`acces.py`…) stay in French.

## The path of a recording

```
 Emby records a show
        |
        v
 the detector analyzes it (a few minutes)
        |
        v
 .edl file written next to the video  --->  Emby offers to skip the ad
        |
        v
 you validate the breaks in the web page (optional)
        |
        v
 the detector learns the channel's habits  --->  better detections next time
```

1. At the end of each recording, Emby runs the **post-processing**: it
   notifies the detector, with the video's path and the channel's name.
2. The detector **analyzes** the video, then writes next to it an `.edl` file:
   the list of ad breaks.
3. During playback, Emby reads this file and offers to **skip the ad**
   (Emby 4.11 and later; with Emby 4.10, the ComSkipper plugin).
4. In the detector's web page, you can **validate** the breaks: correct them
   frame by frame if needed, then « ✓ Validate ».
5. Each validation is used to **learn** the channel and its shows: the next
   recordings are detected better.

## How it finds the breaks

- the **channel logo**, which disappears during the ads;
- the **black frames** and **silences** between two ads;
- what it has **learned from your validations**: logo delay, usual length of
  the breaks, bumpers and channel branding that come back, ads already heard;
- for a show that comes back, its **usual format** (start, end, number and
  length of the breaks).

Everything happens on your machine: nothing is sent elsewhere (except, if you
turn them on, the [Claude assistant](#claude-assistant-optional) or
[Claude's help with detection](#claudes-help-with-detection-optional)).

## Do you have to validate?

No, but it is what makes it good. Without validation, the detector applies
cautious rules: the `.edl` only contains the breaks it is sure of
([default settings](#without-validation-default-settings)). After 3 to 5
validated recordings per channel, detections get much better.

## What you can do next

- **Skip ads** in Emby, thanks to the `.edl`.
- **Export** an ad-free copy into an Emby library, cut to the frame and
  checked frame by frame ([Ad-free export](#ad-free-export)).
- Let the detector make, on its own after each recording, an ad-free copy or
  a chaptered copy ([Automatic cut](#automatic-cut)).

## Where to start

1. [Download](#what-you-need): check that the machine is suitable, then
   download and check the archive.
2. [Installation](#how-emby-and-the-detector-talk-to-each-other): choose the
   method that fits your Emby, then follow its page.
3. [Connect Emby](#connect-emby): set up the post-processing.
4. [First days](#first-days): validate the first recordings.

<!-- page: telechargement | Download -->

## What you need

- Depending on the [method chosen](#how-emby-and-the-detector-talk-to-each-other):
  **Ubuntu** or **Windows** without Docker, or **Docker** with Docker Compose
  on Linux or Windows.
- **Emby** recording TV (DVR), with access to its settings.
- Emby's recording folder, readable and writable by the detector (it writes
  the `.edl` files there), whether the detector is installed directly or in
  Docker.
- About 40 MB of data per hour of measured recording, 1 GB for the image.

**Machine**

| | Minimum | Recommended |
|---|---|---|
| Processor | 4 cores, 8 threads (x86-64) | 8 cores or more |
| Memory | 8 GB | 16 GB |
| Graphics card | none | optional, speeds up exports (see [graphics card](#using-the-graphics-card-optional)) |

Measured peak memory (on top of the rest of the system and Emby): measuring a
2-hour 1080i movie 0.9 GB, detection 1 GB, x264 export 0.8 GB (0.35 GB with
NVENC), recalibrating one channel's profiles 0.9 GB (32 validations); it
barely grows with the number of validations.

The processor affects how long things take, not whether they work. For one
hour of 720p: measuring takes about 1 minute on a recent desktop processor
(12 cores), 7 to 8 minutes on a small 4-core processor; an ad-free copy, from a
few minutes (graphics card or fast processor) to half an hour.

Below the minimum, it works, with caveats. Tried on a Raspberry Pi 5 (4 ARM
64-bit cores, 4 GB, Raspberry Pi OS / Debian 12, with Emby): measuring one hour
in 4 to 5 minutes (H.264 720p30) or 7 to 8 minutes (720p59.94), 0.4 to 0.5 GB
per analysis. Caveats:

- one thing at a time: if Emby transcodes in software during an analysis, the
  two compete for the 4 cores; the analysis slows down and playback may
  stutter. Prefer direct play (for example a tuner that already delivers H.264
  that your players play as is);
- no hardware H.264 encoder: avoid exports and ad-free copies, which re-encode
  the whole video; the [chaptered copy](#chaptered-copy), without re-encoding,
  is fine.

## Where to get the versions

The versions are published on GitHub, with no account and no invitation:
[the most recent one](https://github.com/reneboulard/livetv-ad-detector/releases/latest), with the earlier ones listed on the same page.
Each version has the code archive `detecteur-<version>.tar.gz`, `SHA256SUMS`,
its signature `SHA256SUMS.sig` and the public key `signataires`: download all
four into the same folder.

A version marked **« Pre-release »** is a test version, signed the same way:
updates (`--update`, `-Update`) never take it on their own. To try it, give
its tag (`--version v2026.12.21-abc1234`, `-Version …`); an update without
`--version` then brings you back to the latest official version.

Test versions are in the
[list of all versions](https://github.com/reneboulard/livetv-ad-detector/releases).
They contain the latest fixes, being validated before the next official
version.

The fingerprint of the key in `signataires` must be this one: it is what
proves that the files really come from the author.

```sh
cut -d" " -f3- signataires | ssh-keygen -lf -    # SHA256:rhgwt8UI4Xj83+UG369HpQ9W3UObdE/GkSspKmiuu3A
```

## Check and unpack the archive

Whatever the method, you start from the code archive,
`detecteur-<version>.tar.gz`, with `SHA256SUMS`, its signature `SHA256SUMS.sig`
and the public key `signataires`, all downloaded into the same folder. Check
them (Linux, WSL; on Windows, in PowerShell, with OpenSSH's `ssh-keygen` and
`Get-FileHash`):

```sh
ssh-keygen -Y verify -f signataires -I detecteur@publication -n detecteur -s SHA256SUMS.sig < SHA256SUMS
sha256sum -c --ignore-missing SHA256SUMS
```

Then extract it; the archive creates a `detecteur` folder:

```sh
tar -xzf detecteur-<version>.tar.gz          # Linux, WSL, and Windows 10 or later (PowerShell)
```

`<version>` is the part of the downloaded file's name (for example
`detecteur-1111a56.tar.gz`). Without retyping anything, from the download folder, these lines
take the most recent detector archive (the Docker image is left out), show its
name and extract it:

```sh
f=$(ls -t detecteur-*.tar.gz | grep -v -- -image | head -1); echo "$f"; tar -xzf "$f"    # Linux, WSL
```

```powershell
$f = Get-ChildItem detecteur-*.tar.gz -Exclude *-image* | Sort-Object LastWriteTime | Select-Object -Last 1; $f.Name; tar -xzf $f.Name    # Windows (PowerShell)
```

The following sections write `tar -xzf detecteur-<version>.tar.gz`; either of
these lines does the same thing.

The file `detecteur-<version>-image.tar.gz`, when offered, is the Docker image
already built (`docker load -i …`): optional, the scripts build the image from
the archive.

<!-- page: installation/choisir | Installation / Choosing a method -->

## How Emby and the detector talk to each other

Emby and the detector are two independent programs. The detector needs only
three things: **see the videos** (and write the `.edl` next to them), **be
told** when a recording ends, and, if possible, **read Emby's timers**
(padding, schedule). Choose the method according to how these three exchanges
will work for you.

**A. Both on the same machine, no container** ([Ubuntu](#ubuntu-without-docker), [Windows](#windows-without-docker))

```
+--------------------------------- machine ---------------------------------+
|                                                                           |
|  +------------------+                          +------------------------+ |
|  | Emby             |  -- runs the program  -->| Detector (Python)      | |
|  |  records the     |     postprocess.py       |  measures, detects     | |
|  |  video           |     "{path}" …           |  web tool :8765        | |
|  |                  |                          |                        | |
|  |  reads the .edl <|---- same disk -----------|-> writes the .edl      | |
|  |  timers       ---|---- same disk -----------|-> read directly        | |
|  |  ffmpeg 5.1   ---|---- same program --------|-> used as is           | |
|  +------------------+                          +------------------------+ |
|                                                                           |
+---------------------------------------------------------------------------+
   The simplest: nothing to share, same paths, same account as Emby.
```

**B. The detector in a container** ([Docker on Linux](#docker-on-linux-server-nas), [on Windows](#docker-on-windows); or on another machine)

```
+------------ Emby's machine ------------+      +------ detector's container -------+
|                                        |      |                                    |
|  Emby                                  |      |  Detector (Python + its ffmpeg)    |
|                                        |      |                                    |
|  recordings            <==============>|======|=> /enregistrements                 |
|  folder                  mounted volume|      |    reads the video, writes .edl    |
|                          (or Samba/NFS)|      |                                    |
|  Emby data             ===============>|======|=> /emby  (read-only)              |
|  (timers)                mounted volume|      |    padding, schedule, libraries    |
|                                        |      |                                    |
|  post-processing:                      |      |                                    |
|  demande.sh  ---- file dropped ------->|------|-> /donnees/demandes                |
|   or analyser.sh -- HTTP + token ----->|------|-> :8765 /api/v1/analyser           |
|                                        |      |                                    |
|  browser   <------- HTTP, password     |------|-- web tool :8765 (published port) |
|                                        |      |                                    |
|  Emby API :8096 <-- HTTP (optional)    |------|-- « Configuration » assistant      |
|  (check the machine's firewall)        |      |                                    |
+----------------------------------------+      +------------------------------------+
   More isolated, but each arrow needs setting up: volumes and permissions
   (PUID:PGID), path translation (CHEMINS), Emby's access to demandes/, firewall.
   See « Before installing: check the host » (Docker on Linux).
```

In short:

| Your installation | Method |
|---|---|
| Emby installed directly on Ubuntu or Windows, nothing in containers | **A**: [Ubuntu](#ubuntu-without-docker) or [Windows](#windows-without-docker) |
| Server or NAS where everything runs in containers | **B**: [Docker on Linux](#docker-on-linux-server-nas) |
| Windows, without installing Python | **B**: [Docker on Windows](#docker-on-windows) |
| Detector on a different machine from Emby | **B**, with a network share (Samba, NFS) instead of volumes, and the HTTP call for requests |

Three methods to choose from:

| Method | For whom |
|---|---|
| [Ubuntu, without Docker](#ubuntu-without-docker) | Emby installed directly on Ubuntu (`.deb` package): the detector uses Emby's ffmpeg and runs as the same user. |
| [Windows, without Docker](#windows-without-docker) | Emby installed directly on Windows: the detector uses Emby's ffmpeg and, if installed, VideoReDo. |
| [Docker on Linux](#docker-on-linux-server-nas) | Server or NAS that already runs its services in containers, Emby included or not. |
| [Docker on Windows](#docker-on-windows) | Windows machine, without installing Python. |

<!-- page: installation/ubuntu | Installation / Ubuntu -->

## Ubuntu, without Docker

Tried on Ubuntu 24.04 and 22.04. The script `installation/ubuntu.sh` does all
the steps below; they are described so you know what it does, or to do them by
hand.

**What the installation sets up**

| What | Where | Owned by |
|---|---|---|
| Code | `/opt/detecteur` | `root` (the service cannot modify it) |
| Python and numpy | `/opt/detecteur/.venv` | `root` |
| ffmpeg launchers | `/opt/detecteur/bin` | `root` |
| Settings | `/opt/detecteur/config.json` | `root` |
| Data (measurements, validations, profiles, password…) | `/var/lib/detecteur` | service user |
| Web tool service | `/etc/systemd/system/detecteur.service` | `root` |

The service user is Emby's (`emby`): the detector writes the `.edl` files next
to Emby's videos and reads its timers. Without Emby on the machine, the script
creates the user `detecteur`.

### Ubuntu: with the script

```sh
tar -xzf detecteur-<version>.tar.gz
sudo sh detecteur/installation/ubuntu.sh             # tool on this machine only
sudo sh detecteur/installation/ubuntu.sh --reseau    # tool open to the local network
```

The script stops at the first problem and says which one. At the end, it asks
for the tool's user name and password (at least 10 characters), then shows the
tool's address and the two lines to put in Emby ([Connect Emby](#connect-emby)). `--essai` shows
what it would do without changing anything; `--help` gives the other options
(`--assistant`, `--port`, `--dossier`, `--donnees`, `--enregistrements`,
`--ffmpeg-systeme`, `--sans-service`).

**Summary**: at the end, the script runs all the checks again (service running
and enabled at startup, the tool answers at its address, ffmpeg and its
series, Python modules, folders and write permissions, password) and ends with
`INSTALLATION RÉUSSIE` (installation succeeded) or `INSTALLATION À CORRIGER`
(installation to fix), with the `ERREUR` lines to fix; exit code 0 or 1. To
check again later (after an Emby update, a restart…), without changing
anything: `sudo sh /opt/detecteur/installation/ubuntu.sh --verifier`.

**Update**: extract the new version and run the same script again. The code is
replaced; `config.json`, the data, the password and the Python environment are
kept.

Or, simpler, update from GitHub with the `--update` (or `--mettre-a-jour`)
option of the installed script (versions that have this script):

```sh
sudo sh /opt/detecteur/installation/ubuntu.sh --update --check   # is there a new version?
sudo sh /opt/detecteur/installation/ubuntu.sh --update           # install it
```

The option hands the work to `installation/mettre-a-jour.sh`, which can also
be run directly (same options).

The script asks GitHub for the latest version and compares it with the
installed one (file `VERSION`). If there is a new one:
- it downloads the archive and checks that it really comes from the author:
  key fingerprint (written in the installed script, never taken from the
  download), signature, checksum. At the slightest difference, nothing is
  installed;
- it stops without changing anything if a task is running (analysis, cut,
  recalculation, export in the tool) or if Emby is recording (exit code 3:
  run it again later);
- it backs up the current code (`/var/backups/detecteur`, the last 5), runs
  the new version's `ubuntu.sh` with the same options as the installation
  (port, network, ffmpeg, assistant, read from `config.json`), and removes the
  files that no longer exist in the new version;
- if the installation or its check fails, it puts the old version back.

Exit codes: 0 up to date or updated, 1 error, 2 new version (`--check`),
3 task running. `--version <tag>` installs a given version (to go back to an
earlier one). Log: `journalctl -t detecteur-maj`. An installation made before
this script does not know its version: the first time, it reinstalls the
latest version, even if it is already the one installed.

**A detector already in place**: before installing, the script looks for
another detector on the machine (a detector process outside the installation
folder, a `detecteur` container, the tool's port already in use) and stops,
naming it: check that you are on the right machine. An update of the same
folder is not affected. To install anyway: `--forcer` (with `--port` if the
port is in use).

**Uninstalling**:

```sh
sudo sh /opt/detecteur/installation/ubuntu.sh --desinstaller
```

Removes the `detecteur` service (only if it runs this folder) and the code; the
data (`/var/lib/detecteur`) is deleted only after confirmation. Copy the
script elsewhere first if you want to keep it: it is in the removed folder.
Your own scripts (`scripts` folder) are copied into the data folder,
`scripts-sauvegardes-<date>`, before the code is removed. Emby is not modified: clear its post-processing yourself. The `.edl` files
already written stay next to the videos.

### Ubuntu: what the script does, step by step

1. **System**: run as `root`, from the extracted folder.
2. **Python 3.11 or later** (`python3 --version`). Ubuntu 24.04 has Python
   3.12; Ubuntu 22.04 only has 3.10: the script installs `python3.11` and
   `python3.11-venv` alongside, without touching the system Python.
3. **Emby and user**: Emby Server in `/opt/emby-server`; Emby's recording
   folder (`/var/lib/emby/data/livetv/recordings` by default, otherwise
   `--enregistrements`).
4. **Code** copied into `/opt/detecteur`, owned by `root`.
5. **ffmpeg**: Emby's, preferably. It is the same series (5.1) as the Docker
   image and the Windows installation, so the same measurements. It does not
   run on its own (it needs Emby's libraries): the script creates
   `/opt/detecteur/bin/ffmpeg` and `ffprobe` based on Emby's launcher
   (`/opt/emby-server/bin/emby-ffmpeg`). Without Emby, or with
   `--ffmpeg-systeme`, it uses Ubuntu's ffmpeg (6.1 on 24.04, 4.4 on 22.04):
   detection works, but measurements taken with two different ffmpeg versions
   may differ slightly. Check: `/opt/detecteur/bin/ffmpeg -version`.
6. **Python environment**: `python3 -m venv /opt/detecteur/.venv`, then
   `pip install -r requirements.txt` (numpy, Pillow); with `--assistant`, also
   `claude-agent-sdk`.
7. **Data and settings**: `/var/lib/detecteur` given to the service user;
   **`/opt/detecteur/config.json`** (with the code, not with the data) written
   if it does not exist yet:

   ```json
   {
     "enregistrements": "/var/lib/emby/data/livetv/recordings",
     "emby": "/var/lib/emby",
     "bibliotheque": "/var/lib/detecteur/exports",
     "archive": "/var/lib/detecteur/archive",
     "donnees": "/var/lib/detecteur",
     "ffmpeg": "/opt/detecteur/bin/ffmpeg",
     "ffprobe": "/opt/detecteur/bin/ffprobe",
     "ecoute": "127.0.0.1",
     "port": 8765,
     "assistant": false
   }
   ```

   `ecoute`: `127.0.0.1` for this machine only, `0.0.0.0` for the network (a
   password is then required). The export libraries are then chosen in the
   tool (« ⚙ Management → Configuration with Emby »).

   **Two settings files**:

   | File | Written by | Contains |
   |---|---|---|
   | `/opt/detecteur/config.json` | the script, then you (`sudo nano`, then `sudo systemctl restart detecteur`) | paths, ffmpeg, port, listening address |
   | `/var/lib/detecteur/reglages-outil.json` | the web tool (the service cannot modify `config.json`, which belongs to `root`) | libraries, Emby, export profiles; **takes precedence** over `config.json` |

   With a graphics card (`/dev/dri`), the service user is added to the
   `render` and `video` groups (VA-API export, see [graphics card](#using-the-graphics-card-optional)).
8. **Check as the service user**: modules load, ffmpeg path, writing in the
   recording folder and in the data. A folder that cannot be written is
   reported: without this permission, no `.edl`.
9. **systemd service** `detecteur` (web tool), enabled at startup; it does not
   start until a password is set. Commands: `systemctl status detecteur`,
   `journalctl -u detecteur`.
10. **Password**:
    `cd /opt/detecteur && sudo -u emby env HOME=/var/lib/detecteur .venv/bin/python outil/acces.py definir <name>`.
11. **Recordings already on disk** (new installation, successful check):
    analysis offered, under the service user; see [Analyze recordings already on disk](#analyze-recordings-already-on-disk).

### Ubuntu: after installation

- Open the tool (`http://localhost:8765`, or the machine's address with
  `--reseau`) and sign in.
- [Connect Emby](#the-post-processing-program) (« direct installation » case).
- Try it on a **copy** of a recording, the way Emby will call it:

  ```sh
  sudo -u emby env HOME=/var/lib/detecteur /opt/detecteur/.venv/bin/python \
    /opt/detecteur/postprocess.py "/var/lib/emby/data/livetv/recordings/essai/copie.ts" "CHAINE" "2.1"
  ```

  Expected: `copie.edl` next to the video, and the day's log
  `/var/lib/emby/logs/AAAA-MM-JJ_detecteur.txt` (YYYY-MM-DD).
- To export into an Emby library, the service user must be able to write
  there (`sudo -u emby touch <folder>/.essai && sudo -u emby rm <folder>/.essai`);
  otherwise the tool refuses the export before it starts.

<!-- page: installation/windows | Installation / Windows -->

## Windows, without Docker

Tried on Windows 11, with PowerShell 5.1 (Windows' own). The script
`installation\windows.ps1` does all the steps below; they are described so you
know what it does, or to do them by hand.

**What the installation sets up**

| What | Where |
|---|---|
| Code | `C:\Program Files\Detecteur` |
| Python and numpy | `C:\Program Files\Detecteur\.venv` |
| Settings | `C:\Program Files\Detecteur\config.json` |
| Data (measurements, validations, profiles, password…) | `C:\ProgramData\Detecteur`, writable by the machine's users (Emby and the tool write there) |
| Starting the web tool | scheduled task « Détecteur de publicités - outil web » |

### Windows: with the script

Open PowerShell **as administrator** (needed for `C:\Program Files` and
`C:\ProgramData`), then:

```powershell
tar -xzf detecteur-<version>.tar.gz
cd detecteur
powershell -ExecutionPolicy Bypass -File installation\windows.ps1            # tool on this machine only
powershell -ExecutionPolicy Bypass -File installation\windows.ps1 -Reseau    # tool open to the local network
```

The script stops at the first problem and says which one. At the end, it shows
the tool's address and the two lines to put in Emby ([Connect Emby](#the-post-processing-program)). `-Essai`
shows what it would do without changing anything. Other options:
`-Assistant`, `-Port`, `-Dossier`, `-Donnees`, `-Emby`, `-Enregistrements`,
`-AuDemarrage` (tool started when Windows starts rather than when you sign
in), `-SansTache`. With `-Dossier` and `-Donnees` outside `C:\Program Files`
and `C:\ProgramData`, it does not need administrator rights (except `-Reseau`
and `-AuDemarrage`).

**Summary**: at the end, the script runs all the checks again (scheduled task
present and tool running, the tool answers at its address, ffmpeg and its
series, Python modules, folders and write permissions, password) and ends with
`INSTALLATION RÉUSSIE` (installation succeeded) or `INSTALLATION À CORRIGER`
(installation to fix); exit code 0 or 1. To check again later, without
changing anything:
`powershell -ExecutionPolicy Bypass -File "C:\Program Files\Detecteur\installation\windows.ps1" -Verifier`.

**Update**: extract the new version and run the same script again. The code is
replaced; `config.json`, the data, the password and the Python environment are
kept.

Or, simpler, update from GitHub with the `-Update` (or `-MettreAJour`) option
of the installed script (versions that have this script), in PowerShell
**as administrator**, with the account that made the installation:

```powershell
powershell -ExecutionPolicy Bypass -File "C:\Program Files\Detecteur\installation\windows.ps1" -Update -Check
powershell -ExecutionPolicy Bypass -File "C:\Program Files\Detecteur\installation\windows.ps1" -Update
```

The option hands the work to `installation\mettre-a-jour.ps1`, which can also
be run directly (same options).

It works like the Ubuntu script (see [Ubuntu, without Docker](#ubuntu-without-docker)):
check of the key, the signature (`ssh-keygen`, the Windows OpenSSH client) and
the checksum; stop without changing anything if a task is running or if Emby is
recording (code 3); backup of the code in
`C:\ProgramData\Detecteur\sauvegardes-code` (the last 5); the new version's
`windows.ps1` run again with the same options (port, network, assistant, Emby,
task at startup, read from `config.json` and the scheduled task); old version
put back if the installation or its check fails. `-Check`, `-Force`,
`-Version <tag>`, same exit codes. Log:
`C:\ProgramData\Detecteur\journaux\mise-a-jour.log`.

**“L'outil travaille … pythonw.exe” (the tool is working) while it is idle**: a
defect of the versions of 18 and 19 December 2026, fixed since. Stop the tool,
then run the update again; it restarts the tool at the end:

```powershell
Stop-ScheduledTask "Détecteur de publicités - outil web"
```

**A detector already in place**: before installing, the script looks for
another detector on the machine (a detector tool or process started from
elsewhere, the tool's port already in use) and stops, naming it: check that
you are on the right machine. An update of the same folder is not affected. To
install anyway: `-Forcer` (with `-Port` if the port is in use).

**Uninstalling**, in PowerShell as administrator, from the extracted folder:

```powershell
powershell -ExecutionPolicy Bypass -File installation\windows.ps1 -Desinstaller
```

Removes the scheduled task (only if it runs this folder), the running tool,
the firewall rule and the code (`C:\Program Files\Detecteur`); the data
(`C:\ProgramData\Detecteur`) is deleted only after confirmation. Add
`-Dossier` and `-Donnees` if you had changed them. Your own scripts (`scripts`
folder) are copied into the data folder, `scripts-sauvegardes-<date>`, before
the code is removed. Emby is not modified: clear
its post-processing yourself. The `.edl` files already written stay.

### Windows: what the script does, step by step

1. **System**: code present in the extracted folder, sufficient rights.
2. **Python 3.11 or later**: searched with `py.exe`, in the `PATH` and in the
   usual installation folders. The Microsoft Store shortcut
   (`…\WindowsApps\python.exe`) is ignored: it does not work when Emby starts
   the detector. Without Python, the script installs Python 3.12 for all users
   (`winget install Python.Python.3.12 --scope machine`); without `winget`,
   install it from python.org and check « Install for all users ».
3. **Emby**: its data in `%APPDATA%\Emby-Server` (Emby started by the user) or
   `C:\ProgramData\Emby-Server` (Emby as a service), otherwise `-Emby`. The
   detector uses Emby's ffmpeg (`system\ffmpeg.exe`, series 5.1, the same as
   the Docker image: same measurements). **VideoReDo** is detected: if it is
   installed, exports and the repair of damaged recordings can use it;
   otherwise the export is done by ffmpeg.
4. **Code** copied into `C:\Program Files\Detecteur` (`robocopy`).
5. **Python environment**: `python -m venv .venv`, then
   `pip install -r requirements.txt` (numpy, Pillow); with `-Assistant`, also
   `claude-agent-sdk`. The Python started by Emby is the one in `.venv`: it
   sees numpy whatever Emby's account.
6. **Data and settings**: `C:\ProgramData\Detecteur`, writable by the Users
   group. `config.json` written if it does not exist yet. The recording folder
   is **deduced from Emby's timers** (folders where it actually recorded; for
   example `E:\Films` and `E:\Series` give `E:\`), otherwise asked, otherwise
   `-Enregistrements`:

   ```json
   {
     "enregistrements": "E:\\",
     "enregistrements_emby": ["E:\\Films", "E:\\Series"],
     "emby": "C:\\Users\\<you>\\AppData\\Roaming\\Emby-Server",
     "bibliotheque": "C:\\ProgramData\\Detecteur\\exports",
     "archive": "C:\\ProgramData\\Detecteur\\archive",
     "donnees": "C:\\ProgramData\\Detecteur",
     "ffmpeg": "…\\Emby-Server\\system\\ffmpeg.exe",
     "ffprobe": "…\\Emby-Server\\system\\ffprobe.exe",
     "ecoute": "127.0.0.1",
     "port": 8765,
     "videoredo": true,
     "reparation_auto": true,
     "assistant": false,
     "corbeille": ""
   }
   ```

   This file is **`C:\Program Files\Detecteur\config.json`**, with the code
   (not in `C:\ProgramData\Detecteur`). Edit it as administrator, then restart
   the tool (scheduled task). Settings that the tool writes itself (libraries,
   Emby, export profiles) go into this same file if it can write it, otherwise
   into `C:\ProgramData\Detecteur\reglages-outil.json`, which then takes
   precedence over `config.json`. Empty `corbeille`: originals deleted after
   an export go to the Windows Recycle Bin. The export libraries are then
   chosen in the tool (« ⚙ Management → Configuration with Emby »).
7. **Check**: modules load, ffmpeg path, writing in the recording folder and in
   the data. A folder that cannot be written is reported: without this
   permission, no `.edl`.
8. **Password**: only with `-Reseau` (`outil\acces.py definir`, at least 10
   characters). On this machine alone, the tool opens without a password.
9. **Firewall** (with `-Reseau`): port 8765 opened on private networks.
10. **Scheduled task**: starts the tool without a window (`pythonw.exe
    outil\serveur.py`) when you sign in, or when Windows starts with
    `-AuDemarrage` (SYSTEM account: it does not see network drives connected
    by your session; use `\\server\…` paths then). It is started right away.
    By hand: Task Scheduler, or
    `Start-ScheduledTask "Détecteur de publicités - outil web"`.
11. **Recordings already on disk** (new installation, successful check):
    analysis offered; see [Analyze recordings already on disk](#analyze-recordings-already-on-disk).

### Windows: after installation

- Open the tool (`http://localhost:8765`, or the machine's address with
  `-Reseau`).
- [Connect Emby](#the-post-processing-program) (« direct installation » case).
- Try it on a **copy** of a recording, the way Emby will call it:

  ```powershell
  & "C:\Program Files\Detecteur\.venv\Scripts\python.exe" "C:\Program Files\Detecteur\postprocess.py" "E:\essai\copie.ts" "CHAINE" "2.1"
  ```

  Expected: `copie.edl` next to the video, and the day's log
  `<Emby data>\programdata\logs\AAAA-MM-JJ_detecteur.txt` (YYYY-MM-DD).
- If Emby runs as a Windows service (SYSTEM account or a dedicated account),
  that account must be able to write in the recording folder and in the export
  libraries.

<!-- page: installation/docker-linux | Installation / Docker on Linux -->

## Docker on Linux (server, NAS)

Tried with Docker 26 and Docker Compose 2.26 (Debian). The script
`installation/docker.sh` prepares the settings, builds the image, sets the
password, starts the container and checks its permissions. It is meant for an
Emby installed **outside Docker**, on the same Linux machine or on Windows
(with WSL, see [Docker on Windows](#docker-on-windows)). Emby in Docker too: see [this section](#emby-in-docker-too).

**Prerequisites**: Docker and Docker Compose
(`sudo apt install docker.io docker-compose-v2`, or `docker-compose` depending
on the version), and your account in the `docker` group
(`sudo usermod -aG docker $USER`, then sign in again).

### Before installing: check the host

The container is isolated from the machine: it only sees the folders mounted
into it, it runs under a chosen account, and it has its own network address.
Five exchanges must work; better check them **before** running the script.

| Who | to whom | How | What is needed |
|---|---|---|---|
| Emby | detector | Emby runs `demande.sh`, which drops a file into `<data>/demandes` | Emby's account can read `demande.sh` and write into `demandes/` |
| detector | videos | reads the video, writes the `.edl` next to it | the container's account (`PUID:PGID`) can write in the recording folder |
| detector | Emby's data | reads the timers (padding, schedule) and the libraries | Emby's folder mounted read-only |
| detector | Emby over the network | only the « Configuration with Emby » assistant (optional) | the firewall lets the container reach Emby's port |
| browser | web tool | port published by Docker (8765) | `127.0.0.1` (this machine) or network (`--reseau`) |

**Folders: seen from the machine and from the container**

| On the machine | In the container | Access | Content |
|---|---|---|---|
| folder where Emby records (`--enregistrements`) | `/enregistrements` | read and write | videos, `.edl` written next to them |
| exports folder (`--bibliotheque`) | `/bibliotheque` | read and write | ad-free copies |
| detector data (`--donnees`) | `/donnees` | read and write | measurements, profiles, log, `demandes/`, password |
| Emby data (`--emby`) | `/emby` | read-only | timers, libraries |
| each folder of Emby's libraries (`/mnt/Series`…) | **same path** | read and write | export destination; mounted by the script (step 4b) |

Emby gives the detector the path **as Emby sees it** (`/srv/tv/Show/…ts`); the
`CHEMINS` line of `docker/.env` translates it into the container's path
(`/enregistrements/Show/…ts`). The script writes it itself. If Emby records
into **several folders**, give their common folder (`/srv/tv` for
`/srv/tv/films` and `/srv/tv/series`).

**1. Does Docker answer, and under which account?**

```sh
docker info >/dev/null && echo OK          # otherwise: docker group, or sudo before the commands
df -h /var/lib/docker                      # about 1 GB free for the image
```

**2. Where are Emby's folders, and who owns them?**

```sh
id emby                                    # Emby's account (.deb package: « emby »)
ls -ld /var/lib/emby                       # Emby's data (.deb package); Emby's Docker image: its /config
ls -ld /srv/tv                             # folder where Emby records (Dashboard > Live TV)
```

The container takes the owner of the recording folder as `PUID:PGID`: usually
Emby's account. It therefore writes its `.edl` files with the same rights as
Emby.

**3. Data folder: Emby must be able to enter it.** Emby drops its requests in
`<data>/demandes`. A folder under `/home/<you>` is often closed to other
accounts: Emby could not write there, and no recording would be analyzed,
without any error message. Choose a folder outside your home folder instead:

```sh
sudo mkdir -p /srv/detecteur
sudo chown emby:emby /srv/detecteur        # same owner as the recordings
```

then `--donnees /srv/detecteur` for the script. The final summary checks this
access.

**4. Network: the web tool.** By default, the tool can only be reached from
this machine (`127.0.0.1:8765`). With `--reseau`, Docker publishes it on all
the machine's addresses. **Warning**: Docker adds its own iptables rules for a
published port, which come **before** those of your firewall (`INPUT` chain);
a host firewall therefore does not protect this port. The tool then requires a
password; to limit who can reach it, filter in the `DOCKER-USER` chain or in
front of the machine (router, HTTPS proxy).

**5. Network: the container to Emby** (only for the « Configuration with Emby »
assistant). The container goes out with an address from Docker's network
(172.16 to 172.31); a host firewall that only accepts Emby from the local
network refuses it (« Emby injoignable … timed out »). To find out before
installing:

```sh
docker run --rm busybox wget -qO- -T 5 http://<machine address>:8096/emby/System/Info/Public
```

If no answer comes (while the same test succeeds without Docker, with `curl`),
three choices:

- don't use the assistant: it is optional, the detector does not need the
  network to receive Emby's requests;
- allow Docker's network to Emby's port in your firewall;
- make the container share the machine's network: the
  `docker/docker-compose.override.yml` file below, then Emby address
  `http://127.0.0.1:8096` in the tool. Port 8765 is then opened directly by the
  machine, without Docker's rules (and your firewall applies to it).

```yaml
services:
  detecteur:
    network_mode: host
    ports: !reset []
```

**6. Graphics card** (optional, VA-API export): `ls /dev/dri` should show
`renderD128`; script option `--vaapi`.

### Docker: with the script

```sh
tar -xzf detecteur-<version>.tar.gz
sh detecteur/installation/docker.sh            # tool on this machine only
sh detecteur/installation/docker.sh --reseau   # tool open to the local network
```

Run without `sudo`, the script requires your account to be in the `docker`
group (and a new session after adding it); otherwise it stops with « Docker ne
répond pas » (Docker does not answer). You can also run it with `sudo`:
`sudo sh detecteur/installation/docker.sh`. The data still goes into
`~/detecteur-donnees` of your account, not root's.

It asks for what it cannot guess (recording, export and data folders), then
the tool's user name and password (at least 10 characters). At the end, it
shows the tool's address and the two lines to put in Emby. Options:
`--enregistrements`, `--bibliotheque`, `--donnees`, `--emby`, `--port`,
`--vaapi` (export with an AMD or Intel card), `--sans-bibliotheques` (don't
mount Emby's libraries), `--essai` (shows what it would do), `--help`.

**Summary**: at the end, the script checks the password, the container
(running, number of restarts), ffmpeg in the container, write permissions in
`/enregistrements`, `/bibliotheque` and `/donnees`, the tool's answer and the
request script for Emby, then ends with `INSTALLATION RÉUSSIE` (installation
succeeded) or `INSTALLATION À CORRIGER` (installation to fix); exit code 0
or 1. To check again later: `sh detecteur/installation/docker.sh --verifier`.

**Update**: extract the new version, copy the old `docker/.env` into it (and
`docker/docker-compose.override.yml` if it exists), run the script again: the
image is rebuilt and the container restarted; the data does not move.

Or, simpler, update from GitHub (versions that have this script), from
the code folder, with the account that made the installation (without `sudo`);
under Windows, in the WSL window:

```sh
sh installation/docker.sh --update --check   # is there a new version?
sh installation/docker.sh --update           # install it
```

The option (or `--mettre-a-jour`) hands the work to
`installation/mettre-a-jour.sh`, the same script as for
[Ubuntu, without Docker](#ubuntu-without-docker): it recognizes a Docker installation by its `docker/.env`. It checks the
downloaded version (key, signature, checksum), waits until no task is running,
backs up the code (folder `detecteur-sauvegardes` next to the code folder, the
last 5), puts the new code in the folder (`docker/.env`,
`docker-compose.override.yml` and the mounted libraries are kept), then runs
`installation/docker.sh` again: image rebuilt, container restarted, check. If
the build or the check fails, the old code is put back and its image rebuilt.
It needs `curl` (`sudo apt install curl` if it is missing).

**Uninstalling** (from the code folder, `detecteur/docker`):

```sh
docker compose down            # container and network
docker rmi detecteur:local     # image
```

then, if you keep nothing: the data folder (`--donnees`, with `sudo`: its files
belong to the container's account) and the code folder. Emby is not modified:
clear its post-processing yourself. The `.edl` files already written stay next
to the videos.

### Docker: what the script does, step by step

1. **Docker**: present, Compose present, Docker answers (`docker` group
   rights).
2. **Settings**: writes `docker/.env` if it does not exist yet ([Settings](#settings-dockerenv)):
   - `ENREGISTREMENTS`: Emby's folder (`/var/lib/emby/data/livetv/recordings`
     if it exists, otherwise asked);
   - `DONNEES`: **outside the code folder**, to survive updates
     (`~/detecteur-donnees` by default); `BIBLIOTHEQUE`: `<data>/exports` by
     default; Emby's libraries are then chosen in the tool;
   - `EMBY`: Emby's data, read-only (`/var/lib/emby` if it exists);
   - `PUID`, `PGID`: the owner of the recording folder (the `.edl` files are
     written next to the videos);
   - `CHEMINS`: translation of the paths seen by Emby into the container's.
   With `--vaapi`: `docker/docker-compose.override.yml` gives the container the
   graphics card (`/dev/dri`, `render` group).
3. **Data**: folder created and given to `PUID:PGID` (the container runs as
   this user); the same for the export folder if it is empty.
4. **Image**: `docker compose build` (about 650 MB).
   **4b. Emby's libraries**: the script reads them (in a temporary container),
   shows their folders and, on a simple Enter, mounts them into the container
   **at the same path** (`docker/docker-compose.bibliotheques.yml`, also read
   by a `docker compose` run by hand thanks to `COMPOSE_FILE` in `.env`). A
   folder not found on the machine (disk not mounted) is reported and left
   out. Redone at each run of the script: a library added in Emby is mounted
   at the next update.
5. **Password**:
   `docker compose run --rm --entrypoint python detecteur outil/acces.py definir <name>`.
   Without a password, the web tool refuses to start.
6. **Start**: `docker compose up -d`, then a check that the container can write
   in `/enregistrements`, `/bibliotheque`, `/donnees` and each mounted library.
   A refused folder is reported with its owner, the container's account and the
   command to give it write access (`setfacl`, or `chown`).
7. **Emby**: writes `<data>/demande.sh` (Emby on Linux) or
   `<data>/demande.ps1` (Emby on Windows, with WSL), already set to the data's
   `demandes` folder, and shows the post-processing lines.
8. **Recordings already on disk** (new installation, successful check):
   analysis offered, inside the container (`/emby` must be mounted); see
   [Analyze recordings already on disk](#analyze-recordings-already-on-disk).

### Docker: by hand

```sh
tar -xzf detecteur-<version>.tar.gz && cd detecteur/docker
cp .env.exemple .env
nano .env                    # see « Settings » below
docker compose run --rm --entrypoint python detecteur outil/acces.py definir <name>
docker compose up -d --build
docker logs detecteur        # « Outil de validation : … »
```

The tool is then at http://localhost:8765 (on the machine itself).

### Settings (`docker/.env`)

| Variable | Role |
|---|---|
| `ENREGISTREMENTS` | folder where Emby records (required) |
| `BIBLIOTHEQUE` | folder where ad-free exports go (required) |
| `DONNEES` | detector data, **to back up** (default: `./donnees`; the script puts it outside the code folder) |
| `UTILISATEUR`, `MOT_DE_PASSE_FICHIER` | access to the web page, on the **first** start only; the file contains the password (at least 10 characters) and its path is the one **seen from the container** (simplest: put it in the data, `/donnees/…`, then delete it). `MOT_DE_PASSE` works too, but stays visible in the container's environment. Simpler still: `docker compose run --rm --entrypoint python detecteur outil/acces.py definir <name>` before the first start |
| `CHEMINS` | mapping between the paths seen by Emby and by the detector (JSON, see [Paths](#paths)) |
| `EMBY` | Emby's data folder, read-only, optional: the detector reads each recording's actual padding there |
| `PORT`, `PUBLIER` | page's port; `PUBLIER=127.0.0.1`: this machine only; `0.0.0.0`: the whole network (see [Security](#security)) |
| `PUID`, `PGID` | Linux user who owns the `.edl` files written next to the videos (`id -u`, `id -g`) |
| `TZ` | time zone of the logs |
| `VAAPI`, `RENDER_GID` | export with an AMD or Intel card (see [graphics card](#using-the-graphics-card-optional)) |

Change the password later:
`docker compose exec detecteur python outil/acces.py definir <user>`.

Other settings exist (see `config.exemple.json`); each one can also be given
as a `DETECTEUR_<KEY>` variable in `docker-compose.yml`, for example
`DETECTEUR_GRILLE_CHAINES: '["WXYZ"]'` or `DETECTEUR_LANGUE: en`.

<!-- page: installation/docker-windows | Installation / Docker on Windows -->

## Docker on Windows

Two ways:

- **Docker Desktop** (simplest day to day): install Docker Desktop, then the
  same commands as for [Docker on Linux](#docker-on-linux-server-nas) in PowerShell, from the `detecteur\docker` folder.
  Windows paths are written `E:/Recordings`. *Not tried with this project
  yet.*
- **Docker in WSL** (tried): `wsl --install -d Debian` (then restart), in
  Debian `sudo apt install docker.io docker-compose` and
  `sudo usermod -aG docker $USER` (then reopen the Debian session), finally the
  commands of [Docker on Linux](#docker-on-linux-server-nas) from `/mnt/c/…/detecteur/docker`. Windows disks are under
  `/mnt/c`, `/mnt/e`… The script `installation/docker.sh` works there too: it
  recognizes WSL, translates `/mnt/e/…` paths into `E:\…` for Emby
  (`CHEMINS`), looks for Emby's data under `/mnt/c/Users/*/AppData/Roaming`,
  puts the detector's data in `C:\detecteur-donnees` (seen from Windows) and
  writes the `demande.ps1` to give to Emby.
  **Warning: WSL shuts Debian down, and therefore the detector, a few minutes
  after the last WSL window is closed.** A session must stay open, for example
  with a Windows scheduled task at sign-in that runs
  `wsl.exe -d Debian --exec sleep infinity`. Without it, Emby drops its
  requests, which are only handled the next time Debian starts.

<!-- page: installation/emby | Installation / Connect Emby -->

## Connect Emby

At the end of each recording, Emby runs a **post-processing program** (Emby's
DVR / Live TV settings) with the video's path and the channel's name and
number. This program drops a request into the data's `demandes` folder; the
detector handles it within 30 seconds. If the detector is stopped, the request
waits.

**Configuration assistant** (web tool, « ⚙ Management » → « Configuration with
Emby »): create a temporary API key in Emby (Dashboard → API Keys) and give it
to the assistant with Emby's address. It reads the libraries (type, folders,
folder seen by the detector? write allowed?), the recording folders and the
post-processing in place, lets you choose the libraries offered for export,
writes these settings into `config.json` (backup made first) and, if you
check the box, sets the post-processing in Emby (direct installation only; in
a container, see [the program](#the-post-processing-program)). The key is written nowhere. The settings go into
`config.json` if it can be modified, otherwise into
`<data>/reglages-outil.json` (which takes precedence over `config.json`).
Destroy the key at the end (button « 🗑 Destroy the key in Emby »). To update
after a change in Emby: a new temporary key, and run the assistant again.

### The post-processing program

- **Direct installation ([Ubuntu](#ubuntu-without-docker), [Windows](#windows-without-docker))**: Emby starts the detector itself. In
  Emby, **Live TV → Post-processing**, in **two separate fields** (putting
  everything in the first one gives « No such file or directory »):
  - Ubuntu: application `/opt/detecteur/.venv/bin/python`, arguments
    `/opt/detecteur/postprocess.py "{path}" "{channelname}" "{channelnumber}"`
  - Windows: application `C:\Program Files\Detecteur\.venv\Scripts\python.exe`, arguments
    `"C:\Program Files\Detecteur\postprocess.py" "{path}" "{channelname}" "{channelnumber}"`

  Or, from the tool: « ⚙ Management → Configuration with Emby », with a
  temporary API key, box « Set the post-processing in Emby ».
- **Emby on Windows**: `scripts_emby\demande.ps1`. In it, replace
  `$File = "C:\detecteur\demandes"` with the `demandes` folder of your data
  (`DONNEES`, seen from Windows). In Emby:
  - program: `powershell.exe`
  - arguments: `-NoProfile -ExecutionPolicy Bypass -File "C:\detecteur\demande.ps1" "{path}" "{channelname}" "{channelnumber}"`
- **Emby on Linux or in Docker**: `scripts_emby/demande.sh`. In it, replace
  `FILE=…` with the data's `demandes` folder **as Emby sees it** (in Docker,
  mount this folder into Emby's container too). In Emby:
  - program: `/path/to/demande.sh`
  - arguments: `"{path}" "{channelname}" "{channelnumber}"`
- **Over the network, without a shared folder**: `POST /api/v1/analyser` with
  a token, created by `docker compose exec detecteur python outil/acces.py jeton emby`
  (shown only once). JSON body: `{"video": …, "chaine": …, "canal": …}`,
  header `Authorization: Bearer <token>`. Processing starts right away. Ready
  to use on Linux: `scripts_emby/analyser.sh` (program `/bin/sh`, arguments
  `/path/to/analyser.sh "{path}" "{channelname}" "{channelnumber}"`; settings
  `DETECTEUR_URL` and `DETECTEUR_JETON_FICHIER`, a file that contains the
  token). Difference with the folder: if the detector is stopped, the request
  is lost instead of waiting.
- **Through an Emby plugin or another application** (optional): see the [API](API.md).
  A token can carry the scope `analyser` (request an analysis) and `lecture`
  (read recordings, breaks, queue, channels):
  `python outil/acces.py jeton plugin --portee analyser,lecture`. No scope
  allows validating, installing or deleting. `acces.py jetons` lists them,
  `acces.py retirer <name>` removes one.

The same video requested twice (for example by the post-processing **and** by a
plugin) is processed only once: the second request is ignored if the first is
waiting, running or succeeded less than 10 minutes ago.

### Paths

Emby and the detector don't always see the video in the same place. Examples
for `CHEMINS`:

- Emby on Windows, recordings on `E:\`:
  `CHEMINS=[["E:\\","/enregistrements/"],["F:\\","/bibliotheque/"]]`
- Emby in Docker, recordings mounted on `/recordings`:
  `CHEMINS=[["/recordings/","/enregistrements/"]]`

**Libraries.** The export offers Emby's libraries ([Ad-free export](#ad-free-export)), with the paths
Emby gives them: the container must see their folders. Mount each library disk
and translate it in `CHEMINS`; for example, Emby on Windows with libraries on
`F:\` and `G:\`: volumes `/mnt/f:/bibliotheque` and `/mnt/g:/bibliotheque-g`
(`docker-compose.yml`), and
`CHEMINS=[["E:\\","/enregistrements/"],["F:\\","/bibliotheque/"],["G:\\","/bibliotheque-g/"]]`.
Simplest, if Emby is in Docker: mount the same folders **at the same paths** in
both containers (nothing to translate). A library the container cannot see is
shown « not found » and the export to it is refused. For the list
to be read, also mount Emby's data (`EMBY`, read-only): the `Emby-Server`
folder on Windows, `/var/lib/emby` for an Emby installed on Linux, `/config` of
Emby's image.

Check: `docker logs detecteur`, then the log
`<DONNEES>/journaux/AAAA-MM-JJ_detecteur.txt`. « Video file not found »
means a `CHEMINS` setting to fix.

### Channel name

The detector learns **per channel**, from the name Emby gives (« WXYZ-DT »
becomes « WXYZ »). Keep the same channel names in Emby.

### Emby in Docker too

Complete example: `docker/docker-compose.emby.yml` (official image
`emby/embyserver`, tried with 4.10.3 and beta 4.11.0.24):

```sh
docker compose -f docker-compose.emby.yml up -d --build
```

- **Same user on both sides**: Emby's `UID`/`GID` equal to the detector's
  `PUID`/`PGID`. The detector writes the `.edl` files next to the videos; Emby
  must be able to read them.
- **Recording folder**: by default, Emby's image records into
  `/config/data/livetv/recordings`. In Emby (Live TV → DVR settings), set the
  recording folder, and the series and movie folders if they appear, to
  `/enregistrements`. If you keep the default location, mount it in the
  detector under `/enregistrements` **writable** and set
  `CHEMINS=[["/config/data/livetv/recordings/","/enregistrements/"]]`. Without
  one or the other, the log says « Video file not found ».
- **Post-processing**: Emby's image has neither bash nor Python, but it has
  `sh` and `wget` (busybox). Program `/bin/sh`, arguments
  `/scripts/demande.sh "{path}" "{channelname}" "{channelnumber}"` (through the
  shared `demandes` folder) or `/scripts/analyser.sh …` (through the API,
  address `http://detecteur:8765`, the service's name; token in the file
  `DETECTEUR_JETON_FICHIER`, readable by Emby's user only).
- **Emby's configuration read-only** in the detector (`/emby/programdata`): it
  reads the timers (actual padding) and the libraries offered for export there.
  Its log then goes into `<DONNEES>/journaux`, not into Emby's.
- **Libraries**: `BIBLIOTHEQUE` is mounted on `/bibliotheque` in both
  containers. Create Emby's libraries in that folder (`/bibliotheque/Series`,
  `/bibliotheque/Films`…): the detector sees them at the same path. A library
  on another disk: the same volume line in both services.
- **Skip ad**: Emby 4.11 and later read the `.edl` files themselves. Emby 4.10
  needs the ComSkipper plugin (outside Emby's catalog: put `ComSkipper.dll` in
  `<Emby config>/plugins`, then restart Emby).
- An Emby plugin is installed the same way in the container: `.dll` file in
  `/config/plugins`, then restart.

<!-- page: installation/claude | Installation / Connect Claude -->

## Connect Claude (optional)

**The detector works without Claude.** This page is for turning on either of
these:

| What you turn on | What it does | Setting |
|---|---|---|
| [Claude's help with detection](#claudes-help-with-detection-optional) | reviews the uncertain boundaries after each recording | `claude_detection` |
| [Claude assistant](#claude-assistant-optional) | the tool's « ✦ Claude » button | `assistant` |

Before you start, read what the help
[brings and costs](#claudes-help-with-detection-optional).

### Subscription or API key

| | Claude subscription | API key |
|---|---|---|
| For whom | your machine, your use | no subscription, or an installation used by others |
| Payment | counts against the subscription's limits | each question is billed |
| Where to get it | token from `claude setup-token`, or `/login` sign-in (Windows) | Anthropic's console |
| Variable | `CLAUDE_CODE_OAUTH_TOKEN` | `ANTHROPIC_API_KEY` |

- **Never both at once**: the API key wins, and each question is then billed.
- One person's subscription must not serve others: an installation used by
  several people must have its own API key.
- The token and the key are **secrets**: don't put them in a message, a
  screenshot or a GitHub issue.

**Get a subscription token** (Pro, Max or another paid plan), on any computer,
even without a screen:

1. Install [Claude Code](https://code.claude.com/docs/en/setup).
2. In a terminal:

   ```sh
   claude setup-token
   ```

3. The browser opens: sign in to your Claude account and authorize the access.
   On a machine without a screen, copy the link shown in the terminal and open it
   in the browser of another computer.
4. Copy the token shown in the terminal. It is not saved anywhere and is valid
   for one year; you will then have to make a new one.

The token is not tied to any machine. Make one per installation: in your Claude
account, the list of connected devices shows each « Claude Code token », and you
can revoke one without touching the others.

**Get an API key**: create it in
[Anthropic's console](https://console.anthropic.com/), and set a spending limit
there.

### Claude on Ubuntu

For the direct installation, with Emby installed from its package
(`emby-server` service).

1. **Claude module**, unless the installation was done with `--assistant`:

   ```sh
   sudo /opt/detecteur/.venv/bin/pip install claude-agent-sdk
   ```

2. **File for the secret**:

   ```sh
   sudo nano /etc/detecteur.env
   ```

   With a subscription:

   ```
   CLAUDE_CODE_OAUTH_TOKEN=your token
   DETECTEUR_CLAUDE_DETECTION=true
   ```

   Or with an API key:

   ```
   ANTHROPIC_API_KEY=your key
   DETECTEUR_CLAUDE_DETECTION=true
   ```

   The name, the `=` and the value are on the same line, with no space around the
   `=` and no quotes. The second line turns on the help with detection. Then:

   ```sh
   sudo chmod 600 /etc/detecteur.env
   ```

3. **Test the connection**, with the account and the file that detection will
   use. Expected answer: `OK`.

   ```sh
   sudo systemd-run --pipe --wait --uid=emby -p EnvironmentFile=/etc/detecteur.env --setenv=HOME=/var/lib/detecteur sh -c '/opt/detecteur/.venv/lib/python3*/site-packages/claude_agent_sdk/_bundled/claude -p "Answer only OK" --model opus'
   ```

4. **Give this file to Emby**: Emby is what starts the detection, and without this
   step Claude is never asked.

   ```sh
   sudo systemctl edit emby-server
   ```

   Add these two lines where the editor says to. They stay in place after an Emby
   update.

   ```
   [Service]
   EnvironmentFile=-/etc/detecteur.env
   ```

5. **Restart**, when nothing is playing or recording:

   ```sh
   sudo systemctl restart emby-server detecteur
   ```

6. **Check that Emby received both lines**, without showing them. Expected answer:
   `2`.

   ```sh
   sudo sh -c 'tr "\0" "\n" < /proc/$(systemctl show -p MainPID --value emby-server)/environ | grep -c -E "^(ANTHROPIC_API_KEY|CLAUDE_CODE_OAUTH_TOKEN|DETECTEUR_CLAUDE_DETECTION)="'
   ```

7. **« ✦ Claude » button** (optional): `"assistant": true` in
   `/opt/detecteur/config.json`, then `sudo systemctl restart detecteur`.

### Claude on Windows

For the direct installation, with a subscription.

1. **Claude module**, unless the installation was done with `-Assistant`. In
   PowerShell as administrator:

   ```powershell
   & "C:\Program Files\Detecteur\.venv\Scripts\python.exe" -m pip install claude-agent-sdk
   ```

2. **Connection**, with the Windows account **that runs Emby**: Emby is what
   starts the detection. Install
   [Claude Code](https://code.claude.com/docs/en/setup), then either:
   - **Token** (valid for one year): in the Start menu, open « Edit environment
     variables for your account » and create the variable
     `CLAUDE_CODE_OAUTH_TOKEN`, with your
     [subscription token](#subscription-or-api-key) as its value. Then quit Emby
     and start it again, when nothing is playing or recording: it only reads the
     variable when it starts.
   - **`/login`**: run `claude`, then `/login`.

   With both, the token wins.
3. **Test**, in a new PowerShell window. Expected answer: `OK`.

   ```powershell
   claude -p "Answer only OK" --model opus
   ```

4. **Turn it on**: in `config.json`, `"claude_detection": true` for the help with
   detection, `"assistant": true` for the « ✦ Claude » button. Then restart the
   tool.

The `/login` sign-in eventually expires. The test of step 3 shows a warning with
the date when it gets close: run `/login` again then.

### Claude with Docker

1. In `docker/.env`, only one of the two connections:

   ```
   ASSISTANT=1
   CLAUDE_DETECTION=oui
   CLAUDE_CODE_OAUTH_TOKEN=your token
   ```

   With an API key, replace the last line with `ANTHROPIC_API_KEY=your key`. Keep
   this file readable by you alone (`chmod 600 .env`).

2. Rebuild the image (`ASSISTANT=1` adds the Claude module to it) and restart the
   container, in the `docker/` folder:

   ```sh
   docker compose up -d --build
   ```

### Example sheets

Claude judges better when it sees an episode that is already validated. Its sheet
of frames is made at each « ✓ Validate », as long as the video exists. For
recordings already validated whose video still exists, on Ubuntu:

```sh
cd /opt/detecteur && sudo -u emby env HOME=/var/lib/detecteur .venv/bin/python aide_claude.py exemples
```

On Windows, in the code folder:

```powershell
.venv\Scripts\python.exe aide_claude.py exemples
```

« rien » (nothing) next to a recording is not an error: its video no longer exists, or it has no
break in the middle of the show. This command does not ask Claude anything.

### Check after a recording

The day's log has « Claude » lines, for example:

```
Claude: 4 doubtful boundaries submitted (examples: My show S01E03)
Claude: break end 0:13:45.49 -> 0:13:48.49 (Bumper over, the scene starts)
Claude: 3 boundaries moved in 87 s
```

If all the boundaries are sure, a single line says so: « no doubtful boundary, no
question asked ».

| What you see | What to do |
|---|---|
| « Not logged in » | no connection found. Ubuntu: is the key or token on the same line as its name? Windows: with the account that runs Emby, check the token variable and restart Emby, or run `/login` again |
| « Invalid API key », « Invalid bearer token » or « OAuth access token is invalid » | key or token badly copied, or revoked |
| The test answers `OK`, but never a « Claude » line in the log | Ubuntu: Emby did not receive the file (steps 4 to 6). Windows: `claude_detection` in `config.json` |
| `1` instead of `2` at step 6 on Ubuntu | `DETECTEUR_CLAUDE_DETECTION=true` is missing, or the line with the key or token |
| « clé API et jeton d'abonnement donnés tous les deux » (Docker: API key and subscription token both given) | keep only one |

**Without a connection, out of credit or on an error**, detection finishes
normally, without Claude.

**Replace a token or a key**: put the new one in, restart, run the test again, and
only then revoke the old one. **Stop using Claude**:
`DETECTEUR_CLAUDE_DETECTION=false` (Ubuntu), `"claude_detection": false` (Windows)
or `CLAUDE_DETECTION=non` (Docker), then restart.

<!-- page: utilisation/premiers-jours | Using it / First days -->

## First days

1. **Without learning**, the first detections are approximate: the detector
   starts from general rules (logo, black frames, silences).
2. Open the page, choose a recording, **correct the breaks** frame by frame
   (keys `[` and `]` on the first and last frame of a break), then
   **« ✓ Validate »**. Validate every episode of a show **the same way**: the
   detector learns from your validations. At the first validation of a
   regular show, the window asks where its bumpers go (and its opening
   credits, if they were marked); this rule is then shown again at every
   validation of the show.
3. About 30 minutes after a channel's last validation (at the latest at 5 p.m.),
   its **profile is recalibrated** in the background; the top of the page shows
   the planned time, the « Now » button, then the score before and
   after.
4. After **3 to 5 validated recordings** per channel, detection improves
   markedly. Shows and movies that come back get their own profile.
5. **Marks** (tab « 2. Marks »): a bumper or branding that comes back from one
   break to the next can be marked. A mark is first a *candidate*; it becomes a
   marker (boundaries to the frame) once tested and installed: the mark's
   « Test » button, the Claude assistant ([Claude assistant](#claude-assistant-optional)) or by hand
   ([Step-by-step examples](#step-by-step-examples)). Most bumpers don't need it: sound
   fingerprints and known ads are learned on their own from the validations.

### See whether the detector is learning

After « ✓ Validate », the tool shows the corrections the recording needed,
then those it would have needed **without your earlier validations**. A
correction is a boundary to move, a missed break or an extra break. Nothing is
shown at a channel's first validation: nothing has been learned yet.

« ⚙ Management » lists each channel's validated recordings **by show** (movies
last), from the first validated to the latest. Read a show from top to bottom:
if the detector is learning, exact boundaries go up and time in error goes
down.

- **Detector at integration**: boundaries (break starts and ends) placed
  exactly, out of the boundaries compared.
- **Error · time right**: missed ads and show taken for ads, in minutes:seconds, then
  the share of time that was right, in %. It tells a 3-second error from a
  30-second one.

These scores date from the day of the validation. Good to know:

- it takes 3 or 4 episodes of a show to see a trend, and an occasional setback
  is normal;
- movies are all different: don't look for steady progress there;
- a single badly placed boundary can add several minutes of error.

At the top of each channel, one line gives the corrections for the last 10
recordings, with and without your validations (conclusion from 3 on). For those
validated before this version, the comparison is computed when the tool starts,
in the background.

### Analyze recordings already on disk

On a new installation, nothing has been learned yet, and you would have to
wait for the next recordings to have something to validate. The recordings
Emby has already made can be used right away: at the end of a **successful new
installation**, the installation script offers to have them analyzed (only if
someone is there to answer; never during an update).

**What is offered**: recordings for which Emby still gives the channel
(finished timer, channel still known to Emby). These are the name and number
Emby passes to the post-processing (`{channelname}`, `{channelnumber}`): the
analysis is filed under the same channel as the following recordings, and
serves the same profile. Without a known channel, nothing is offered. At most
4 per channel, the most recent, a different show first, kids' shows last.

**Left out**: already analyzed (or waiting to be), with a `.VPrj` (VideoReDo
project or validation), still recording, under 10 min. The list says how many
for each reason.

**Already with an `.edl`** (Comskip or another tool): offered separately, with
"no" as the default. If you accept, the old `.edl` is kept as
`<name>.edl.avant-detecteur`, then replaced by the detector's; Emby uses the
new one right away. To go back to the old one: rename
`<name>.edl.avant-detecteur` to `<name>.edl`.

The analyses go through the post-processing queue: one at a time, at low
priority, in the background (closing the window does not stop them). Count
about 3 to 13 min per hour of video depending on the processor; a new Emby
recording waits its turn. Each recording then shows up in the tool: **its
channel's profile is learned when you validate it**; analysis alone learns
nothing.

To do it later (answered "no" at installation, Emby connected afterwards):

```sh
# Ubuntu
cd /opt/detecteur && sudo -u emby env HOME=/var/lib/detecteur .venv/bin/python analyser_existants.py
# Docker (from detecteur/docker)
docker compose exec detecteur python analyser_existants.py
```

```powershell
# Windows
cd "C:\Program Files\Detecteur"; .\.venv\Scripts\python.exe analyser_existants.py
```

`--liste` shows what would be offered without starting anything;
`--par-chaine N` changes the number per channel. A recording already analyzed
is never offered again.

### Without validation: default settings

The detector stays usable without ever validating. As long as a channel has
learned nothing, it applies cautious rules, measured on real recordings, which
only affect the `.edl` (the tool always shows all the breaks):

- logo delay of 4 s (the logo comes back a few seconds after the show
  resumes);
- a break shorter than 120 s in the middle of the show is not put in the
  `.edl` (marked « suspicious » in the tool);
- if the program seems to start more than 2 minutes before the time planned by
  Emby, the first break of the `.edl` runs until the planned time.

As soon as a channel has enough validations, what it learned replaces these
rules. Usually nothing to set. To change a value, add only the key you want to
`config.json` (or `reglages-outil.json`):

| Key | Default | Effect |
|---|---|---|
| `delai_logo_defaut` | `4.0` | logo delay of a channel without a profile, in seconds (0: none) |
| `pause_min_defaut` | `120.0` | shorter inner break left out of the `.edl`, channel without learned bounds (0: rule off) |

Only add these keys to change the value: when absent, they follow the default
values of future versions.

### Reading the page

- **List**: each recording's status is an icon (hover for the word): ○ to
  validate, ◐ validated to integrate, ✎ changed since integration,
  ✓ integrated, ⊘ video missing.
- **Header of a recording**, three lines: the record (channel, frame rate,
  length, profile, logo, show, status), the confidence of the detector's
  boundaries and the suspicious breaks, then the known ads.
- **Gray areas of the timeline**: the Emby padding, before the scheduled start
  and after the scheduled end (none without a timer). The programme often
  starts a little after the scheduled time.
- **Confidence of a boundary**: ● sure, ◆ likely, ▲ doubtful (shape and
  color), based on how often, on your validations, the rule that placed the
  boundary was exact. « Next to check » (key `U`) goes to the next boundary
  that is not sure.
- **Frame strip**: `▶ start` on the first frame of a break, `end ◀` on the
  last one; the color says who placed the boundary (legend above the strip:
  detector, your version, mark).
- **« ? Guide »** opens this guide, for the installed version.

### Interface language

Setting `langue` (`config.json`, `reglages-outil.json`, or `DETECTEUR_LANGUE`
in Docker):

- `"auto"` (default): the browser's language for the page and this guide;
  **English** if that language has no translation;
- a fixed code: `"fr"`, `"en"`.

Languages provided: French, English (this guide too: `GUIDE.md`,
`GUIDE.en.md`). The page's translations are in the code's `langues/` folder
(`fr.json`, `en.json`); a language is added with one more file. After changing
the setting, restart the tool. Server messages shown by the page follow the
tool's language. The log (post-processing, detection, copies, recalibration) is
written in the language of the setting; with `"auto"`, in the system's
language, otherwise in English. File, show, channel, marker and profile names
stay as they are. Still in French: the command-line tools (`acces.py`…) and
their help.

<!-- page: utilisation/exemples | Using it / Step-by-step examples -->

## Step-by-step examples

These examples come from a real test: a weekly one-hour documentary (720p,
59.94 frames/s), 6 breaks, on a channel where several episodes were already
validated. Names are replaced with example names (`WXYZ`, « My show »).

### Validate a recording

Frame strip keys:

| Key | Effect |
|---|---|
| `N` / `P` | next / previous boundary |
| `U` | next detector boundary that is not « sure » |
| `D` | next mismatch between the detector and your version |
| `←` / `→` | 1 frame (`Shift`: 1 s; `Ctrl`: 3 s; `Alt`: one strip) |
| `Page Up` / `Page Down` | 10 s |
| `M` | switch to the « 2. Marks » tab and back |

1. **Open**: in the list, filter « to validate », then click the recording.
   The header gives the profile used, the confidence of the detector's
   boundaries and the suspect breaks ([Reading the page](#reading-the-page)).
2. **Stay on the « 1. Breaks » tab**. The breaks table lists each break of the
   detector; clicking a time goes there.
3. **Go from one boundary to the next** (keys above) and look at the frame
   strip around it.
4. **Correct a boundary**: click the frame that should be the break's first
   frame, then `[` (« Break start »); on its last frame, `]` (« Break end »).
   The break changed is the one that contains the frame, otherwise the
   nearest. `Ctrl+Z` undoes.
   - Break start: the first ad frame, or the short black frame before it.
   - Break end: the last frame before the show comes back.
   - A short black (2 s at most) between the ad and the show can go on either
     side: both count as exact. Stay consistent.
   - A show bumper (short branding that opens or closes the break): decide
     once whether it belongs to the break, then always do the same. This
     choice matters for markers ([Mark a bumper or credits](#mark-a-bumper-or-credits)).
     Once the rule is chosen (step 6), it is shown in the recording's header
     and on the button row (📏 « Bumpers: in the break »).
5. **Extra break**: « Delete the break ». **Missed break**: on its first frame,
   « + New break here », then `]` on its last frame.
6. **« ✓ Validate »** (`Ctrl+S` only saves). The window asks whether the show
   is **regular** (same format in every episode) or **one-off**; tick
   « special » for an episode with an unusual format. For a regular show, it
   also asks for its **validation rule**: bumpers « in the break », « in the
   show » or « no bumper », and, if credits were marked in an episode, opening
   credits « in the show » or « in the break ». The choice is asked once, then
   shown already ticked; it can be changed in « ⚙ Management » (the channel's
   shows). It does not change detection: it helps you validate every episode
   like the previous ones. A one-off show (film) has no rule. The result gives the
   detector's score on this video, for example « Detector on this video: 6/10
   exact boundaries (missed: 0 · extra: 0) »: no break missed or extra, 6
   boundaries exact to the frame, 4 to adjust (up to 30 s off).
7. The channel profile is recalibrated about 30 minutes later; the top of the
   page shows the planned time, then the score before and after.

In the test, validation took about ten minutes, marks included: all 6 breaks
were found, only 4 boundaries had to be adjusted.

### Mark a bumper or credits

A **mark** is a clip cut from the recording: bumper, credits or station ident.
It is first a **candidate**. It is only used by detection once tested and
installed as a **marker** ([Test a candidate](#test-a-candidate)). Most
bumpers don't need it: learning finds on its own those that come back with
the same sound. Mark mainly what comes back at each break with the same
picture but a different sound.

1. **« 2. Marks »** tab (key `M`).
2. Go to the bumper's first frame, click it, then **« Bumper start »**. Go to
   its last frame, click it, then `]` (or « End of the bumper »).
3. The clip is cut to the frame, with sound, and checked: « Bumper: clip of
   180 frames (3.0 s, with sound) ». It appears in the list of marks; the ×
   deletes it with its files.
4. Same for credits (« Credits start ») or a station ident. « Frame a logo »:
   draw a rectangle around the logo on the enlarged frame. « Note… »: a word
   about a frame.

**Which bumper makes a good marker?** A break marker makes the break start at
the start of the clip, or end at the end of the clip: the clip is always
counted **inside the break**. It therefore suits a bumper you cut with the
break. A bumper you keep in the show would cut a few seconds of the show.
This is what the test below shows.

**Which credits make a good marker?** Opening credits that come back
identical at the start of every episode. They help most when the detector
misplaces the start of the show, for example when the channel logo is
unstable during the opening. Installed without a role and limited to the
show, they make the programme start **at the end of the clip**: the credits
stay outside the programme. Then choose the show's rule « Opening credits: in
the break » ([Validate a recording](#validate-a-recording), step 6) and
validate the next episodes that way: your validations will match the marker.

### Test a candidate

**Without Claude, « Test » button**: in the list of marks (tab
« 2. Marks »), each bumper, credits or channel ID has a « Test » button.
The tool does in a row, in the background, what Claude does below (about 12
minutes; the top of the page follows the step, closing the page does not
stop it):

1. **show rule**: a bumper only becomes a break marker if its bumpers are
   « in the break » ([Validate a recording](#validate-a-recording), step 6);
   « in the show » stops the test, with the explanation. Credits or a channel
   ID bound the programme;
2. **search** in your validated recordings of the channel, by sound then by
   image; **settings chosen**: sound if it is never wrong, otherwise the
   image with a threshold above the best false match; limited to the show if
   only found there. The test stops, saying why, if the clip is found
   nowhere else, if its false matches look too much like the real ones, or
   if an installed marker already finds it. A **still-image** bumper (a
   title on a black background, for example) can only be recognised by its
   sound. If it is not, the test says so, and tells whether the detector has
   already learned how long the show's bumpers last: in that case, there is
   nothing to do;
3. **cross-validation**, with and without the marker; for credits, gap at
   the start of the programme in each episode where they come back;
4. **result** below the list of marks: settings, where the clip comes back,
   before → after table of each channel's profile in use, verdict.
   **« Install »** only if no channel steps back; **« Set aside »** notes it
   as set aside. When the test stops, « Test with Claude » remains possible.

With the Claude assistant ([Claude assistant](#claude-assistant-optional)):
« ✦ Claude » button, then **« Test the candidates »** (the button rather than
a question: it gives Claude the procedure). A detail can be added in the
field, for example « only the marks of My show ». Allow 10 to 20 minutes,
mostly for the cross-validation.

What Claude does, visible in the thread:

1. it measures each candidate and searches for it in your validated
   recordings, by sound and by picture;
2. it sets aside a candidate found nowhere else, or one that duplicates an
   existing marker;
3. it chooses the marker's settings (sound or picture, threshold, role, show);
4. it redoes the **cross-validation** of every channel, with and without the
   new markers, and shows the before → after table;
5. if no channel goes back, it asks « Install these markers? »; nothing is
   installed before your yes.

**Result of the test** (credits and a bumper marked in the same episode):

- **1.7 s credits: set aside.** They were only in this episode, and their
  picture looked like too many other passages.
- **3.0 s bumper: tuned**, then judged. It came back in the 3 validated
  episodes of the show, by picture only (the sound changes), always when the
  show returned after the 4th break. Settings: picture mode, threshold 0.999,
  role « pauses », show « My show ». Cross-validation:

```
WXYZ délai+modèles    198/266 -> 196/266  RECUL
Mon émission S01E10   5/10 -> 4/10
Mon émission S01E11   2/10 -> 1/10
autres chaînes        inchangées
VERDICT : RECUL — ne pas installer
```

(The command's output is in French: « RECUL » means a step back, « ne pas
installer » means do not install.)

**Why**: this bumper had been kept in the show at validation. As a break
marker, it made the break end at the end of the clip, 3 s too late. Not
installed: the mark stays a candidate, with no effect.

**Second test, opening credits** (4 s, marked in an episode of « My other
show »; the episodes already validated kept the credits in the show). The
detector placed the start of the programme 80 to 100 s too late in the 4
validated episodes. Claude found the credits by sound at the start of those 4
episodes only, then set them up in sound mode, without a role, limited to the
show. Verdict: **aucun recul** (no step back), but no extra exact boundary.
This is not a failure: with the marker, the start falls at the end of the
credits, 4 s after the validated start (where the credits were counted in the
show), instead of 80 to 100 s. A boundary 4 s off is not « exact »: look at
the gap at the start of the programme, episode by episode, instead. Installed,
with the rule « credits in the break » for the following episodes.

The other verdicts: « aucun recul » (no step back) with a gain (install, then
the profiles are recalibrated); « IMPOSSIBLE » when the cross-validation
could not judge anything, for example with no validated recording of the
channel (nothing is offered).

**Markers that are no longer used** (finished series, holiday branding):
« ⚙ Management », the channel's markers. Each marker shows when detection
last used it (« used on … »); after 60 days without use, the line points it
out (« disable it? »). Nothing is done automatically: you decide.
« Disable » puts it away without deleting it; a seasonal marker is enabled
again the next year. The date is recorded from this version on: an older
marker shows « not used yet » until it is next used.

**A marker is only used on videos of its own frame rate.** « ⚙ Management » shows
the frame rate of each marker (23.98, 25, 29.97, 50 or 59.94 frames/s). If a
channel changes frame rate, for example when going from the « mobile » to the
« heavy » profile of an HDHomeRun Extend, its former markers are left aside: your
validations rebuild the automatic ones, the others have to be marked again. A
logo template is used at every frame rate.

**Without Claude**, the same steps are done by hand, in the code folder, with
the installation's Python (the clip is named as `candidats` lists it):

```
python outil/assistant_outils.py candidats
python outil/assistant_outils.py preparer
python outil/assistant_outils.py mesurer "<dossier>/bumper_0201638-0201817.mp4" WXYZ-bumper-monemission
python outil/assistant_outils.py chercher WXYZ-bumper-monemission
python outil/assistant_outils.py regler WXYZ-bumper-monemission mode=image seuil_image=0.999 role=pauses "serie=Mon émission"
python outil/assistant_outils.py cv
python outil/assistant_outils.py installer WXYZ-bumper-monemission "<dossier>/bumper_0201638-0201817.mp4"
python matin.py --recalibrer-tout
```

Only install if the `cv` verdict is « aucun recul ».

<!-- page: utilisation/export | Using it / Ad-free export -->

## Ad-free export

Button « ⇩ Export »: conversion to H.264 (MP4 or MKV), cuts **exact to the
frame**, all audio tracks with their language, closed captions kept. The file
is then **compared frame by frame** with the original: if it differs, or if
the check itself fails, it is set aside « to check » (button
« 👁 Look », then « 📂 Move to the library »
if it is good); it is never deleted. Allow a few minutes for 30
minutes of video.

**The original, after a verified export** (button « 🗑 »): on Windows, it goes
to the Windows Recycle Bin (empty `corbeille` setting); elsewhere, or with
`corbeille` set, into a « to delete » folder (`<ENREGISTREMENTS>/_a_effacer`),
emptied after `corbeille_jours` days (7; 0: never). For a movie, its whole
folder goes (poster included); for a series, your choice of « this episode »
(emptied season and series folders included) or « the whole series ». The
ad-free copy made by the automatic cut goes with the original; another video
of the folder is never taken, nor is the export.

**Destination.** The panel offers **Emby's libraries** (read from its
configuration: name, type, folders), then the path Emby gave the recording:
`<Series (year)>/Season N/<episode>.mp4` or `<Movie (year)>/<movie>.mp4`. By
default: a library of the right type (series or movies) that already has the
show's folder. Without access to Emby's configuration (container without the
`/emby` volume), the `bibliotheques` key of `config.json`
(`[{"nom": "Series", "type": "series", "dossiers": ["/media/series"]}]`) or,
failing that, `bibliotheque` alone. Recording folders are never offered.
Before starting, the tool checks the disk, the right to write and the free
space; a missing folder is created if it follows Emby's path (new series, new
season, new movie), otherwise only after confirmation (typo?). After a
verified export, the files that come with the video are **copied**, never
overwriting those already in the library: the episode's `.nfo` and thumbnail,
the series' `tvshow.nfo` and posters and the season's, the movie's posters.
Never: `.edl` and `.srt` (their times no longer hold once the ads are
removed).

**Encoding profiles** (button « ⚙ ffmpeg profiles » of the export panel): `x264`
(processor, everywhere), `nvenc` (NVIDIA card), `qsv` (Intel Quick Sync) and
`vaapi` (Linux, AMD or Intel card; tried outside containers). By default,
« auto » takes NVENC if it starts, otherwise x264. A profile only sets the
video encoder and its options; cutting, deinterlacing and sound stay fixed (a
filter like `-vf fps=…` is refused, it would drop frames). You can change a
profile or create one: it is saved in `config.json` only after a **successful
test** (30 s exported then checked frame by frame, audio tracks and captions
included). If a profile's encoder no longer starts (driver, container without
a card), or if the conversion produces no frame for 10 minutes (frozen
encoder), the export starts over once with x264 and says so.

### Using the graphics card (optional)

The graphics card is only used for **exports and the automatic cut**: it makes
the conversion faster and relieves the processor. Analyzing recordings does
not need it. Without a card, everything works with x264.

The detector configures nothing itself: in a container (Docker, LXC/LXD),
**it is up to you to give the card to the container**. The detector then uses
it if the encoder starts.

What is needed, depending on the card (adapt it to your system, see the
documentation of Docker, LXD or your card):
- **NVIDIA**: the NVIDIA driver and the *NVIDIA Container Toolkit* on the host,
  then the card reserved for the container (example in a comment in
  `docker-compose.yml`). Profile `nvenc`.
- **AMD or Intel, on Linux**: the `/dev/dri` device given to the container,
  with the right to use it (`render` or `video` group); with Docker, the image
  built with `VAAPI=1` in `.env` (VA-API drivers). Profile `vaapi`.
- **Docker on Windows (WSL2)**: an NVIDIA card can in principle be used; an
  Intel or AMD card, in practice not (WSL2 does not provide `/dev/dri`).

**What was tried**: NVENC and QSV outside containers (Windows), VA-API in an
LXD container (Linux, integrated AMD card). **Not tried**: the card in a Docker
container, NVIDIA in a container, Intel in a container.

**Check that it works** (in all cases): export panel, « ⚙ ffmpeg profiles »,
choose your card's profile, « Test (30 s) ». If the encoder
« does not start », the container does not see the card or a
driver is missing. If the test succeeds, save this profile as the default
profile (and in `coupe_profil` for the automatic cut). « auto » only takes
NVENC on its own; for VA-API or QSV, you must choose the profile.

## Automatic cut

Optional, `coupe_auto` setting in `config.json`: after a
recording is analyzed, a new video is made right away, without waiting for
the validation: an ad-free copy, or a chaptered copy. One choice at a time.
- `"non"` (default): nothing.
- `"a_cote"`: `<name> - sans pub.mp4` next to the original (suffix:
  `coupe_suffixe`). The original, its `.edl` and the validation stay usable.
- `"remplacer"`: the copy takes the original's place (`<name>.mp4`); the
  original, its `.edl` and its `.VPrj` go to the Recycle Bin (or to the « to
  delete » folder). The recording can then no longer be validated in the tool,
  unless the original is recovered.
- `"chapitre"`: nothing is cut. `<name> - chapitres.mkv` next to the original
  (suffix: `chapitre_suffixe`): the same
  video, copied without re-encoding (a few minutes for an hour, mostly to read
  the time of each frame), with a chapter at the start of each segment of the
  show (see below).

Only the breaks of the `.edl` are cut: the sure breaks, trimmed a few seconds
inward when a boundary is doubtful (better keep a little ad than cut the
show). A sure or probable boundary is written as is. Likewise, a final break that
starts before the scheduled end time is only cut from that time on, unless its
start is sure, probable or confirmed by Claude. If the
recording has already been validated, its validated cuts are
used. The copy is checked frame by frame; if it fails, it is left
« to check » and the original is not touched. Encoding profile:
`coupe_profil`, otherwise the export's.

### Ad-free copy and validation

With `"a_cote"`, the copy follows the `.edl` of
the moment, which is cautious. When you later validate different cuts,
« ✓ Validate » asks what to do with the copy: « Redo »
(new copy with the validated breaks, checked, then the old one goes to the Recycle Bin),
« Delete » (the validated `.edl` is enough to skip ads in Emby) or
« Keep ». The last choice is remembered. If the old copy is open
(playing in Emby), the new one waits up to 30 minutes, then stays aside,
named `.a-remplacer.mp4`, in `_export_outil`.

### Chaptered copy

With `"chapitre"`: to watch the recording in Emby and skip
the ads yourself. The chapters are named « Margin » (before the show), then
« Segment 1 », « Segment 2 »… Each one starts at the end of a break, to the
frame; the ad is at the end of the chapter before it. When an ad starts,
« next chapter » takes you to the start of the next segment, never into an
ad: one press is enough. Careful: during the show, the same button skips the
rest of the current segment.
- The copy has its own `.edl`, kept up to date with the original's (also when
  you validate). With ComSkipper (or Emby 4.11), the ad is therefore also
  skipped on its own; if the skip is late, the next chapter catches up.
- The copy follows the `.edl` of the moment. At validation, if the validated
  breaks differ, « ✓ Validate » asks what to do with it: « Redo » (in the
  background, a few minutes; it replaces the old one in one step),
  « Delete » (Recycle Bin; the validated `.edl` is enough to skip ads in
  Emby) or « Keep » (its chapters stay those from before the validation). The
  last choice is remembered, separately from the ad-free copy's. If the old
  copy is open (playing in Emby), the new one waits up to 30 minutes;
  otherwise the old one is kept, and validating again later is enough.
  If you plan to export and then delete the original, « Delete » (or
  « Keep ») avoids making a copy for nothing.
- Each chapter is checked in the copy, frame by frame; a misplaced copy is
  not kept.
- It takes as much space as the original. It goes with the original when you
  send it to the Recycle Bin after the export; it is never copied to the
  library.

<!-- page: utilisation/assistant | Using it / Claude assistant -->

## Claude assistant (optional)

**The tool works entirely without it.** Detection, validation, learning
(profiles, show templates, fixed-length bumpers, bumpers' sound fingerprints,
known ads), export and automatic cut don't use it. A separate option, off by
default, has Claude review the uncertain boundaries:
[Claude's help with detection](#claudes-help-with-detection-optional).

It can be useful in a few cases, from the « ✦ Claude » button. It answers in
the [interface language](#interface-language).

| Task | When to use it | Without it |
|---|---|---|
| **Test the candidates** | You marked a bumper or branding that learning does not find on its own (especially those whose sound changes, recognizable only by the picture). It turns it into a marker, checks that no channel gets worse, then asks for your approval before installing it. | The mark's « Test » button runs the same test, without Claude ([Test a candidate](#test-a-candidate)); or, by hand: `measure.py` on the clip, `outils/repere.py`, `outils/cv.py`, copy into `reperes/`. |
| Explain the validation | Understand why the detector got a recording wrong. | The breaks table already shows the differences. |
| Examine an export « to check » | Find out if it is a false alarm. | « 👁 Look » shows the joins. |
| Free questions | About the project's scores, rules, markers. | — |

**To turn it on**: [Connect Claude](#connect-claude-optional), with a subscription or
an API key.

**Cost and security**: each task counts against the subscription, or is billed
to the key (order of magnitude: a few tens of cents for a question, more for
« Test the candidates »). Set a spending limit in Anthropic's console. The
assistant reads the detector's files, never touches the videos, and asks for
your approval before any change; but anyone who signs in to the tool can start
it.

## Claude's help with detection (optional)

**Off by default.** Once turned on, it reviews the boundaries the detector is
not sure about, right after each detection, before the `.edl` and the `.VPrj`
are written. It does not depend on the « ✦ Claude » button.

**What it does**
- At most **8 boundaries per hour of video** (at least 8, 16 for a 2-hour film),
  doubtful or likely, never the sure ones. For each one, Claude (Opus model) receives frames taken around the
  boundary, at several possible positions.
- If none of these positions fits, it searches **wider**: 48 frames spread over
  several minutes, then precise positions at the place it found.
- **Start of the programme**: if the detector finds none, or places it far from
  the scheduled time, Claude looks for it around that time, based on the padding
  of the Emby timer (3 minutes, 0…), then a little further if the
  programme is delayed. If it is already running when the file starts, nothing changes.
- It also receives an **example sheet**: frames from another recording you
  validated, of the same show if possible, otherwise of the same channel; and
  the show's validation rule (bumpers, credits), if you chose one.
- **First recording of a channel**: there is no example yet, and Claude judges
  without it. Test on 11 recordings from 7 channels, treated as if nothing had ever
  been validated: 103 exact boundaries out of 131, instead of 74, and no good
  boundary moved. Your first validation then gives it its example.
- A boundary is moved only if Claude says it is **sure** and the break stays
  consistent. It adds no break, except the one before the programme.
- If the boundary it finds reaches a neighbouring break, the breaks are **merged or
  corrected**: the detector sometimes splits one break in two.
- If it sees no real boundary **at either end** of the same break, it is
  marked « suspect »: left out of the `.edl`, so never skipped in Emby, but kept
  in the tool for your validation. Out of 257 breaks checked, 2 were in this case,
  both false.
- A break **shorter than usual** is normally left out of the `.edl`. It is still written there if
  Claude is sure of both its ends, and it lasts at least 2 minutes and at least half
  of the channel's shortest validated break. Mostly useful while the channel has only
  one or two validated recordings.
- In the tool, a moved boundary is ◆ likely, with « Claude » as its origin on
  hover. You validate as usual.

**What it brings, what it costs**

| | Without Claude | With Claude |
|---|---|---|
| Exact boundaries (45 validated recordings, 408 boundaries) | 333 (82%) | 362 (89%) |
| Boundaries to correct at validation | 75 | 46 |
| Extra time, recent desktop computer (12 cores) | — | 30 seconds to 6 minutes, depending on the number of doubtful boundaries |
| Extra time, small processor (4 cores, 8 threads) | — | about 5 minutes for 7 boundaries, longer than measuring the video (3 min 20 s for a 30-minute show) |
| Claude subscription (measured with Pro) | — | 0.04 to 0.085% of the 5-hour window per question |
| API key (measured in December 2026) | — | about US$0.024 per question, US$0.13 per recording |

- **Benefit**: 19 recordings better, 1 worse, 25 the same. Fewer corrections at
  validation, and a more accurate `.edl` if you watch before validating.
- **Where the cost comes from**: Claude thinks at Anthropic, but your machine
  prepares its sheets. The video has to be decoded around each boundary: the
  processor is very busy during this step. It runs at low priority (Emby comes
  first) and stops after 10 minutes; boundaries not reviewed by then stay as
  the detector placed them.
- **The Pro plan is enough.** A recording takes 4 questions on average, that is
  0.2 to 0.3% of the 5-hour window: little for a family's use of Emby. A
  long film on a channel still little known takes more (up to 24 boundaries for
  3 hours, and wider searches). This usage
  adds to everything else you do with Claude.
- **With an API key**, each question is billed: US$0.91 for 7 recordings and
  about 38 questions, that is US$4 a month for one recording a day, US$12 for
  three. This is an estimate: the amount depends on the number of doubtful
  boundaries and on Anthropic's prices. If you already have a subscription, it
  avoids this bill.
- **Nothing to judge, nothing to pay**: with no doubtful boundary and a start of
  the programme close to the scheduled time, no question is asked.

**It is worth it** if you often watch before validating, or if the detector still
hesitates on your channels. **It brings little** if almost all your boundaries are
already sure, or if the machine is small and also converts videos for playback at
the same time.

**To turn it on**: [Connect Claude](#connect-claude-optional), on Ubuntu, on Windows or
with Docker.

**Out of credit, no answer after 2 minutes, or an error**: detection finishes
without Claude, with a message in the log; it will ask again at the next
recording.

**What is sent to Anthropic**: frames from the recording and from the example
sheet, and the show's rule; never the video or the sound.

<!-- page: utilisation/scripts | Using it / Custom scripts -->

## Custom scripts (optional)

The detector can run **your own Python script** at the end of a step, like
Emby's post-processing. For example: copy a file elsewhere, keep a list, or call
your own program.

**A script present in the `scripts` folder, under the right name, is run.
Otherwise, nothing happens.** There is no setting to turn on.

| Script | When it runs |
|---|---|
| `apres_analyse.py` | at the end of a recording's analysis, successful or not, once the automatic copy is finished |
| `apres_validation.py` | after « ✓ Validate »; if you chose to redo the copy, once it is finished |
| `apres_export.py` | after an export that was checked and moved to its destination, or an export « to check » that you accepted |

**Warning**: a script has the same permissions as the detector, including
deleting videos. Only put code you understand in it, and try it on copies
first.

### Turning a script on

The `exemples_scripts` folder holds a template for each step. The detector never
runs that folder: the template must be copied into `scripts`. Example with
`apres_export.py`:

1. **Copy the template.**

   Ubuntu:

   ```sh
   cd /opt/detecteur
   sudo mkdir -p scripts
   sudo cp exemples_scripts/apres_export.py scripts/
   ```

   Windows, in PowerShell as administrator:

   ```powershell
   cd "C:\Program Files\Detecteur"
   mkdir scripts -Force
   copy exemples_scripts\apres_export.py scripts
   ```

   Docker, from `detecteur/docker` (the `scripts` folder is then in your data):

   ```sh
   docker compose exec detecteur mkdir -p /donnees/scripts
   docker compose exec detecteur cp exemples_scripts/apres_export.py /donnees/scripts/
   ```

2. **Try it** on a recording. The script is really run, right away, and what it
   prints appears on the screen.

   Ubuntu:

   ```sh
   cd /opt/detecteur && sudo -u emby env HOME=/var/lib/detecteur .venv/bin/python scripts_usager.py essayer export "<video>"
   ```

   Windows, in the same window:

   ```powershell
   .venv\Scripts\python.exe scripts_usager.py essayer export "<video>"
   ```

   Docker (video path as seen from the container, `/enregistrements/…`):

   ```sh
   docker compose exec detecteur python scripts_usager.py essayer export "<video>"
   ```

   For the other scripts, replace `export` with `analyse` or `validation`.
3. **Check**: « ⚙ Management » shows the list of active scripts.

To turn a script off, rename it or remove it from the `scripts` folder.

### Changing a script

As is, a template only writes one line to the log. **Change your copy in
`scripts`**, never the template: an update replaces `exemples_scripts`, but does
not touch `scripts`.

Each template is its own manual: it lists every parameter received (video,
channel, show, breaks, copy, exported file…), with an example for each, then a
few ideas in comments. To turn an idea on, remove the `#` at the start of its
code lines and put in your own folders.

If you prefer a `.bat`, PowerShell or bash, the Python script can simply call
it:

```python
import subprocess
subprocess.run([r"C:\Mes scripts\mon_script.bat", infos["video"]], check=True)
```

Your `.bat` then receives the video path in `%1`. The templates also show the
line for PowerShell and for bash.

### Good to know

- **Log**: what the script prints, and its errors, go to the
  [day's log](#troubleshooting), `YYYY-MM-DD_detecteur.txt`.
- **No effect on the detector**: a slow or failing script changes neither the
  breaks nor the detector's files, unless your script changes them itself.
- **Duration**: it is stopped after 30 minutes.
- **It may run more than once** for the same recording, for example if you
  validate it again.
- **Uninstalling**: on Ubuntu and Windows, your scripts are copied into the data
  folder before the code is removed.

<!-- page: reference/depannage | Reference / Troubleshooting -->

## Troubleshooting

| Symptom | Where to look |
|---|---|
| The page does not answer | `docker ps`, `docker logs detecteur`; on WSL, is Debian running (`wsl -l -v`)? |
| « Aucun mot de passe défini » (no password set) | `MOT_DE_PASSE_FICHIER` on the first start, or `outil/acces.py definir` |
| No analysis after a recording | `<DONNEES>/demandes/` (request waiting? in `echecs/`?), the day's log. An interrupted analysis (Emby restarting during its post-processing, machine turned off) stays in `en_cours/`: the tool takes it up again by itself within 2 minutes; after 2 interruptions, it goes to `echecs/` |
| « Video file not found » | `CHEMINS` ([Paths](#paths)) |
| Frames unavailable in the page | recording damaged or moved; the log gives the cause |
| Export « to check » | « 👁 Look »: the joins in red show where |
| The page shows names like `liste.compte` instead of text | the tool was not restarted after an update: restart it (service, scheduled task or container) |
| The page is not in the right language | `langue` setting ([Interface language](#interface-language)), then restart the tool |
| Log: « Transition templates learned at another frame rate… : ignored » or « Markers of another frame rate… not used » | the same channel comes at two frame rates (29.97 and 59.94 frames/s): a transcoding tuner (« mobile » profile of an HDHomeRun Extend), two sources for the channel, videos copied from another installation. Detection goes on, a little less precise at the boundaries. Keep one format per channel |

The day's log, `AAAA-MM-JJ_detecteur.txt` (YYYY-MM-DD): in Emby's log folder
(direct installation; on Ubuntu `/var/lib/emby/logs`), otherwise in
`<DONNEES>/journaux`. Versions at startup (Docker): the first line of
`docker logs detecteur`.

<!-- page: reference/securite | Reference / Security -->

## Security

- The page requires a password as soon as it is open to the network; it
  **refuses to start** without a password set.
- It does **not do HTTPS** by itself: before opening the port to the network
  (`PUBLIER=0.0.0.0`), put an HTTPS proxy in front (Caddy, nginx, Traefik), or
  provide a certificate (`DETECTEUR_TLS_CERTIFICAT`, `DETECTEUR_TLS_CLE`).
  **Never expose it to the Internet without an HTTPS proxy.**
- A single account, without access levels: whoever signs in can do everything,
  including putting originals « to delete ».

<!-- page: reference/entretien | Reference / Backup and update -->

## Backup, update, uninstalling

Installation without Docker ([Ubuntu](#ubuntu-without-docker), [Windows](#windows-without-docker)): update and uninstall with the script,
see those pages. What follows applies to Docker.

- **Backup**: the `DONNEES` folder contains everything that was learned
  (validations, profiles, markers, password). Copy it with the container
  stopped (`docker compose stop`).
- **Update**: `sh installation/docker.sh --update` (see
  [Docker: with the script](#docker-with-the-script)), or replace the code with the
  new archive (keep `.env` and `DONNEES`), then `docker compose up -d --build`. The build refuses an FFmpeg
  version from a series other than the one that was checked; see
  `outils/comparer_mesures.py` to compare measurements before forcing it.
- **Uninstalling**: `docker compose down`, then delete the image
  (`docker rmi detecteur:local`) and, if wanted, `DONNEES`. Remove the
  post-processing program in Emby. The `.edl` files next to the videos stay.

<!-- page: reference/licences | Reference / Licenses -->

## Licenses

The detector is in the **public domain** (*Unlicense*, file `LICENSE`):
anyone may use, copy, modify and redistribute it, without conditions and
without warranty. The software in the Docker image keeps its own license: see
`LICENCES-TIERS.md`. **Never share** the `reperes`, `mesures`, `verites` or
`pubs` folders: they contain excerpts and measurements of the broadcasters'
programs.

This project is independent: it is not affiliated with, sponsored or endorsed
by Emby LLC. Emby is a trademark of its owner; the name is used only to say
which media server the detector works with.
