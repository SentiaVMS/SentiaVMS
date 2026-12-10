# Installation

## What you need

| | |
|---|---|
| Mac | with an Apple processor (M1 or later) |
| Memory | **24 GB or more** with the light model (32 GB to also use the assistant chat); **96 GB or more** with the full model, the most accurate one, which takes up about 60 |
| macOS | 14 or later |
| Disk space | about 12 GB for the models with the light model, about 62 GB with the full one, plus the recordings |
| Cameras | at least one camera that can be reached on your home network (Wi-Fi or cable) |

Python, the libraries and ffmpeg are already inside the app: there is nothing else to install.

## 1. Copy the app to Applications

Open `SentiaVMS.dmg`. The disk window shows the steps at a glance: drag the SentiaVMS icon onto the Applications
folder and wait for the copy to finish (about half a minute). Next to it there is also “Start here”, an illustrated
guide to the same steps that opens in your browser.


## 2. The first launch: “Open Anyway”

SentiaVMS is free and does not carry Apple's paid signature, so **the first time, macOS blocks it**. You only need to
unblock it once:

1. Open SentiaVMS from the Applications folder. A message appears saying that it could not be verified: press
   **Done**.
2. Open **System Settings › Privacy & Security**, scroll down to “Security” and press **Open Anyway** next to
   “‘SentiaVMS’ was blocked to protect your Mac”.
3. Open SentiaVMS again and press **Open**.

> [!attenzione] Until you press “Open Anyway”, opening the app again only shows the same message: there is no need to
> keep trying.

> [!suggerimento] If you use Terminal, you can skip these steps with a single command, after copying the app:
> `xattr -dr com.apple.quarantine /Applications/SentiaVMS.app`

## 3. The setup assistant

On the first launch the setup assistant opens. It guides you through a few steps, and comes back by itself if
something is missing.


**Welcome.** The assistant checks the processor, the memory and the free space and tells you whether the Mac is
suitable.

**Legal notice.** The assistant shows the legal notice and responsible use: you decide where the cameras point and
who is recognised, and you alone are responsible for using SentiaVMS within the law. To continue, tick two boxes:
**I have read and accept the notice** and the one about **no warranty, limitation of liability and indemnity**. Until
you accept them the surveillance does not start. You can read the notice again at any time from the menu **Help ›
Legal notice**.

**macOS permissions.** SentiaVMS needs just one permission: to see the cameras on your home network. Press **Ask for
permission now**: macOS shows a window saying “‘SentiaVMS’ would like to find and connect to devices on your local
network”. Press **Allow** (it may appear twice, once for the app and once for the surveillance running in the
background). The assistant checks straight away that the permission works.


> [!nota] By default the recordings go into the **Movies** folder (`~/Movies/SentiaVMS`): macOS asks nothing to write
> there. If later on you choose another folder, for example on the Desktop or on an external disk, macOS will ask for
> permission for that one: press “Allow”.

**What do you want to install.** First choose **which model to use**. The assistant looks at the memory, processor
and graphics of your Mac and tells you which one it recommends:

- **Full model**: the most accurate, it greatly reduces false alarms. It takes up about 60 GB of memory: it needs a
  Mac that has at least 96.
- **Light model**: for Macs with less memory (from 24 GB). It works well, but it is less accurate: it can mistake an
  animal or an object for a person more often. With this model the assistant chat remembers less, is less reliable and needs a Mac with
  at least 32 GB.

You can change model whenever you like from **Settings › General** (chapter “System settings”). Recognition, the
model you chose and recognising who has been by before are always needed; the other parts add features and can be added or removed later.


| Feature | What it is for |
|---|---|
| Recognition of people and vehicles | finds people, vehicles and animals in the images (always) |
| Second check and assistant | checks every detection before alerting you and answers in the chat (always) |
| Recognising who has been by before | recognises family members and neighbours from build and clothing (always) |
| Vehicles and number plates | recognises vehicles that come back and reads number plates that are close enough |
| Face recognition | recognises people by their face when the camera is close enough |
| Image enlargement | lets the assistant enlarge a detail of a photo or a video |

**Where the models come from.** The recognition models do not belong to SentiaVMS: each has its own authors and its
own terms of use, shown with a link to the model's page. To continue, you accept them.


**Downloading the models.** The Mac downloads them directly from their distributors (about 62 GB in total). You can
keep using the Mac; if you close the app or the connection drops, next time it picks up where it left off.

**All set.** The app opens on the “Getting started” page.


> [!suggerimento] To add or remove a feature later: SentiaVMS icon in the menu bar › **Advanced › Recognition
> models…**

## Updating and uninstalling

SentiaVMS **updates itself, when you decide**. At startup and then every hour it checks whether a new version is out:
if there is one, a **dot** appears next to the icon in the menu bar and the version item at the bottom of the menu
becomes **Update available…**. Click it to see the new version, yours and what changes in short; with **Update now**
the app downloads the package, waits for any event in progress to finish, closes, replaces itself and reopens, with
the same things on as before. A message that disappears by itself confirms the update.

> [!nota] During the update (about a minute) the cameras are not analysed and no alerts are sent: the app reminds you
> before it starts. Settings, recordings, analyses and models live outside the app and stay where they are. If
> something goes wrong the previous version stays in place.

The automatic check is turned off in **Settings › General › Check for updates automatically**; from the menu item you
can always check by hand. Alternatively, just replace the app in Applications with the new one by hand. If an update
needs an extra permission or some extra setting up, the setup assistant opens again by itself. If an update changes the
legal notice, the app shows it to you again when it restarts: until you accept it the surveillance stays stopped and
no alerts are sent.

To **uninstall**, quit SentiaVMS (icon › **Quit SentiaVMS…**) and move the app to the Bin. The data stays in
`~/Library/Application Support/SentiaVMS` and the recordings in their folder: delete them by hand if you no longer need
them.
