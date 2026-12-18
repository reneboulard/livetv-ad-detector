<!-- page: reference/api | Reference / API -->

# Ad detector API for external applications

API version: **1**. It is meant for applications that want to drive or query
the detector without going through its web tool: an Emby plugin, a chat agent,
a script. The detector depends on none of them: it works entirely without them
(Emby post-processing, `scripts_emby/demande.sh` or `demande.ps1`, web tool).

> This is the English version of `API.md`. Field names and field values (for
> example `etat`: `à valider`, confidence `sûre`) are **identifiers that stay in
> French** whatever the interface language: they are part of the contract.
> Error messages follow the client's language (`Accept-Language`), French by
default.

## Principles

- **Read and analysis requests only.** No route of this API validates a break,
  installs a marker, removes a reviewed recording or deletes a file. Those
  actions stay with the web tool (session opened with the password).
- **Fast.** The routes read what the post-processing has already written
  (records, measurements, profiles). No detection is run again during a call.
- **Stable.** Within one API version, a field is never removed or renamed, and
  its meaning does not change. Fields may be added: a client must ignore those
  it does not know. An incompatible change would bump `api` to 2.

## Address and authentication

Address: the web tool's, for example `http://server:8765` (the detector's
`ecoute` and `port` settings). All responses are JSON (UTF-8).

**API token**, in the header of each request:

```
Authorization: Bearer <token>
```

Creation, on the detector's machine (the token is shown only once; only its
hash is kept in `acces.json`):

```
python outil/acces.py jeton <name> --portee analyser,lecture
python outil/acces.py jetons            # list: name, date, scopes
python outil/acces.py retirer <name>    # removes the tokens with this name
```

| Scope | Opens |
|---|---|
| `analyser` | `POST /api/v1/analyser` (and the old route `POST /api/analyser`) |
| `lecture` | `GET /api/v1/enregistrements`, `/api/v1/resume`, `/api/v1/file`, `/api/v1/chaines` |

A token without `--portee` only has `analyser` (like tokens created before
scopes existed). `GET /api/version` answers any valid token.

When the tool only listens on `127.0.0.1` without a password (local development
installation), no authentication is required and the host name must be
`localhost` or `127.0.0.1`.

**Errors**: body `{"erreur": "<message>"}`; the message follows the client's language (`Accept-Language`).

| Code | Meaning |
|---|---|
| 400 | invalid request (video outside the recording folders, not found…) |
| 401 | no token, unknown token, or route reserved for the web tool |
| 403 | valid token without the requested scope |
| 404 | unknown recording or route |
| 500 | internal error (details in the message) |

## Routes

### `GET /api/version`

```json
{"api": 1, "application": "detecteur",
 "fonctions": ["analyser", "enregistrements", "resume", "file", "chaines", "doublons"],
 "portees": ["analyser", "lecture"]}
```

`portees`: the scopes of the token used (absent with a web tool session). A
client checks `api` and the presence of a function before using it.

### `POST /api/v1/analyser` (scope `analyser`)

Requests the analysis of a finished recording: measurement, detection, `.edl`,
then automatic cut if it is turned on in the detector.

```json
{"video": "/var/lib/emby/data/livetv/recordings/Série/Season 1/Épisode.ts",
 "chaine": "WXYZ-DT", "canal": "2.1", "source": "my-app", "forcer": false}
```

- `video` (required): path **as Emby sees it**. The detector converts it with
  its `chemins` setting; it must fall within its `enregistrements` or `archive`
  folders.
- `chaine`, `canal`: Emby's channel name and number (`{channelname}`,
  `{channelnumber}`). The call sign (`WXYZ`) is taken from them.
- `source` (optional): the client's name, written in the history.
- `forcer` (optional): process even if the video was just requested.

Response:

```json
{"ok": true, "doublon": false, "etat": "en attente", "demande": "20261211-062912-4abeef"}
```

- The request enters the queue; processing starts right away in the background
  (one at a time; the others wait their turn). Allow 5 to 15 min for 1 h of
  recording, plus the cut if it is turned on.
- **Duplicates**: if the same video is already waiting, running, or was
  processed successfully less than 10 minutes ago, nothing is added:
  `"doublon": true`, `etat` (`en attente` waiting, `en cours` running,
  `terminée` finished) and the existing request's identifier. Two triggers
  (Emby post-processing and a plugin) therefore make only one processing.

### `GET /api/v1/enregistrements` (scope `lecture`)

Optional parameters: `etat` (exact value, see below), `chaine` (start of the
call sign, `WXYZ`), `limite` (50 by default, 500 at most). Most recent first.

```json
{"enregistrements": [
  {"nom": "Série S01E02 Le titre", "chaine": "WXYZ",
   "groupe": "Série", "etat": "à valider", "date": "2026-12-10 16:03",
   "video_presente": true}]}
```

`etat`: `à valider` (to validate), `validé, à intégrer` (validated, to
integrate), `intégré` (integrated), `modifié depuis l'intégration` (changed
since integration), `vidéo absente` (video missing). `nom` is the identifier to
give to the other routes.

### `GET /api/v1/resume?nom=…` or `?video=…` (scope `lecture`)

Summary of a recording. `video` accepts the path as seen by Emby.

```json
{"nom": "Série S01E02 Le titre", "chaine": "WXYZ", "canal": "2.1",
 "video": "/var/lib/emby/…/Série S01E02 Le titre.ts",
 "video_presente": true, "duree": 3596.9, "detecte_le": "2026-12-10T16:03:39",
 "profil": "aucun", "etat": "validé, à intégrer",
 "pauses_detectees": [
   {"debut": 589.606, "fin": 769.619, "duree": 180.01, "dans_edl": true,
    "edl": [589.606, 769.619], "suspecte": false, "raisons": [],
    "confiance": ["sûre", "probable"]}],
 "pauses_validees": [{"debut": 591.608, "fin": 772.605, "duree": 181.0}],
 "minuterie": {"pre": 0.0, "post": 0.0, "debut": "2026-12-10T19:00:00.0000000Z",
               "fin": "2026-12-10T20:00:00.0000000Z", "nom": "Série",
               "film": false, "serie": true, "nouvelles": false, "jeunesse": false},
 "coupure": {"etat": "fait", "mode": "a_cote", "profil": "vaapi",
             "fichier": "/var/lib/emby/…/Série … - sans pub.mp4",
             "verification": {"ok": true, "images_attendues": 166798, "images_exportees": 166798}},
 "lien": "http://server:8765/#nom=S%C3%A9rie%20S01E02%20Le%20titre"}
```

- Times in seconds from the start of the file; a break is `[debut, fin[`
  (start included, end excluded).
- `pauses_detectees`: all the detector's breaks. `dans_edl`: written in the
  `.edl` (a **suspicious** break, `suspecte`, is kept out of the `.edl`, with its
  `raisons`, in French); `edl`: the bounds actually written (a doubtful boundary
  is moved inward by a few seconds), `null` outside the `.edl`. `confiance`:
  level of the start and of the end (`sûre` sure, `probable` likely, `douteuse`
  doubtful, `bord` for the start or end of the file).
- `pauses_validees`: breaks corrected by the user, `null` if nothing is
  validated. When they exist, they are the ones that count.
- `minuterie` (Emby timer) and `coupure` (automatic cut): `null` when the
  information is missing. `coupure.etat`: `fait` (copy checked), `à vérifier`
  (copy kept aside, to look at), `refus` or `rien` (with `raison`).
  `coupure.mode`: `a_cote` or `remplacer` (ad-free copy), or `chapitre` (`.mkv`
  copy without re-encoding, nothing cut; `chapitres`: `[title, start in s in
  the copy]`, and `verification` counts the chapters read back and the exact
  segment starts).
- `lien`: opens the recording in the web tool (validation is done there, to the
  frame).

### `GET /api/v1/file` (scope `lecture`)

```json
{"en_attente": [{"id": "…", "video": "…", "chaine": "WXYZ-DT", "source": "my-app"}],
 "en_cours": [],
 "echecs": 0,
 "recents": [{"id": "…", "video": "…", "recue": "2026-12-11T06:29:12",
              "debut": "2026-12-11T06:29:12", "fin": "2026-12-11T06:41:03",
              "resultat": "ok"}]}
```

The processing queue: `en_attente` waiting, `en_cours` running, `echecs`
number of failures. `recents`: the last 20 finished requests, most recent
first; `resultat`: `ok` or `echec` (failure); a `doublon` field (date) shows
that a duplicate request arrived in the meantime.

### `GET /api/v1/chaines` (scope `lecture`)

Learning status per channel (cross-validation on the reviewed recordings).

```json
{"chaines": [
  {"chaine": "WXYZ", "profil": "délai+modèles", "revisions": 32,
   "limites_exactes": 181, "limites": 256, "pauses_manquees": 4,
   "pauses_en_trop": 10, "mis_a_jour": "2026-12-10"}]}
```

`revisions`: number of reviewed recordings; `limites_exactes` out of `limites`:
boundaries exact to the frame; `pauses_manquees`, `pauses_en_trop`: missed and
extra breaks; `mis_a_jour`: last recalibration.

## Old route

`POST /api/analyser` (token with the `analyser` scope) is still available and
behaves like `POST /api/v1/analyser`.

## Example

```
curl -s -H "Authorization: Bearer $JETON" http://server:8765/api/version
curl -s -H "Authorization: Bearer $JETON" -H "Content-Type: application/json" \
     -d '{"video": "/var/lib/emby/data/livetv/recordings/Film (2024)/Film (2024).ts", "chaine": "WABC-DT", "canal": "10.1", "source": "essai"}' \
     http://server:8765/api/v1/analyser
```

## Security

- Keep the token secret (the client's settings file, readable by it alone). A
  compromised token is removed with `acces.py retirer <name>`.
- Without HTTPS, the token travels in clear text on the local network: prefer
  an HTTPS proxy (Caddy, nginx) or `tls_certificat`/`tls_cle`, see
  [Security](GUIDE.en.md#security).
- The detector only accepts videos from its recording folders: a request cannot
  make it read any other file.
