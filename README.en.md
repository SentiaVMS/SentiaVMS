**English** | [Italiano](README.md)

# SentiaVMS

**Home video surveillance that runs entirely on your Mac.** SentiaVMS reads your cameras over your home network,
recognises people, vehicles and animals with AI models that run on the Mac, and only alerts you when it matters: a
stranger on the property, or a camera that has been blinded. No video leaves your home, no subscription, no
manufacturer's cloud.

The app and the manual are in English and Italian: choose the language in Settings › General › Language.

📘 **[User manual (PDF)](manuale/en/SentiaVMS_Manual.pdf)** ([Italiano](manuale/SentiaVMS_Manuale.pdf)) ·
⬇️ **[Download SentiaVMS](../../releases)** ·
🐞 [Report a problem](#problems-and-reports) · 💛 [Support the project](#supporting-the-project)

![How SentiaVMS works: from the cameras to the alerts, all on the Mac](manuale/illustrazioni/come_funziona.png)

## What it does

| | |
|---|---|
| **Cameras on your local network** | RTSP and ONVIF from more than 40 brands (Hikvision, Dahua, Reolink, TP-Link Tapo, EZVIZ, Tuya / Smart Life, Foscam, Imou, Axis…), without going through the manufacturer's cloud. Automatic search for cameras on the network. |
| **Alerts only for what matters** | “Stranger on the property”: a person confirmed by a second check, inside an area you draw, and not recognised as family. “Camera blinded or covered”. |
| **Where they arrive** | Telegram (photo, video and buttons), announcements on Alexa Echo devices, Tuya alarm panel, automations with Tuya and Shelly lights and plugs. |
| **Learns who belongs** | Family, neighbours, vehicles (also from the number plate) and animals that you classify no longer trigger needless alerts. |
| **Forensic analysis** | An archive of people, vehicles, animals and objects; habits and days out of the ordinary; evidence to keep. |
| **Assistant** | A chat in the app that answers questions about events with tables, charts, images and videos. It also knows the manual. |
| **Presence simulation** | Shelly lights switched on and off in the evening, differently every day. |
| **MCP server** | Connect Claude or another AI assistant to your surveillance data, with permissions you choose. |

![Live view](manuale/immagini/live.png)

<table>
<tr>
<td><img src="manuale/immagini/eventi.png" alt="Events and recordings"><br><sub>Events and recordings</sub></td>
<td><img src="manuale/immagini/da_classificare.png" alt="Forensic analysis"><br><sub>Forensic analysis: who went by</sub></td>
</tr>
<tr>
<td><img src="manuale/immagini/avvisi.png" alt="What alerts you"><br><sub>What alerts you, camera by camera</sub></td>
<td><img src="manuale/immagini/assistente.png" alt="Assistant"><br><sub>The assistant in the chat</sub></td>
</tr>
</table>

<sub>The images show an imaginary home. Screenshots are from the Italian version of the app.</sub>

## What you need

| | |
|---|---|
| Mac | Apple silicon (M1 or later) |
| Memory | **24 GB or more** with the light model (32 GB to also use the assistant chat); **96 GB or more** with the full model, the most accurate one, which takes about 60 |
| macOS | 14 or later |
| Disk space | About 12 GB for the models with the light model, about 62 GB with the full one, plus the recordings |
| Cameras | At least one IP camera reachable on your home network (RTSP / ONVIF) |

## Installation

1. Download `SentiaVMS.dmg` from the [Releases](../../releases) page, open it and drag SentiaVMS into the Applications
   folder (inside there is also “Start here”, an illustrated guide to these steps, in English and Italian). Wait
   until the copy has finished.
2. Open SentiaVMS. **The first time, macOS blocks it**: SentiaVMS is free and does not have Apple's paid signature.
   Click “Done”, then System Settings › Privacy & Security › **Open Anyway**. Open SentiaVMS again and click “Open”.
   You only do this once.
3. The setup assistant checks your Mac, asks for the only permission it needs (seeing the cameras on your home
   network) and downloads the recognition models (about 62 GB) directly from their publishers. The download can be
   paused and resumed.
4. The “Getting started” page opens: add your first camera, draw the area to watch and connect Telegram.

If you use the Terminal, instead of step 2:

```bash
xattr -dr com.apple.quarantine /Applications/SentiaVMS.app
```

Python, the libraries and ffmpeg are already inside the app. To **update**, replace the app: settings, recordings,
analyses and models stay where they are.

## User manual

The **[user manual](manuale/en/SentiaVMS_Manual.pdf)** (PDF with screenshots of the app; in Italian:
[SentiaVMS_Manuale.pdf](manuale/SentiaVMS_Manuale.pdf)) explains everything step by step:

1. Welcome and how it works · 2. Installation · 3. First steps · 4. Cameras (adding them, brands, “inside” and
   “outside” areas, lenses) · 5. Alerts and channels (Telegram, Alexa, alarm panel, automations, schedules) ·
   6. Live view · 7. Events and recordings · 8. Forensic analysis · 9. Assistant · 10. Presence simulation ·
   11. System settings · 12. The Telegram bot · 13. MCP server · 14. Problems and reports · 15. Glossary

In the app you open it from **Help › User manual** (⌘?), in the language of the app, and the assistant looks things
up in it by itself when you ask how to do something.

## Privacy

- Video, images, recognition and chat stay on the Mac. The models run locally.
- Only what you choose leaves the Mac: alerts on Telegram and Alexa, commands to Shelly devices (through the Shelly
  cloud), reading the device lists from the Tuya and Shelly clouds, and the problem reports you send (without images,
  passwords, names or addresses).
- Settings and data are kept in `~/Library/Application Support/SentiaVMS` and in the recordings folder (by default
  `~/Movies/SentiaVMS`), never in the package or in this repository.

## Problems and reports

The “Problems and reports” chapter of the [manual](manuale/en/SentiaVMS_Manual.pdf) covers the most common cases. If
something doesn't work, send us a report **straight from the app**: SentiaVMS icon › Advanced › **Report a
problem…** (or the Help menu). No account is needed: the report arrives with the data useful for the analysis, after
passwords, codes, names and addresses have been removed, and you can see exactly what will be sent before you click
“Send”.

## Models and licences

The SentiaVMS code is released under the [Apache 2.0](LICENSE) licence.

The models are **not** part of SentiaVMS and are not covered by this licence: each has its own authors and terms,
listed in [MODELLI.md](MODELLI.md) and shown by the assistant before the download. Some of them (face and appearance
recognition) are licensed by their authors for research and non-commercial use only: they are optional and you only
download them if you accept those terms.

## Disclaimer

SentiaVMS is a personal project offered as it is, without any warranty. It does not replace a certified alarm system.
Anyone who uses it is responsible for complying with the video-surveillance and privacy rules of their own country
(for example: only film your own property, and let people know they are being recorded).

## From the source code

If you prefer, you can build the app yourself: the steps are in [COMPILARE.md](COMPILARE.md) (in Italian). The manual
is rebuilt from the texts in `manuale/testi` (Italian) and `manuale/en/testi` (English) with
`python3 manuale/crea_manuale.py --tutte` (see [manuale/LEGGIMI.md](manuale/LEGGIMI.md)).

## Supporting the project

SentiaVMS is free. If you find it useful and would like to say thank you, you can make a donation with the
**Sponsor** button at the top of the page.
