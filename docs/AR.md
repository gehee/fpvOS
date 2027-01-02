# AR games: setting up and flying

fpvOS draws games in the air, over the live picture, while you fly a real quad: gates to race, tunnels,
machines that shoot back. This page goes from an ordinary quad to your first game. It is for release
**2027.1.beta1**.

**The goggles cannot see trees, wires, buildings or people.** They put a gate where your quad's position says there is air,
not where they have seen that it is clear. Fly somewhere open that you know, with a spotter, and leave a gate you do not
like the look of. Your local rules hold as on any other flight.

- [What you need](#what-you-need)
- [1. Set up Betaflight](#1-set-up-betaflight)
- [2. Turn AR on](#2-turn-ar-on)
- [3. The first flight](#3-the-first-flight)
- [The games](#the-games)
- [Your own courses](#your-own-courses)
- [Keep it inside your field: Play Area](#keep-it-inside-your-field-play-area)
- [Indoors, or without a GPS](#indoors-or-without-a-gps)
- [The USER1 button](#the-user1-button)
- [Everything else in the panel](#everything-else-in-the-panel)
- [More games: mods](#more-games-mods)
- [What it says, and what to do](#what-it-says-and-what-to-do)
- [The picture swims, or gates are off](#the-picture-swims-or-gates-are-off)

## What you need

| | |
|---|---|
| **Goggles** | A Caddx Ascent VRX Pro. The other receivers have no AR |
| **Air unit** | Any fpvOS air unit, updated to the same release as the goggles. The Ascent Lite holds the world steadiest: its camera has a gyro of its own. The others go by Betaflight's |
| **Flight controller** | Betaflight, connected to the air unit by both wires of a UART (TX and RX), with the accelerometer on |
| **GPS** | For most games. 5 fixes a second or more; an M10 at 10 Hz is best |
| **Barometer** | With the GPS, for the height. Most flight controllers have one |
| **Compass** | Not needed. A badly calibrated one does more harm than none |
| **A spare switch** | Optional: for recording courses and a few other things ([USER1](#the-user1-button)) |

**No GPS?** Lockdown and Pop-up Gates work without one, by the picture alone: see
[Indoors, or without a GPS](#indoors-or-without-a-gps).

## 1. Set up Betaflight

Most quads that already show the Betaflight OSD in fpvOS need little of this. In the Betaflight app:

1. **Ports:** MSP is on for the UART the air unit is on.
2. **Configuration:** the **accelerometer** is on, and the **barometer** if you use a GPS. Put the quad level and calibrate
   the accelerometer.
3. **GPS:** on, and it finds satellites. It must send 5 positions a second or more (10 for an M10): on recent versions
   `set gps_update_rate_hz = 10` and `save` in the CLI.
4. **CLI**, to let Betaflight answer the air unit often enough. This matters most on an F4 board:

   ```
   set serial_update_rate_hz = 1000
   save
   ```

   Afterwards look at the CPU load in the app with the quad connected. If it is over about 70 %, take the PID loop
   down a step before you fly.

Nothing has to be measured or typed in for the camera: its tilt and how wide it sees are learned in flight.

## 2. Turn AR on

Do this with the quad **disarmed** and the menu closed.

1. Press **Up** on the live picture, or on the idle screen before the quad is on. The AR strip comes up at the bottom:
   AR is on.

   <img src="../assets/ar/strip.jpg" alt="The AR strip: the game chosen, how the quad is tracked, what it waits for" width="640">

2. Press **Up** again: the AR panel, with a card for each game.

   <img src="../assets/ar/panel.jpg" alt="The AR panel: the game's name and what it is, a row of games, and the settings under them" width="720">

3. **Left** and **Right** choose a game, **OK** plays it. The label over OK says what your quad still lacks for it:

   | It says | It means |
   |---|---|
   | `READY` | Go. (It says nothing about where you fly) |
   | Amber: `WAITING FOR GPS: 4`, `LEARNS THE QUAD FIRST` | It comes by itself. Wait, or fly |
   | An outline: `NEEDS GPS`, `NO FLIGHT CONTROLLER DATA` | Something to put right: [see below](#what-it-says-and-what-to-do) |

4. **OK** again on the game that is on opens its **options**, if it has any. Left and Right change one; it is kept at once.

   <img src="../assets/ar/options.jpg" alt="Air Race's options: Race Level and Gate Distance" width="720">

   OK on the game that is on, if it has no options, closes the panel.
5. **Back** goes one step back: from the options to the games, and from the games out of the panel. Stop there: with only the strip up,
   **Down** or **Back** turns all of AR off.

The goggles remember the game. If AR was on last time, the strip is there as soon as the quad is linked, and the first **Up** opens the
panel. With no quad linked the strip goes after 8 seconds: press **Up** again. (**Back** opens the gallery only when the strip is not up.)

**The settings** are under the games: **Down**, then **Right** as far as **ALL SETTINGS**, OK.

## 3. The first flight

The first flight of each quad is for learning it: how its camera sits and how wide it sees.

1. Wait for the GPS. **Aim for 14 satellites**; with 6 it starts, but gates will be metres off.
2. Arm, take off, and fly and turn normally over open ground. `LEARNING THIS QUAD` counts up; it takes half a minute to a minute.
   Circles both ways are quickest. Hovering teaches it nothing.
3. `NO HEADING YET: FLY FORWARD A FEW SECONDS` is said on most flights: do that, and the world comes up where it belongs.
4. The game starts by itself.

The next flights of that quad start with what was learned. If you change the camera or its angle a lot, let it learn anew: fpvOS
Companion, Configuration, AR, the quad, **Learn again**.

**In the air:** **Down** starts the game again. (In Coin Run, twice within 4 seconds throws the coins and the best time away for new ones.) The strip goes away 4 seconds after arming. Land and disarm to change the game.

## The games

| Game | What you do | Needs a GPS | Its options |
|---|---|---|---|
| **AR Gates** | Race a course you recorded, or [one the goggles make](#courses-the-goggles-make), with lap times | yes | **Course** (Recorded, Easy, Medium, Hard) and its number; your courses; **Ghost Quad** (your best lap beside you), **Ghost Lines** (the ways you flew), **Pace Rabbit** (your best lap, a little faster). The best lap is kept for each course, also when the goggles are turned off; the ghost lines go when you choose another game |
| **Pop-up Gates** | One gate at a time, for a few seconds. Gates in a row score more | no | **Gates**: a map of yours, made in the fpvOS Companion's Map Editor |
| **Coin Run** | 20 coins against the clock, in any order. The first time at a place, fly round: coins are left where you fly | yes | |
| **Freestyle Playground** | A tower to dive, a box that asks for a trick, a gate to loop, and more to fly through at the higher levels | yes | **Level**: Easy; Medium adds a chimney and a crane; Hard also a block, a bridge and a corkscrew. The best score is kept for each. **Height** of the tower: 30, 40, 50 or 60 m. In flight, hold USER1 for a second for the next one |
| **Air Race** | 12 gates; fly each as the drawing in it shows | yes | **Race Level** (Easy, Medium, Hard), **Gate Distance** |
| **Bando** | A building of light. Through the lit gap scores, down the shaft scores most | yes | |
| **Snake** | Take the pellets, and do not fly into the way you flew | yes | |
| **Worlds** | An island with tunnels, or a canyon with a river | yes | **World**; **Art Style** (the island); **Canyon** (keep a number to fly it again) |
| **Lockdown** | Machines come in waves. Turn to face them and the gun fires | no | **Fire** (by itself, or with USER1), **Auto Aim**; **Arena**: a map of yours, from the same editor |

Where they put things: within 120 m of the take-off, with nothing to fly to under 3 m or over 60 m. With no GPS, outdoors: within 80 m and
not under 5 m. In a room: about 1 to 1.7 m up, and inside the floor if you set its size. They stay 5 m under your country's height limit, if the country is
set (SYSTEM, Country) and fpvOS knows its limit. Two exceptions: Bando's walls reach down to the ground, and AR Gates are where you put them.

**Heights are over the take-off**, not over a hill in front of you. The games are new: fly the first run of each one high and slow.

<img src="../assets/ar/air-race.jpg" alt="Air Race: a gate that asks for a 45 degree bank to the right" width="720">

## Your own courses

[USER1](#the-user1-button), a switch on your radio, is the easy way.

1. AR panel, **AR Gates**, OK to play it, OK again, **AR Courses**, **RECORD NEW COURSE**.
2. Arm and fly the course. A **short press** of USER1 puts a gate where the quad is.
3. **Hold** it for 2 seconds: the course is done, and the race is on.

No USER1? In the air, **Up** puts a gate 15 m ahead of the quad. Land, disarm, and choose **FINISH COURSE** in AR COURSES, before you turn the goggles off.

Fly through gate 1 to start a lap. **Down** sends you back to gate 1. The goggles keep each course with its best lap, and list those
near you (**Left** twice on one deletes it). You can also draw one on your computer with the fpvOS Companion's Map Editor and send it over USB.

## Courses the goggles make

No course of your own yet? AR panel, **AR Gates**, OK to play it, OK again, **Course**:

| Course | What is in it |
|---|---|
| **EASY** | Wide turns, small steps up and down, straights |
| **MEDIUM** | A slalom, a hairpin, a 10 m climb and a 10 m dive |
| **HARD** | A power loop, a split-S, a gate to dive through, and two more figures. Know these moves before you try it |

**Course Number**, 1 to 50, is another course. It comes up after the take-off, ahead of the quad: about 150 m wide and up to 100 m out,
or inside your [play area](#keep-it-inside-your-field-play-area), which is how to keep it away from trees and wires. A line shows the
way, loops too. The same number stands in the same place the next time, with its best lap, if you take off from where you did the first time.
A small area gets a smaller course; about 100 x 60 m has room for every level. **RECORDED** brings your own course back.

## Keep it inside your field: Play Area

Without one the games use a circle round the take-off. A play area keeps every gate and coin inside a field you have flown round.
Set one before you fly near anything.

<img src="../assets/ar/area.jpg" alt="Making a play area: three corners flown, the outline on the mini-map" width="720">

1. AR panel, **ALL SETTINGS**, **PLAY AREA**, OK.
2. Arm and fly to each corner. A short press of USER1 puts a corner there.
3. At the last corner press once more, then **hold** USER1 for 2 seconds. `PLAY AREA SET` says how large it is.

It takes 3 to 16 corners, 5 m or more apart. On a quad's first flight wait for `QUAD LEARNED`: until then no corner is taken.

No USER1? With the menu closed, **Up** puts a corner, **Down** takes the last one back, and **OK** opens the panel, where OK finishes it.

Keep the corners well clear of trees and wires: a GPS is some metres off, and differs from day to day. **It fences what the games
put up. It does not stop the quad.** The area is used again whenever you take off in it; **DELETE AREA**, OK twice, forgets it.

## Indoors, or without a GPS

Lockdown and Pop-up Gates follow the picture when Betaflight has no GPS, or no barometer. There is
nothing to switch on.

1. AR panel, one of the two games. In **ALL SETTINGS**, **ROOM SIZE**, OK: Left and Right choose the clear floor you have, OK takes it. For flying outside without a
   GPS choose **OUTDOORS**.

   <img src="../assets/ar/room.jpg" alt="Room Size: every size to choose from, drawn to scale" width="720">

2. Put the quad down in the middle of one side of that floor, its nose to the other side, and stand behind it.
3. **Leave it still for 2 seconds, then arm.** Every time.
4. The first flight learns the quad: look left **and** right until the game starts.

It needs light and something to look at: not the dark, a bare wall, or close over water or snow. What is put up moves a little with time,
by about a metre in 20 seconds. **It sees no walls, furniture or people:** nobody in the room but behind the quad.

A quad with a GPS is on OUTDOORS by itself.

## The USER1 button

One spring-loaded switch on the radio.

1. **Radio:** put the switch on a free channel.
2. **Betaflight, CLI:** make USER1 available. It is hidden until then. First look at what is there:

   ```
   get pinio_box
   ```

   **If a number other than 255 is there, your board switches something with it, often the camera or the video transmitter. Leave it where it is**,
   and put the 40 in the place of a 255: `40,255,255,255` becomes `40,255,255,40`. (If a 40 is there already, USER1 is available, but it may
   switch something too: see the board's manual.) With four times 255:

   ```
   set pinio_box = 255,255,255,40
   save
   ```

3. **Betaflight, Modes:** add USER1 on that channel, over the pressed position.

| While | A short press | Held for 2 seconds |
|---|---|---|
| Making a play area | puts a corner | finishes it |
| Recording a course | puts a gate | finishes it |
| Racing | nothing (it says so) | nothing |
| AR Gates, no course chosen | starts a new course, with its first gate here | nothing |
| Lockdown, with Fire on USER1 | a shot | goes on firing |
| Coin Run, no play area | starts again; twice within 4 seconds: new coins | nothing |
| Freestyle Playground | puts everything up somewhere else | after 1 second: the next height |
| Any other game | puts everything up somewhere else | nothing |

Hold each press a moment: one under a tenth of a second can be missed.

## Everything else in the panel

Under the games, and in **ALL SETTINGS**. They are the same for every game.

| | |
|---|---|
| **HOME POINT** | A post of light where Betaflight has home, with the distance and an arrow. `NO RESCUE HOME`: GPS Rescue has nowhere to go |
| **CEILING**, **CEILING HEIGHT** | A net of light at the height limit when you come near it. By country (SYSTEM, Country) or your own. An aid, not legal advice |
| **MINI-MAP** | From above, north up. If the video is lost it stays, with where the quad was last seen |
| **SIGNAL MAP** | Where the video link is strong or weak, as dots in the air |
| **SOUNDS** | How loud the games are. They come out of your screen or headphones, over HDMI. Battery and other warnings stay on the beeper, and the games go quiet for them |
| **GYRO** | Leave it on AUTO |

The fpvOS Companion has the same settings, and more for each quad, under Configuration, AR.

## More games: mods

Anyone can write a game for fpvOS. To put one on:

- **With the fpvOS Companion** in Chrome or Edge: connect the goggles by USB, open **Mods**, and choose one from the catalog, give the address of its
  repository on GitHub, or choose a zip. It shows what it found, and puts it on only when you say so.
- **By hand:** copy the mod's folder or zip into `fpvos/mods` on the goggles' SD card, on the drive with your recordings (make the folder if it is
  not there), and start the goggles. A mod that says `PUT IT ON WITH THE COMPANION` cannot be put on this way.

It is then a card after the games that came with fpvOS. Its page says `THIRD-PARTY` and who made it. A mod runs in a box: it cannot change
your radio, your settings or your warnings, and one that goes wrong is stopped (`MOD STOPPED`) while your picture goes on. **It is still a stranger's
game:** nobody has checked that it is a good idea at your field.

To take one off: the Companion's Mods page. Or on the goggles: play it, OK again for its page, **REMOVE THIS MOD**, and in the list **Left** twice. An update
of fpvOS keeps the mods on the SD card, and their options.

## What it says, and what to do

| It says | Do this |
|---|---|
| `NO QUAD LINKED`, `CHECKING` | Power the quad, and wait a few seconds |
| `UPDATE THE AIR UNIT FOR AR` | Put the same fpvOS release on the air unit as on the goggles |
| `NOTHING FROM THE FLIGHT CONTROLLER`, `NO FLIGHT CONTROLLER DATA` | Both UART wires, TX to RX and RX to TX, and MSP on for that port |
| `AR NEEDS BETAFLIGHT`, `NEEDS BETAFLIGHT` | INAV and others do not work with it |
| `NEEDS GPS`, `NEEDS A BAROMETER`, `NEEDS AN ACCELEROMETER`, or `NO ... IN BETAFLIGHT` | Turn it on in Betaflight; look at its wiring |
| `GPS TOO SLOW`, `GPS UNDER 5 HZ` | The GPS's rate in Betaflight: [above](#1-set-up-betaflight) |
| `WAITING FOR GPS: 5 SATELLITES` | Wait, under open sky |
| `WAITING FOR HOME`, `NEEDS A GPS FIX WHEN ARMED` | You armed too early. Land, disarm, wait for the satellites, arm again |
| `LEARNING THIS QUAD` | Fly and turn, both ways, for up to a minute |
| `NO HEADING YET: FLY FORWARD A FEW SECONDS` | Do that. Hovering does not help |
| `INACCURATE HEADING: FLY A BIT TO SETTLE IT` | The world is being turned into place. Fly on for some seconds before you trust a gate |
| `LEAVE THE QUAD STILL FOR 2 SECONDS, THEN ARM` | Without a GPS: disarm, put it down, wait, arm |
| `LOST TRACK OF WHERE IT IS: LAND, THEN ARM AGAIN` | Without a GPS: it saw too little for too long |
| `NEEDS A COURSE`, `NO COURSE NEAR HERE` | Record one here |
| `OUT OF THE PLAY AREA: FLY BACK`, `TOO FAR OUT: FLY BACK` | Do that. New gates wait until you are back |
| `THE PLAY AREA IS TOO SMALL FOR THIS` | Make a larger one, or play something else |
| `TURN TO THE MARKER: IT COMES UP THERE`, `FLY TO THE MARKER: IT COMES UP THERE` | A world is ready and waits for you to face it, or to be away from where it comes up |
| `MOD STOPPED` | The mod has a fault. Take another game, and tell its author what the second line says |

Nothing at all when you press **Up**? The quad must be disarmed, the menu and the gallery closed, the picture digital and not analog, and the receiver a VRX Pro.

## The picture swims, or gates are off

- **Gates shake or lag, most of all when you turn:** the flight controller answers too slowly. Do the `serial_update_rate_hz` step
  [above](#1-set-up-betaflight), and look at its CPU load.
- **Everything is off by some metres:** more satellites. Under 14 the position is not good enough to race by.
- **Everything turns after take-off:** a compass that is wrong. Fly forward and it settles; calibrate the compass, or turn it off.
- **It never fits, on every flight:** let the quad be learned again (Companion, Configuration, AR).
- **Gates slide along the way you fly:** on the same page set **GPS delay** for that quad to **Custom**, and change the number. A gate that slides ahead of you wants a higher number.

Still wrong? Ask on [Discord](https://discord.gg/CXhNKYFF2v), and say which air unit, flight controller and GPS you have.
**Do not post the `.kar` files** the goggles save beside your recordings: they show how you flew, and older ones where.
