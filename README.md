# LiveTV Ad Detector · Détecteur de pubs pour la télé enregistrée

*Ad break detection for TV recordings, with Emby integration. · Détection des pauses publicitaires des enregistrements de télé, intégrée à Emby.*

**English** — Finds the ad breaks in Emby TV recordings and writes, next to each
video, an `.edl` file that Emby uses to offer *skip ad*. A web page lets you
validate the breaks to the exact frame; each validation teaches the detector
the habits of the channel. The same page can export an ad-free copy.

Tested with North American over-the-air recordings (ATSC). It should work with
other Emby recordings (DVB, IPTV…), but those formats have not been tested.

- **Guide**: [website](https://livetv-ad-detector.reneboulard.com/en/), easier to read, in tabs
  (installation, use, troubleshooting) · also in this repository: [GUIDE.en.md](GUIDE.en.md) · [API](API.en.md)
- **Download**: [Releases](../../releases/latest) — the code archive, `SHA256SUMS`,
  its signature `SHA256SUMS.sig` and the public key `signataires`.
  Verify before installing (see the guide, *Verify and extract the archive*).

**Français** — Repère les pauses publicitaires des enregistrements d'Emby et
écrit, à côté de chaque vidéo, un fichier `.edl` qu'Emby utilise pour proposer
de **passer la pub**. Une page web permet de valider les pauses à l'image près ;
chaque validation apprend au détecteur les habitudes de la chaîne. La même page
exporte une copie de la vidéo sans les pubs.

Essayé avec la télévision nord-américaine captée en ondes (signal ATSC). Il
devrait fonctionner avec d'autres enregistrements d'Emby (DVB, IPTV…), mais ces
formats n'ont pas été essayés.

- **Guide** : [site web](https://livetv-ad-detector.reneboulard.com/fr/), plus facile à lire, en onglets
  (installation, utilisation, dépannage) · aussi dans ce dépôt : [GUIDE.md](GUIDE.md) · [API](API.md)
- **Téléchargement** : [Releases](../../releases/latest) — l'archive du code,
  `SHA256SUMS`, sa signature `SHA256SUMS.sig` et la clé publique `signataires`.
  Vérifier avant d'installer (voir le guide, « Vérifier et décompresser l'archive »).

## Signature · Signature

Signing key fingerprint · Empreinte de la clé de signature :

```
SHA256:rhgwt8UI4Xj83+UG369HpQ9W3UObdE/GkSspKmiuu3A  detecteur@publication (ED25519)
```

```sh
cut -d" " -f3- signataires | ssh-keygen -lf -    # same fingerprint / même empreinte
ssh-keygen -Y verify -f signataires -I detecteur@publication -n detecteur -s SHA256SUMS.sig < SHA256SUMS
sha256sum -c --ignore-missing SHA256SUMS
```

## Licence · License

Public domain ([Unlicense](LICENSE)). Third-party components (FFmpeg in the
Docker image, numpy…): [LICENCES-TIERS.md](LICENCES-TIERS.md).
Domaine public ([Unlicense](LICENSE)). Composants tiers : [LICENCES-TIERS.md](LICENCES-TIERS.md).

## Emby

This project is independent: it is not affiliated with, sponsored or endorsed by
Emby LLC. Emby is a trademark of its owner; the name is used only to say which
media server the detector works with.

Ce projet est indépendant : il n'est ni affilié à Emby LLC, ni commandité ou
approuvé par elle. Emby est une marque de son propriétaire ; le nom ne sert qu'à
indiquer avec quel serveur multimédia le détecteur fonctionne.
