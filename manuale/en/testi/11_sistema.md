# System settings

## General

![Settings › General](generale.png)

- **Recordings folder**: where events, recordings, clips and screenshots end up. By default `~/Movies/SentiaVMS`.
- **Analysis folder**: the permanent archive of people, vehicles, behaviour and evidence kept. By default inside the
  recordings folder. An external disk that is always connected is fine too; a network folder is not.

  When you change a folder, SentiaVMS **moves the data** by itself: on the same disk straight away, onto another disk
  by copying it while the surveillance carries on, and it deletes the originals only after checking the copy.
- **Keep recordings for (new cameras)**: the starting value for the cameras you add.
- **Always keep free on the disk**: the space reserve (20 GB by default).
- **Model**: which model checks the detections and answers in the chat, **full** (the most accurate, for Macs with
  at least 96 GB of memory) or **light** (for Macs from 24 GB, less accurate). The “Your Mac” box says which one is
  recommended. The change takes effect at once, without restarting anything, and all the other settings stay the
  same. When you switch, SentiaVMS asks whether to **free the space** of the model you no longer use: if you free it,
  it will have to be downloaded again to use it; if you keep it you can go back whenever you like. A model that has
  not been downloaded yet is downloaded from the installation assistant, which then switches to that model by itself.
- **Keep running in the background when you close the window**, **Open the app when you log in to the Mac** and
  **Check for updates automatically** (chapter “Installation”).
- **Home location**: the town, for sunrise and sunset (night-time schedules, presence simulation, darkness).
  **Change location…** looks up the town by name.

## Disk space

How much the recordings take up, how long the space will last and what can be deleted. It also opens from the icon ›
**Disk space…**.

![Disk space](spazio.png)

- **Mac's disk**: recordings, program and models, forensic analysis, other, free and reserve.
- **Recordings** by type and **How long it will last**: the forecast of free space over the next few days.
- **Day by day**: how much was recorded each day.
- **Cameras**: the space taken by each one, with **Keep for** that can be changed.
- **Automatic clean-up**: below the reserve, with cameras on, the oldest days are deleted (never today). It deletes
  for good, without going through the Bin. Clips and screenshots are never touched.
- **Free up space…** / **Choose what to delete…**: you choose what (events, recordings, clips, screenshots), from which
  cameras and from which period; you see the preview first and the files go to the **Bin**.

## Performance

How the Mac is working while it keeps watch: processor, graphics, memory, disk, network and how much the surveillance
uses, with real-time charts. **Technical details** shows the values for experts.

## Program log

The latest lines of the SentiaVMS log, useful when something isn't working. You can also open it from the icon ›
Advanced › **Open the program log**. If you need to report a problem to us there is no need to copy it: the report
attaches it by itself (chapter “Problems and reports”).

## Accuracy (for experts)

The **Accuracy (for experts)** group contains the recognition adjustments: person recognition threshold, second
check, still object filter, blur filter (insects in front of the lens at night), fog filter. The default values are
fine almost always: the sliders show the **Recommended** value.
