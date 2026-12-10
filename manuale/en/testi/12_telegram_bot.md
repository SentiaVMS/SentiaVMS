# The Telegram bot

As well as receiving alerts, with the Telegram bot you control the surveillance when you are away from home.

## The menu

Send any message to the bot: it replies (only to you) with the status of the cameras, split into outdoor and indoor,
and the buttons that are useful at that moment:

- **▶️ Start** / **⏹ Stop** all, outdoor or indoor;
- **Choose cameras…**: the cameras with a tick box each, then **Apply** (a single change);
- **Presence: turn on / turn off**: the presence simulation;
- **⏹ Stop “…”**: stops the schedule in progress;
- **Close**.

Before turning one or more cameras off, the bot asks for confirmation. After a change, **Surveillance ready** arrives
with the cameras that are really connected, and the ones that don't answer. The outcome also reaches the other
recipients, so everyone knows who changed what.

> [!nota] Alerts, channels, Alexa, alarm and automations are only set up in the app on the Mac: the bot turns things on
> and off, it doesn't change the rules.

## The messages you receive

- **Alerts**: the photo with the box, then the video of the event. With a detail lens, also its close-up photo and its
  video.
- **Questions**: “Sound alarm” / “Ignore” for the alarm panel, “Cancel and restore” for the automations, “Activate
  now” when the automations are paused. The first person to reply decides; for the others the buttons disappear and
  the outcome arrives.
- **Program messages**: start and end of schedules, a camera that hasn't sent video for a few minutes, a model that
  didn't load, disk space below the reserve; and a message when the problem is solved.

Only the people in **Who receives notifications** can use the bot; each of them sees and controls only what their
permissions allow. A neighbour who writes to the bot only gets an explanation.
