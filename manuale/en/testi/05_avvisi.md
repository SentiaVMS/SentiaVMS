# Alerts and channels

## The two events that alert you

SentiaVMS analyses everything it sees, but **alerts you for two events only**. Everything else (people outside the
property, vehicles, animals) stays recorded for the forensic analysis, without disturbing you.

**Stranger on the property.** It goes off when:

1. recognition finds a person;
2. the **second check**, a larger model, looks at the images again and confirms that it really is a person (and not a
   dog, a shadow or a sheet blowing in the wind);
3. the person sets foot in an **“inside” area** drawn for that camera;
4. they are not recognised with certainty as a family member. If recognition is unsure, at night, with several people
   or with a neighbour, the alert goes out anyway: better one alert too many than one too few.

**Camera blinded or covered.** It goes off when a camera is dazzled by a direct light, covered, sprayed, or suddenly
loses sharpness, for at least a few seconds. When the image is back to normal, a message says so. It works on cameras
that are on with continuous analysis.

![The path of a “Stranger on the property” alert](percorso_avviso.svg)

## Where you choose

Each camera decides for itself, in its card, **Notifications** section: for each of the two events a switch, **Send
on** (Telegram, Alexa), **Starts** (Alarm (panel), Automations) and the **pause between two alerts** (so you don't get
ten messages for the same visit).

The **What alerts you** page (Settings, at the top of “Notifications and reactions”) sums it all up: for each camera it
says whether it is ready, for which events and on which channels, or what is missing.

![“What alerts you”: the alert status of all the cameras](avvisi.png)

> [!nota] “Ready” means that the alert really arrives: the camera is on, the event is active, there is an “inside”
> area, the channel is set up and someone receives it. If something is missing, the line says so, with the button to
> fix it.

## Telegram

Telegram is the main channel: you get the photo of the person with the box around them, then the video of the event,
and the buttons to reply (for example to stop the alarm or the automations).

**Connecting the bot.**

1. In Telegram open **@BotFather**, type `/newbot` and follow the instructions: at the end you receive the **bot
   token**.
2. In SentiaVMS open **Settings › Telegram notifications** and paste the token into **Bot token**.
3. In **Who receives notifications** add the Telegram username of each person (for example `@name`).
4. Each person opens the bot in Telegram and presses **Start**: “connected” appears next to their name.
5. Press **Send test message**.

![The bot and who receives the notifications](telegram.png)

**People's permissions.** When you add a person you give them a role: **Family** receives everything and can control
the house; **Neighbour** only receives the photos from the chosen cameras, with no alarm, automations or commands. With
**Permissions…** you choose item by item: alarm, automations, commands, cameras they see.

> [!suggerimento] With neighbours who help keep the street safe, choose only the outdoor cameras for them: they will
> see who goes past the house, never the inside.

## Alexa

SentiaVMS can have the alerts announced by the Echo devices in your home, with the photo on the Echo Show. You need a
free **Voice Monkey** account, the service that makes the Echo devices speak. **Settings › Alexa notifications › Set
up Alexa…** opens a guided procedure, one step at a time, with buttons to open the right pages. For the photo on the
Echo Show, the procedure helps you create a free space on Cloudflare R2, where the photo is kept only for a short time.

![Alexa account, Echo devices and the announcement phrases](alexa.png)

In **What Alexa says** write the start of the phrase for each event and choose whether to say which camera and the
time: below you see the preview (“Alexa will say: …”). Alexa only announces: replies are given from Telegram.

## Alarm (panel)

If you have a Tuya alarm panel, SentiaVMS can make it sound. **Settings › Alarm (panel)** › **Choose the alarm panel
from your Tuya account…** (Tuya Cloud must be connected).

![The alarm panel and its rules](allarme.png)

- **Test mode**: when on, it never sounds and only writes down what it would have done. Start like this.
- **Sound only if confirmed from Telegram**: with the photo comes the question “Sound alarm” / “Ignore”; the siren
  only goes off if someone presses “Sound alarm”.
- **Only if the alarm panel is armed** and **Time to cancel before the siren**: without confirmation from Telegram, a
  countdown starts that can be cancelled, and only with the alarm panel armed.
- **Don't sound again before**: minimum time between two alarms.

> [!attenzione] The real alarm only sounds if a person decides so on Telegram, unless you turn off “Sound only if
> confirmed from Telegram”. The assistant and connected apps can never control the alarm panel.

## Automations

Automations switch on **Tuya** or **Shelly** switches when a camera sets them off: a floodlight, the porch lights, an
outdoor siren. **Settings › Automations › Add action**: choose the device, what to do (on / off), after how long and
for how long; then it goes back to how it was.

![The automations](automazioni.png)

- With **Cancel from Telegram**, the alert message has the “Cancel and restore” button, which immediately puts the
  devices back to how they were.
- **After a cancellation, stay idle for**: for a few minutes the automations don't start again (the alert still
  arrives, with the “Activate now” button).
- When an action has a duration, the device also gets a safety timer: if the Mac stops, it goes back by itself to how
  it was. An action that stays on until “Cancel and restore” has no such timer.

To see the devices you need the **Tuya Cloud** and **Shelly Cloud** connections (Settings › Connections); then
**Update the device list**. Commands travel over the local network whenever possible.

## Schedules

A schedule turns some cameras on only on certain days and at certain times, even if they are off in their card: for
example the outdoor ones **every night, from sunset to sunrise**. What they send and what they set off is always
decided by their card. When the schedule ends, or you stop it, the cameras go back to how they were.

![A night-time schedule](programmazioni.png)

**New schedule…** asks for the name, when (every day, some days of the week, dates or periods; all day, at night, by
day or at certain times) and which cameras. Sunrise and sunset are worked out every day for the home location
(Settings › General). **Stop now** stops the occurrence in progress; you can also do it from Telegram. Each start and
end is announced with a message on Telegram.
