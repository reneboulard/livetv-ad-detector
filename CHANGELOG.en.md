# Changes

What changed since the last official version, in short. The full list for
each version is in its notes on GitHub (Releases).

## Since the last version (bab8281)

- Added: date each marker was last used (⚙ Management), with « disable it? » after 60 days unused
- Added: « Test » button for candidates (bumper, credits, channel ID), without Claude
- Added: validation rule per show (bumpers and opening credits), asked at « ✓ Validate »
- Added: Claude's help with detection for uncertain boundaries (optional, off by default)
- Added: what your validations bring, at « ✓ Validate » and per channel in ⚙ Management (corrections needed with and without them)
- Added: ⚙ Management, validated recordings by show and date, with the time in error (minutes and %)
- Fixed: the score given at « ✓ Validate » ignored the show's learned bumper and a new channel's default logo delay
- Guide: « Step-by-step examples » page; opening credits as a marker for the start of the programme
- Guide: test versions (« Pre-release ») on GitHub
- Guide: trial on a Raspberry Pi 5 (4 cores, 4 GB) and its caveats
- Fixed: the Claude assistant's « Test the candidates » always failed (incomplete working copy)
- Fixed: the page could keep an old version of its scripts in the browser
- Fixed: detection crashed when the same channel came at two frame rates (29.97 and 59.94 frames/s, for example with a transcoding tuner)
- Fixed: an interrupted analysis (Emby restarting during its post-processing, machine turned off) is taken up again by the tool within 2 minutes, instead of waiting for the next recording
- Fixed: no break detected when a neighbouring show's name starts with the recorded show's name (« Title » and « Title: The Sequel »), on a channel that only broadcasts show names
- Added: Claude's help, start of the programme looked for around its scheduled time when the detector does not find it, based on the Emby padding
- Added: Claude's help from the first recording of a channel, without a validated example
- Added: Claude's help, a break with no real boundary at either end is « suspect », left out of the `.edl`
- Fixed: Claude's help, a sure answer that reached a neighbouring break was refused; the breaks are now merged or corrected
- Added: the end of the programme is cut in the `.edl` only from the scheduled time on, unless the boundary is sure or confirmed by Claude
- Added: Emby padding shown in gray on the timeline
- Added: Docker, Claude subscription token and help with detection can be set in `docker/.env`
- Fixed: « ✓ Validate » window taller than the screen, its content scrolls and its buttons stay visible
- Fixed: Docker on Windows (WSL), the `demande.ps1` script created by the installation pointed to a wrong folder
- Fixed: usual start and end of a show were wrong after a change of recording padding
- Fixed: frames not found in a recording that lost more than 20 seconds (bad reception), in the tool and for Claude's help
- Fixed: a marker is now used only on videos of its own frame rate (channel received at two frame rates); frame rate shown in Management
- Changed: the chaptered copy is named « - chapitres.mkv » (`chapitre_suffixe` setting), with its own `.edl`, so you can tell it apart in Emby
- Fixed: deleting a copy made by the detector left its `.nfo` file behind
- Fixed: channel whose frame rate changes during the broadcast (24 and 29.97 or 59.94 frames/s): wrong times in the `.edl`, frames not found in the tool and needless repair
- Fixed: guide display (numbered steps restarting at 1, code blocks pulled out of their step)
