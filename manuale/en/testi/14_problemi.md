# Problems and reports

## Common problems

**No alert arrives.** Open **Settings › What alerts you**: for each camera it says what is missing. The most frequent
cases:

- there is no “inside” area (camera's card › Property areas);
- the camera is off, or the address is still to be completed;
- the event is not active in the “Notifications” section of the card;
- Telegram is not set up (bot token and at least one recipient), or no recipient sees that camera;
- the alarm is in **test mode**: the siren doesn't sound.

Then try **Send a test alert** from the camera's card.

**The video doesn't arrive.** Check that the camera is on and connected to the network, then **Test connection** in
its card. If the IP address has changed, reserve it in the router. If the test says that the Mac can't see any camera,
check the **Local Network** permission: System Settings › Privacy & Security › Local Network › SentiaVMS turned on.

**Alerts for a still object, an animal or the rain.** In **Forensic analysis › To classify** classify those cards as
Objects, Animals or Noise: the system learns and stops suggesting them.

**Message saying the camera has been turned.** The areas apply to one view: put the camera back in its previous position, or
redraw the areas.

**The chat doesn't start or is slow.** The assistant needs a lot of memory: close the heavy apps. If the cameras are
checking a movement, the chat waits a few seconds: that's normal.

**The disk is filling up.** Open **Disk space**: see what takes up the most, reduce “Keep for”, or classify and
archive the days you are behind on in the forensic analysis (their videos are held until you do).

**The first time it opens, it says the app can't be opened.** This is macOS blocking apps without a paid signature:
see “The first launch: ‘Open Anyway’” in the Installation chapter.

## Report a problem

If something isn't working, you can send us a report straight from the app, with no account and without going through
other websites: SentiaVMS icon › Advanced › **Report a problem…** (or the **Help** menu).


1. Fill in **What isn't working?** and, if you like, **What were you doing when it happened?**
2. Leave **Add the data for analysis** on: it attaches the latest lines of the logs, the program's errors, the version
   of the app and of the Mac, and the settings. **Passwords, codes, names of cameras, people, vehicles and devices,
   number plates, addresses and the location of the home, the name of the Mac and your user name are removed.** No
   images or videos.
   What you type yourself is sent as you write it: do not put names or other personal data in it.
3. **See what will be sent** shows exactly the content, before sending it.
4. Press **Send**. You receive a **report code**: keep it, in case you write to us again.


The report is not public: only the people who develop the app read it. It arrives through a service hosted by
Cloudflare, which, like any internet connection, sees your IP address. If sending fails (for example without
internet), what you wrote stays there and you can try again.
