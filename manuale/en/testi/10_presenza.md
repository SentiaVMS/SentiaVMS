# Presence simulation

When you are away, SentiaVMS can switch the lights at home on and off in the evening, differently every day, so that
the house looks lived in. It uses **Shelly** plugs and switches, through your Shelly Cloud account.

![The presence simulation](presenza.png)

## Setting it up

1. **Settings › Shelly Cloud**: paste the authorisation key and the server address (in the Shelly app: User settings ›
   Cloud authorisation key).
2. **Settings › Presence simulation** › **Update list from the Shelly cloud**.
3. **Add device** or **Add a room** and choose the behaviour for each light:
   - **Living area**: for a long time, with breaks;
   - **Passing through**: a few minutes, several times;
   - **Bedroom**: at the end of the evening;
   - **Occasional**: once, not every evening;
   - **All evening**: from start to finish.
4. Choose the **start of the evening** (usually at sunset, plus a few minutes), the **end**, the **random variation**
   and the **maximum rooms lit at once**.
5. Turn on **Simulation on** and save.

**Plan preview** shows what would happen this evening. The “Next simulated evening” line says when it starts.

## When

In **When** choose **Every evening**, **Some days** (of the week) or **Periods** (from… to…, for holidays). With
**Also in the morning (if dark)** some lights also come on early in the morning. Sunset is worked out every day for the
home location (Settings › General).

## How it behaves

- During the simulation hours the chosen lights **follow the plan**: if one is on or off when it shouldn't be, it is
  put right. At the end of the evening everything is switched off.
- **Outside those hours it touches nothing**.
- Each time a light is switched on, the device gets a timer: if the Mac stops, the lights go off by themselves.
- **Lights when there is a stranger**: with the simulation on and in the dark, a “Stranger on the property” turns on
  all the simulation's lights for a few minutes.
- From Telegram you turn it on and off with **Presence: turn on / turn off** in the bot's menu.
