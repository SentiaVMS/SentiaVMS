**English** | [Italiano](README.it.md)

# SentiaVMS — open-source AI video surveillance for Mac

**A free, open-source NVR / video management system that runs entirely on your Mac.** SentiaVMS reads your IP
cameras over your home network (RTSP and ONVIF, 40+ brands), recognises people, vehicles and animals with AI models
that run locally on Apple silicon, and alerts you only when it matters: a stranger on the property, or a camera that
has been blinded. No video leaves your home, no subscription, no manufacturer's cloud.

The app and the manual are in English and Italian: choose the language in Settings › General › Language.

🌐 **[Website](https://sentiavms.github.io/)** ·
📘 **[User manual (PDF)](manuale/en/SentiaVMS_Manual.pdf)** ([Italiano](manuale/SentiaVMS_Manuale.pdf)) ·
⬇️ **[Download SentiaVMS](../../releases)** ·
🐞 [Report a problem](#problems-and-reports) · 💛 [Support the project](#supporting-the-project)

![How SentiaVMS works: from the cameras to the alerts, all on the Mac](manuale/en/illustrazioni/come_funziona.png)

## What it does

| | |
|---|---|
| **Cameras on your local network** | RTSP and ONVIF from more than 40 brands (Hikvision, Dahua, Reolink, TP-Link Tapo, EZVIZ, Tuya / Smart Life, Foscam, Imou, Axis…), without going through the manufacturer's cloud. Automatic search for cameras on the network. |
| **Alerts only for what matters** | “Stranger on the property”: a person confirmed by a second check, inside an area you draw, and not recognised as family. “Camera blinded or covered”. |
| **Where they arrive** | Telegram (photo, video and buttons), announcements on Alexa Echo devices, Tuya alarm panel, automations with Tuya and Shelly lights and plugs. |
| **Learns who belongs** | Family, neighbours, vehicles (also from the number plate) and animals that you classify no longer trigger needless alerts. |
| **Forensic analysis** | An archive of people, vehicles, animals and objects; habits and days out of the ordinary; evidence to keep. |
| **Assistant** | A chat in the app that answers questions about events with tables, charts, images and videos. It can open the app's pages and stay at the side as a copilot that knows which page you are on. It also knows the manual. |
| **Presence simulation** | Shelly lights switched on and off in the evening, differently every day. |
| **MCP server** | Connect Claude or another AI assistant to your surveillance data, with permissions you choose. |

![Live view](manuale/en/immagini/live.png)

<table>
<tr>
<td><img src="manuale/en/immagini/eventi.png" alt="Events and recordings"><br><sub>Events and recordings</sub></td>
<td><img src="manuale/en/immagini/da_classificare.png" alt="Forensic analysis"><br><sub>Forensic analysis: who went by</sub></td>
</tr>
<tr>
<td><img src="manuale/en/immagini/avvisi.png" alt="What alerts you"><br><sub>What alerts you, camera by camera</sub></td>
<td><img src="manuale/en/immagini/assistente.png" alt="Assistant"><br><sub>The assistant in the chat</sub></td>
</tr>
</table>

<sub>The images show an imaginary home.</sub>

## What you need

| | |
|---|---|
| Mac | Apple silicon (M1 or later) |
| Memory | **24 GB or more** with the light model (32 GB to also use the assistant chat); **96 GB or more** with the full model, the most accurate one, which takes about 60 |
| macOS | 14 or later |
| Disk space | About 12 GB for the models with the light model, about 62 GB with the full one, plus the recordings |
| Cameras | At least one IP camera reachable on your home network (RTSP / ONVIF) |

## Two ways to run it

Every detection is double-checked by a vision-language model that runs on the Mac. You choose which one:

| | Full model | Light model |
|---|---|---|
| Best for | The fewest false alarms | Macs with less memory |
| Accuracy of the second check | Highest: drastically cuts false alarms | Lower, but fully working: it can more often mistake an animal or an object for a person |
| Memory needed | 96 GB or more | 24 GB or more (32 GB to also use the assistant chat) |
| Model download | About 60 GB | About 10 GB |

Everything else (cameras, areas, alerts, archive) works the same way with both; with the Light model the assistant
chat remembers less of the conversation and is less reliable (the chat says so). The setup assistant looks at your Mac and recommends one, and you can switch
at any time from Settings › General, without restarting anything.

## How it compares

SentiaVMS is not a replacement for every NVR: it is built for one job, a home watched from a Mac, with as few
false alerts as possible.

| | SentiaVMS | Typical self-hosted NVR |
|---|---|---|
| Runs on | A Mac with Apple silicon, as a normal app | Usually Linux / Docker, often with a dedicated accelerator |
| Setup | Guided assistant, no configuration files | Configuration files and containers |
| Detection | Object detector **plus** a second check by a vision-language model before any alert | Object detector, optional extras |
| Who is a stranger | Learns family, neighbours, vehicles and pets; alerts only for strangers inside an area you draw | Zones and object filters |
| Alerts | Telegram, Alexa, Tuya alarm panel, Tuya / Shelly automations | Usually through a home-automation hub |
| Hardware needed | Apple silicon Mac: from 24 GB with the Light model, 96 GB+ with the Full model | Modest hardware |
| Price | Free, Apache 2.0 | Varies |

If you already run a Linux server and want a lightweight NVR, projects such as Frigate are a better fit. If you have
an Apple silicon Mac and want alerts you can trust without maintaining a server, SentiaVMS is made for that.

## Installation

1. Download `SentiaVMS.dmg` from the [Releases](../../releases) page, open it and drag SentiaVMS into the Applications
   folder (inside there is also “Start here”, an illustrated guide to these steps, in English and Italian). Wait
   until the copy has finished.
2. Open SentiaVMS. **The first time, macOS blocks it**: SentiaVMS is free and does not have Apple's paid signature.
   Click “Done”, then System Settings › Privacy & Security › **Open Anyway**. Open SentiaVMS again and click “Open”.
   You only do this once.
3. The setup assistant checks your Mac, asks for the only permission it needs (seeing the cameras on your home
   network), recommends a model for your Mac and downloads the recognition models (about 12 GB with the Light
   model, about 62 GB with the Full one) directly from their publishers. The download can be
   paused and resumed.
4. The “Getting started” page opens: add your first camera, draw the area to watch and connect Telegram.

If you use the Terminal, instead of step 2:

```bash
xattr -dr com.apple.quarantine /Applications/SentiaVMS.app
```

Python, the libraries and ffmpeg are already inside the app. The app **updates itself**: when a new version is out, a dot appears on
its icon and one click installs it; settings, recordings, analyses and models stay where they are.

## User manual

The **[user manual](manuale/en/SentiaVMS_Manual.pdf)** (PDF with screenshots of the app; in Italian:
[SentiaVMS_Manuale.pdf](manuale/SentiaVMS_Manuale.pdf)) explains everything step by step:

1. Welcome and how it works · 2. Installation · 3. First steps · 4. Cameras (adding them, brands, “inside” and
   “outside” areas, lenses) · 5. Alerts and channels (Telegram, Alexa, alarm panel, automations, schedules) ·
   6. Live view · 7. Events and recordings · 8. Forensic analysis · 9. Assistant · 10. Presence simulation ·
   11. System settings · 12. The Telegram bot · 13. MCP server · 14. Problems and reports · 15. Glossary

In the app you open it from **Help › User manual** (⌘?), in the language of the app, and the assistant looks things
up in it by itself when you ask how to do something.

## FAQ

**Does it work with my cameras?** Any camera that exposes RTSP or ONVIF on your local network: Hikvision, Dahua,
Reolink, TP-Link Tapo, EZVIZ, Tuya / Smart Life, Foscam, Imou, Axis and more than 40 brands in the built-in catalogue.

**Does anything go to the cloud?** No video, image or recognition leaves the Mac. Only what you choose goes out:
the alerts (Telegram, Alexa) and the commands to the devices you connect (see [Privacy](#privacy)).

**How much memory does it need?** It depends on the model you choose for the second check: the Full model, which
drastically cuts false alarms, needs 96 GB or more; the Light model is less accurate but works from 24 GB (32 GB to
also use the assistant chat).

**Does it run on Intel Macs, Windows or Linux?** No: Apple silicon Macs with macOS 14 or later only.

**Is it really free?** Yes. Apache 2.0, no paid version, no subscription.

**Can I use it with an AI assistant?** It includes an MCP server, so Claude or another assistant can query events
and recordings with the permissions you choose.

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
