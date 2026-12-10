# Live view

The Live view shows the cameras live. On the left choose which ones to see; the tiles arrange themselves in a grid.
The choice and the layout are saved automatically.

![The Live view with three cameras](live.png)

## In the grid

- **Drag** a tile onto another to swap their places.
- **Double-click** or the button at the top right of the tile: **full tile**. Esc goes back to the grid.
- **High quality** (at the top right of the window): a sharper image for all of them, more work for the Mac. Without
  it, the grid uses the light stream and the image becomes sharp when you enlarge a camera.
- **Open in a new window** (the first button at the top right) detaches the Live view into a separate window, to keep
  for example on a second screen.

At the bottom of each tile, the name and the **status icons**: camera on, continuous recording, Telegram, Alexa,
alarm, automations. Green = in use, grey = off. A click on an icon explains what that camera does and which events it
alerts you for, with **Open this camera's settings**.

## The tile's buttons

At the top right of each tile:

| Button | What it does |
|---|---|
| Sun | **highlight compensation**: reduces the glare of headlights and street lamps (automatic › always on › off). Only applies to the Live view |
| Camera | full-resolution **screenshot** in the camera's SCREENSHOT folder |
| Circle | full-resolution **10-second clip** in the camera's CLIP folder |
| Arrows | full tile / shrink |

Clips and screenshots can be found in **Events and recordings** and are not deleted automatically: you delete them.

## Full tile

![A camera in full tile](live_pieno.png)

- **Viewfinder**: shows what the system recognises, with boxes over the video. Red: a person who counts; dashed
  yellow: a person who doesn't count (too small or blurred); light blue: other objects. If the camera has areas drawn,
  those appear too. If the camera is not being analysed, SentiaVMS asks for confirmation and analyses it only for the
  Live view, with no events or alerts.
- **Movement controls**: on motorised cameras a cross of arrows appears. Hold down an arrow to move the camera; when
  you let go, it stops.

> [!attenzione] If you turn a camera that has areas drawn, the areas no longer match until it is back in its previous
> position. SentiaVMS reports it.

## If the video doesn't arrive

The tile states the cause in plain words (camera off, wrong address or password, camera not reachable) and tries
again by itself every few seconds. Check that the camera is on and on the network, then use **Test connection** in its
card.
