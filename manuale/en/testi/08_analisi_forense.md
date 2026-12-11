# Forensic analysis

The forensic analysis is the organised archive of everything the cameras have seen: who went by, which vehicles,
which animals and objects, and what the days were like. The more you classify, the more SentiaVMS learns to recognise
by itself who belongs at home, and the fewer pointless alerts you get.

The tabs at the top: **To classify**, **People**, **Vehicles**, **Items that do not raise events**, **To archive**, **Overview**.

## To classify

This is where the detections the system cannot yet attribute arrive: events with people, figures seen by the cameras,
vehicles. On the left the list, with filters by type (recorded events, presences), camera and kind; on the right the
scene with the figure highlighted in the **yellow box**.

**What arrives here and what does not.** A person arrives only if the system managed to take their **print**, that
is build and clothing: this is what lets it recognise them when they come back. If the figure is too hard to see (cut
off by the edge, covered, too far away) the print cannot be taken: that figure is not offered and cannot be classified
as a person, because even with a name the system could not recognise it later. For the same reason no passages
without a print stay inside a person. What happens to it:

- if it was **inside the property** and was confirmed as a person, it stays in the events and in the day's analysis as
  **Unrecognisable person**, with photo and clip until the day is archived (if the camera has no areas drawn, the
  whole picture counts as inside);
- if it was **outside the property**, or was never confirmed as a person, it does not count and photo and clip go to
  the Mac's Trash.

Animals, still objects and disturbances always arrive: classifying them teaches the system not to report them again.

What the system assigns by itself to a person, vehicle, animal or object you have already classified counts like a
classification of your own: you do not need to confirm it. On each identity's page the images are sorted from the
most similar to the least similar; if you remove one, it comes back here to be classified.


For each figure choose the **group**:

| Group | When |
|---|---|
| Family | the people who live in the house |
| Neighbours | neighbours, relatives, familiar people who often come by |
| Strangers | people you don't know |
| Animals | the family dog, a cat, a wild animal |
| Objects | something still mistaken for a figure (a sheet, a pot, a bush) |
| Noise | rain, fog, insects, reflections |

> [!attenzione] Naming people and keeping their history is your choice, and for people who do not live in the house
> (neighbours, visitors, passers-by) the law of your country may forbid it. Before you classify people outside your
> household, read the legal notice (menu **Help › Legal notice**). Recognition can be wrong: it is never proof of who
> a person is.

You can also give a **name** (optional): type it, or use **Names already used** or **Choose from the people…**. With a
name, all the images of that person are gathered together in the People tab. The same goes for vehicles, animals
and objects: **Choose from…** puts the figure into an item that already exists, and the **Looks like** proposals
show, with a percentage, the ones the system finds similar.

- **⌘1 … ⌘6** choose the group; **⌘↩** saves.
- **Watch the video** opens the event's video; **Open in Events and recordings** shows it on its page.
- **Multiple selection**: ⌘-click or ⇧-click on several cards, then classify them all together. The **Also select the
  other N cards like this one** button picks in one go the cards that the system considers the same.
- With **several people in the same scene**, each one is shown on its own, cropped from the video, and is classified
  separately.
- After saving there is **Undo**.

> [!suggerimento] Classifying **objects** and **noise** is not a waste of time: a classified object is learned, and
> next time it no longer becomes a false event.

### What the system does by itself

When it is very sure, SentiaVMS assigns a figure by itself to a person, vehicle, animal or object already classified
(for example the same person, seen on the same day, wearing the same clothes). It does so at two moments only:

- **when an event arrives**: one attempt, once. If it is not sure enough, the figure stays here;
- when you press **Classify automatically**, at the top of this page: the system tries again with the figures that
  are here at that moment (useful after you have classified a few cards, because it now knows more items).

It never merges by itself what is already classified: two cards that look like the same thing to it appear as a
proposal in **Possibly the same…**, and you decide.

These assignments count straight away, without your confirmation. If you want to check them, in the People and
Vehicles tabs the **With images placed by the system** filter shows them, with “It's …” to confirm or “It's someone
else…” to correct.

### The images of each item

Every person, vehicle, animal and object keeps the images needed to recognise it, **40** at most. The rule is the
same for all:

- an image you place always goes in, as long as there is room;
- an image placed by the system goes in only if it adds something (different light, another side, other clothes);
  if it is almost the same as one already there, the visit is still counted but the image is not kept;
- when there are already 40 images, a new one goes in only if it is more useful than the most repetitive one
  present, which leaves. An image placed by the system never pushes out one placed by you;
- if an image you placed does not go in because the item is full and it adds nothing, the app tells you.

An image that is not needed for recognition is not deleted while the day's analysis still needs it: photo and clip
stay until you archive that day in **To archive**.

## People

The list of all the classified people, with the group, the number of visits and the latest one. Select one to see the
card: preview, group, **Habits** (from the behaviour analysis) and all the **images**.


- **Rename** with the pencil next to the name; the group is changed from the menu.
- **Preview**: the star on an image chooses it as the person's photo.
- **Detaching**: select the images that are not of this person and detach them; they go back to “To classify”.
- **Moving**: drag an image (or several selected images) onto another person in the list on the left to put it
  there. **Undo** puts everything back as it was, including an image that had left to make room.
- **Delete this item…** removes the person from the archive with all their images and visits. It cannot be undone;
  photos and clips of the events are not touched.
- **Merging**: ⌘-click on two or more people on the left, then **Associate the selected…**. When the system thinks two
  cards are the same person but is not sure, it suggests it in **Possibly the same people**: “Merge” or “They're
  different”.
- **All the images of … are actually…** moves the whole person to another identity or to another group.

People without a name appear as “Unnamed neighbour 3”, “Unnamed stranger 1” and so on.

> [!nota] **Family members** recognised with certainty do not set off “Stranger on the property”. That is why it pays
> to classify carefully in the first few weeks: this is how the system learns who belongs at home.

## Vehicles

It works like People. Vehicles are recognised by their **number plate**, when the camera is close enough to read it,
and by **shape and colour**. The number plate can be typed by hand in the vehicle's card. Here too you can drag
images onto another vehicle and delete a vehicle with **Delete this item…**. Vehicles never trigger
alerts: they are there for the analysis.

## Items that do not raise events

The **animals** and **objects** you have classified: the system recognises them when they come back and no longer
reports them. When a camera sees something that is not a person and looks very much like one of them, the event is
not even saved. This also holds for an object that moves (a sheet in the wind, a pot that was moved), because it is
recognised by its look and not only by where it stands. The page works like People and Vehicles: the list on the left (with the filter for animals or
objects), the card with the images on the right; you can detach them, drag them onto another item, merge two items
and look at the **Possibly the same animals or objects** proposals.

- **Stop ignoring it (forget)…**, for an object: it leaves the objects and its images go back to “To classify”; at
  that spot detections open events again.
- **Delete this item…** removes the animal or object with all its images. It cannot be undone.

## To archive: the behaviour analysis

Each day (from sunrise to the next sunrise) is analysed by itself, as soon as the events with people and vehicles of
that day are classified. The analysis tells you what people and vehicles did: who **came in** and **went out** of the
property, who **passed by**, who **stopped**, which vehicles **arrived** and **left**. Each behaviour is compared with
the habits: **Out of the ordinary**, **New**, **Seen before**, **As usual**.

For each day to archive:

1. read the **day's report** (camera coverage, timeline, alarms, what the system did);
2. for the behaviours you want to keep, choose **Keep as evidence (video and photo)**;
3. press **Archive…**.

The evidence you keep is copied into the analysis folder and stays there until you remove it (**Show in Finder** to
hand it over). The other recordings of that day go back to the automatic clean-up.

> [!attenzione] Until a day has been classified and archived, its videos with people and vehicles are **held**: the
> automatic clean-up does not delete them. If the archive grows too much, classify and archive the days you are behind
> on.

## Overview

The overview sums up **what people and vehicles usually do** across all the analysed days: the usual time slots, the
days of the week, the typical length of stay. Filters for people, vehicles, strangers and **Only with habits**. A
habit is formed when a behaviour repeats at least 3 times on 3 different days.
