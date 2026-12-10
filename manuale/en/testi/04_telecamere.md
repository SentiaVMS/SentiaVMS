# Cameras

SentiaVMS reads the cameras' video over your home network using the **RTSP** and **ONVIF** protocols, which almost all
IP cameras offer. It does not go through the manufacturer's cloud: the camera just has to be reachable from the Mac.

## Adding a camera

In Settings, below the list of cameras, press **Add camera…**. A four-step procedure opens: Brand, Camera,
Connection, Summary.

### 1. Brand

Look up the brand by typing its name, or pick it from **Most popular** or **All brands**. If you don't know the brand,
or want to see what is on the network, press **Search for cameras on the network**: in about 25 seconds SentiaVMS
lists the cameras that answer, with **Use this one** to fill in the model and address for you. The ones already added
are marked “Already added”.

![Choose the camera's brand](aggiungi_marca.png){media}

For **Tuya / Smart Life** and **EZVIZ** the second step is an automatic search. With Tuya, if you have connected your
Tuya Cloud account (Settings › Tuya Cloud), the list shows the cameras on the account with their names, and the
controls to move them come ready to use.

### 2. Camera

Choose the model. If the brand has no fixed path for the video, choose **I have the RTSP address**: you will find it in
the camera's manual or app.

### 3. Connection

At the top, **Before you continue** explains what to switch on in the camera so that the Mac can read it (for example
RTSP or ONVIF in the manufacturer's app). Then enter **name**, **IP address**, **user** and **password** and press
**Test connection**: SentiaVMS takes a frame and shows it to you. You need the test to go on.

![Connection: the manufacturer's instructions, then address and credentials](aggiungi_collegamento.png){media}

> [!suggerimento] You will find the camera's IP address in the manufacturer's app or in the router's list of devices.
> It is best to **reserve it** in the router (DHCP): that way it doesn't change and SentiaVMS always finds the camera.

### 4. Summary

Say whether the camera is **motorised** (it pans and tilts: the controls to move it appear in the Live view) and
**where it is**: indoors or outdoors. The position is used to turn indoor or outdoor cameras on and off together, from
the menu and from Telegram. With **Turn on now** the camera starts analysing people and vehicles as soon as you save.

![The summary before adding](aggiungi_riepilogo.png){media}

Press **Add**, then **Save** at the bottom: only then does the camera start.

## The brands in the catalogue

SentiaVMS already knows the addresses, users and setup steps of these brands:

{{marche_compatibili}}

Some brands **are not compatible** because their cameras only work with the manufacturer's cloud and do not offer the
video on the local network:

{{marche_non_compatibili}}

A camera of another brand works anyway if it offers RTSP: choose **Other brand** and enter the RTSP address.

## The camera's card

Each camera has its own card in Settings. The sections are in order of importance.

![A camera's card](telecamera.png){alta}

**Camera.** Name, position (indoor or outdoor), brand and model, IP address, user and password. **Camera on** has it
watched and analysed. **Test connection** checks that the video arrives. **Advanced connection settings** shows the
full address, for anyone who needs to correct it by hand.

**Alerts from this camera.** A line says, in words, whether the camera really alerts you and for what: “Ready: it
alerts you for Stranger on Telegram…”, or what is missing, with the button to fix it.

**Notifications.** The two events that can alert you, each with its own switch, the channels (**Telegram**,
**Alexa**), what to set off (**Alarm (panel)**, **Automations**) and the **pause between two alerts**. The chapter
“Alerts and channels” explains them in detail. **Send a test alert** sends a fake alert on the chosen channels.

**Property areas.** The “inside” and “outside” areas drawn on the image (see below).

**Recording.** With **Continuous recording** off (the default) only the events are saved, with a few seconds before
and after. When it is on, the camera records all day, one file per day. **Keep recordings for** how many days (1 =
today and yesterday).

**View protection.** The sensitivity of the blinding check and the **highlight compensation (HLC)**: at night it tones
down headlights and torches so you can see better who is there. The recordings do not change.

**Other adjustments.** Fine-tuning items, such as the fog filter (automatic by default). Usually you don't need them.

**Delete camera** removes it from Settings; the recordings already made stay in their folder.

## The “inside” and “outside” areas

The “Stranger on the property” alert goes off when a person **sets foot** in an “inside” area. The areas are drawn on
the ground, because what counts is where the person puts their feet.

1. In the **Property areas** section press **Draw an area**.
2. Click on the image to place the points of the outline, following the real shape of the ground (a lawn, the drive,
   the courtyard). The points can be dragged.
3. Close the outline by clicking on the first point, then choose **Inside the property** or **Outside the property**.
4. Press **Save**.

Everything that is not “inside” counts as outside the property: this is used by the behaviour analysis (who comes in
and who goes out).

> [!attenzione] The areas apply to **that view**. If the camera is turned, SentiaVMS notices and reports it: the areas
> no longer match until the camera is back in position. Only draw areas on fixed cameras.

If the image changes a lot at night (infrared), press **Add an image (e.g. at night)**: SentiaVMS will recognise the
view in the dark too. **Check the current view** checks straight away that the camera is in its place.

## Cameras with two lenses

Some cameras, such as the EZVIZ H9c, have two lenses: a fixed wide-angle one and a motorised one with zoom. In
SentiaVMS they appear as **a single camera** with two lenses. In the **Lenses** section of the card choose the roles:

- **main**: the fixed lens, which analyses the scene and on which the areas are drawn;
- **detail**: the motorised lens. For every event SentiaVMS also saves its video, and sends its close-up photo after
  the main one. If at that moment it was not framing the person, the event says so (“not framed”) and remains valid.

## Turning cameras on and off

A camera that is off does not record, does not analyse and does not alert, but its choices stay saved. You turn it on
and off:

- from the card (**Camera on**);
- from the icon in the menu bar › **Cameras** (single ones, all, indoor, outdoor, or **Choose cameras…**);
- from Telegram, with the bot's menu (chapter “The Telegram bot”);
- from a **schedule**, which only turns them on at certain times.

Before turning a camera off SentiaVMS asks for confirmation, and if an event is being recorded or an automation is in
progress, it tells you.
