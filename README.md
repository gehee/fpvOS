<div align="center">

<img src="assets/fpvos-logo.png" alt="fpvOS" width="460">

### Open firmware for digital FPV: Caddx, BETAFPV, Skyzone and HGLRC.

**Install it from your browser, fly.**

[![Download](https://img.shields.io/badge/Download-latest%20release-8be36f)](https://github.com/gehee/fpvOS/releases/latest)
[![Discord](https://img.shields.io/badge/Discord-join%20the%20server-5865F2?logo=discord&logoColor=white)](https://discord.gg/CXhNKYFF2v)

[AR games](#ar-games) · [Why fly it](#why-fly-it) · [New in 2026.12](#new-in-202612) · [Install](#install) · [FAQ](docs/FAQ.md) · [Hardware support](#hardware-support) · [Help and docs](#help-and-docs)

`GPLv3` · `status: beta, flies today`

<br>

<img src="assets/link-up-and-arm.webp" alt="The fpvOS idle screen, then the live picture as the aircraft links up and arms" width="720">
<br><sub>The idle screen, then the warp into the live picture as the aircraft links up.<br>▶ <a href="https://youtu.be/LEFZF-XOgMg">Watch a full flight on YouTube</a></sub>

</div>

---

fpvOS replaces the stock firmware on AR8030 digital FPV gear with an open one:
air units, receivers and goggles from Caddx, BETAFPV, Skyzone and HGLRC. The receivers
and goggles run the same Kestrel interface, and the radio runs an open firmware
on both ends, [Open8030](https://github.com/gehee/Open8030) by
[mh1412](https://github.com/mh1412).

## AR games

<div align="center">

<a href="https://youtu.be/_TAbjSvyNkA"><img src="https://i.ytimg.com/vi/_TAbjSvyNkA/maxresdefault.jpg" alt="Watch the fpvOS AR games video: a floating island drawn over the live picture" width="720"></a>
<br><sub>▶ <a href="https://youtu.be/_TAbjSvyNkA">Watch the AR games on YouTube</a></sub>

</div>

Race gates, tunnels, a floating island and a building made of light, drawn live
in your goggles while you fly a real quad:

- **Race:** place your own **AR Gates** from the air, or fly a course the goggles
  make, easy to hard, and chase your best lap's **Ghost Quad**. Or bank to the
  angle each gate shows in **Air Race**.
- **Explore:** in **Worlds**, thread a floating island's tunnels or follow a
  canyon's river; fly through the **Bando**, or loop and dive in the
  **Freestyle Playground**.
- **Play:** **Lockdown**, **Snake**, **Pop-up Gates** and **Coin Run**. Lockdown
  and Pop-up Gates also work indoors, without a GPS.
- **Add more:** each game is a mod. Put on others with the
  [Companion](https://gehee.github.io/fpvOS_companion/), and take them off again.
- **Signal Map** shows where your video link is strong or weak.

**You need** an Ascent VRX Pro, an fpvOS air unit on the same release, and
a quad running Betaflight, for most games with a barometer and a GPS (M10
recommended, M8 compatible). **[How to set it up and fly it](docs/AR.md)**, step
by step. In short: with the quad disarmed, press **Up** on the live picture to turn AR
on, and **Up** again to choose a game.

The games can't see trees, wires or people: fly somewhere open, and follow your
local rules.

## Why fly it

<table>
<tr>
<td width="40%"><b>Low latency, and it stays there.</b><br><br><b>27.5 ms</b> median glass to glass (<b>25 ms</b> with screen tearing): an Ascent Lite+ with the fpvOS air image at 864p120, and a VRX Pro driving a 120 Hz screen. Measured with an LED in front of the camera and a photodiode on the screen (<a href="docs/LATENCY.md">details</a>). No keyframe spikes, and each picture is decoded as its slices arrive.<br><br>The stats screen shows it live: latency per stage, frame pacing, the link and temperatures.</td>
<td align="center"><img src="assets/stats.webp" alt="The stats screen" width="440"></td>
</tr>
<tr>
<td width="40%"><b>A HUD that flies with you.</b><br><br>A GPU scene that banks with the aircraft, from the camera's IMU or the flight controller's gyro, over your Betaflight OSD. Turn it on or off, or choose how far it moves, in <b>HUD › Dynamic HUD</b>.</td>
<td align="center"><img src="assets/arming-flight.webp" alt="The canopy HUD as the quad arms, takes off and banks over a field" width="440"><br><sub>▶ <a href="https://youtu.be/LEFZF-XOgMg">The full flight</a></sub></td>
</tr>
<tr>
<td width="40%"><b>Let your friends watch.</b><br><br>Phones join the VRX Pro's WiFi and open <code>192.168.4.1</code>: your live view, HUD and all, and your recordings. No app.</td>
<td align="center"><img src="assets/spectator-live.webp" alt="The spectator view's LIVE tab in a phone browser" height="300">&nbsp;&nbsp;<img src="assets/spectator-gallery.webp" alt="The spectator view's GALLERY tab in a phone browser" height="300"></td>
</tr>
<tr>
<td width="40%"><b>Record and play back on the receiver.</b><br><br><b>FPV</b> keeps the camera's stream, <b>SCREEN</b> records video and HUD together at up to 100 fps, and the gallery plays, seeks and deletes without a computer. <b>Record on Arm</b> starts it for you, and <b>USB Storage</b> turns the receiver into a USB drive.</td>
<td align="center"><img src="assets/gallery.webp" alt="The DVR gallery on the receiver" width="440"></td>
</tr>
<tr>
<td width="40%"><b>Yours.</b><br><br>Five themes, a canopy HUD whose every spot you choose from the <a href="https://gehee.github.io/fpvOS_companion/#configure">Companion</a>, settings for camera, video, radio and display, and every pixel on screen is code you can read and change.</td>
<td align="center"><img src="assets/themes.webp" alt="The HUD in each of the five themes in turn: KESTREL, EMBER, ICE, MONO and VIOLET" width="440"></td>
</tr>
</table>

The goal is zero regressions: anything stock does, fpvOS should do. The full
tour is in the [user guide](docs/GUIDE.md); questions in the [FAQ](docs/FAQ.md).

## New in 2026.12

- **[AR games](#ar-games)** on the VRX Pro: race gates, a floating island, a
  bando and more, drawn over your live picture.
- **More hardware:** the BETAFPV P1 AIO, and, experimental, the Ascent GT Pro 4W,
  the Ascent Nexus X5 / X5S and the HGLRC Draco VRX.
- **More camera modes:** 4:3 the full height of the screen, 50 fps modes for
  100 Hz screens, 720p100 on the P1 Air, and 1080p120 from an Ascent Lite+ on a
  VRX Pro. **Video Mode** lists every size and rate your air unit has.
- **Smoother, sooner:** **Refresh Sync › LEAD** has the camera follow your
  screen, and **Calibrate Screen** finds the refresh rates a screen really holds.
- **One interface on every receiver:** the AR9311 receivers and goggles have the
  VRX Pro's menus, HUD, stats and gallery.
- **Recording:** Record on Arm, one MP4 with the HUD and gyro as tracks, and the
  card as a USB drive ([USB Storage](docs/USB-STORAGE.md)).
- **Freestyle:** **Trick Score** reads flips, rolls and spins from the gyro and
  scores them in combos.
- **Your radio drives the menus:** [RC Buttons](docs/RC_BUTTONS.md), on the VRX Pro.
- **Analog video** on the VRX Pro, through
  [AnalogAscention](https://github.com/abdukir/AnalogAscention) (experimental).
- **Safer:** battery and link alerts with sounds, and an air unit that overheats
  on the bench turns its camera, then its radio, off.
- **The [fpvOS Companion](https://gehee.github.io/fpvOS_companion/)** takes over
  from the fpvOS Flasher.

## The fpvOS Companion

**[gehee.github.io/fpvOS_companion](https://gehee.github.io/fpvOS_companion/)**, in Chrome or Edge on a computer, with your
device on USB:

| | |
|---|---|
| **[Flasher](https://gehee.github.io/fpvOS_companion/#flasher)** | installs fpvOS, updates it, and goes back to stock |
| **[Configuration](https://gehee.github.io/fpvOS_companion/#configure)** | the canopy HUD's layout, the clock and time zone, bridge mode |
| **[Gallery](https://gehee.github.io/fpvOS_companion/#gallery)** | your recordings off the receiver: play, trim, and export with or without the HUD |
| **[Diagnostics](https://gehee.github.io/fpvOS_companion/#diagnostics)** | one file with the logs and screenshots a bug report needs |

## Install

**Air units, receivers and goggles:** open the
**[fpvOS Companion](https://gehee.github.io/fpvOS_companion/#flasher)** in Chrome or Edge,
plug the device in over USB, press **Connect**, then **Install**. The page finds
the device and picks its firmware.

- **On macOS and Windows**, the first install on a stock BETAFPV, Skyzone or
  HGLRC device goes through the **Companion's desktop app**, which the page
  offers when it's needed. On Linux and ChromeOS the page does it itself.
- **A P1 Air, P1 HD VRX or VR04 goggles on 2026.11 or older** can't update
  directly: switch it back to stock first, then install 2026.12. Later updates
  are direct.
- **Stock is kept.** fpvOS installs on the flash bank stock isn't running
  from: see [Back to stock](#back-to-stock).

**Caddx Ascent VRX Pro:** it boots fpvOS from a microSD card instead.

1. **Write** `fpvos-ascent-vrxpro-<version>.img.xz`, linked under the device list
   on the [Companion's Flasher page](https://gehee.github.io/fpvOS_companion/#flasher),
   to a microSD card (2 GB or more; [some cards don't start](docs/INSTALL.md#which-card)) with
   [balenaEtcher](https://etcher.balena.io/), as it is: no unpacking.
2. **Put the card in the VRX Pro and power it on.** The fpvOS idle screen means
   you're on fpvOS.
3. **Flash your air unit with fpvOS too**, from the
   [Companion](https://gehee.github.io/fpvOS_companion/#flasher), then fly. A stock air unit links, but its picture has too many artifacts to fly.

Nothing is written to the VRX Pro itself: **pull the card and it boots exactly
as before.** Step by step: **[docs/INSTALL.md](docs/INSTALL.md)**.

## Back to stock

| Device | How |
|---|---|
| **Ascent VRX Pro** | Take the card out: it boots stock, which fpvOS never touched. |
| **Ascent Lite and Lite+** | Connect it to the [Companion](https://gehee.github.io/fpvOS_companion/#flasher) and press **Tools › Switch to stock**: it restarts into the stock firmware kept on its other bank. You can also flash the original firmware from the Companion at any time. |
| **Ascent GT Pro 4W, Nexus X5 / X5S** | Connect it to the [Companion](https://gehee.github.io/fpvOS_companion/#flasher) and press **Tools › Switch to stock**: it restarts into the stock firmware kept on its other bank. |
| **Ascent VRX** | Download Caddx's VRX update for the stock version the VRX had, and install it from the [Companion](https://gehee.github.io/fpvOS_companion/#flasher) with **Choose a local file**: the Companion checks it matches the stock system still on the VRX, and puts back its kernel. |
| **P1 Air, P1 AIO, P1 HD VRX, VR04 HD and HD Pro, SteadyDigital, Draco A2 Pro Air, Draco VRX** | Connect it to the [Companion](https://gehee.github.io/fpvOS_companion/#flasher) and press **Tools › Switch to stock**: it restarts into the stock firmware kept on its other bank. fpvOS stays installed on its own bank, and starts again once you install it from the Companion. |

## Hardware support

The [Companion](https://gehee.github.io/fpvOS_companion/#flasher) has the latest
firmware for every device below, except the Draco A2 Pro Air and the DJI Goggles 3,
which no release has an image for yet.

**Everything on fpvOS links with everything else on fpvOS:** any of these air
units flies with any of these receivers and goggles, whatever the brand. The DJI
Goggles 3 are the exception: they do not pair with the Ascent GT Pro 4W yet.

| Brand | Device | Role | Install | On fpvOS |
|---|---|---|---|---|
| Caddx | **Ascent Lite+** | air unit | [Companion](https://gehee.github.io/fpvOS_companion/#flasher) | 720p50/60/100, 864p120/144, 1080p50/60/100/120 (120: 97% of the width) |
| | **Ascent Lite** | air unit | [Companion](https://gehee.github.io/fpvOS_companion/#flasher) | 720p50/60/100, 864p120, 1080p50/60/100 |
| | **Ascent GT Pro 4W** (experimental) | air unit | [Companion](https://gehee.github.io/fpvOS_companion/#flasher) | 720p50/60, 1080p50/60 |
| | **Ascent Nexus X5 / X5S** (experimental) | air unit | [Companion](https://gehee.github.io/fpvOS_companion/#flasher) | 720p60/100, 864p120/144, 1080p60/100 |
| | **Ascent VRX Pro** | receiver | microSD card | HDMI, up to 1080p120 |
| | **Ascent VRX** | receiver | [Companion](https://gehee.github.io/fpvOS_companion/#flasher) | HDMI, up to 1080p60 or 720p120 |
| | **Ascent Goggles CX10** (experimental) | goggles | not installable yet: [build only](br-external/board/ascent-f401/README.md) | 1080p screen; colours still wrong |
| BETAFPV | **P1 Air** | air unit | [Companion](https://gehee.github.io/fpvOS_companion/#flasher) | 720p50/60/90/100, 1080p50/60 |
| | **P1 AIO** | air unit | [Companion](https://gehee.github.io/fpvOS_companion/#flasher) | 720p50/60/90/100, 1080p50/60 |
| | **P1 HD VRX** (Standard and Nano) | receiver | [Companion](https://gehee.github.io/fpvOS_companion/#flasher) | HDMI, up to 1080p60 |
| | **VR04 HD** and **VR04 HD Pro** | goggles | [Companion](https://gehee.github.io/fpvOS_companion/#flasher) | screen, up to 1080p60 or 720p60 |
| Skyzone | **SteadyDigital** | receiver | [Companion](https://gehee.github.io/fpvOS_companion/#flasher) | HDMI, up to 1080p60 |
| HGLRC | **Draco A2 Pro Air** (experimental, A2 or A1 Lite camera) | air unit | [Companion](https://gehee.github.io/fpvOS_companion/#flasher), with an image you build | 720p60 |
| | **Draco VRX** (experimental) | receiver | [Companion](https://gehee.github.io/fpvOS_companion/#flasher) | HDMI, up to 1080p60 |
| DJI | **Goggles 3** (experimental) | goggles | no release: a [TinkerGlass](https://github.com/tinkerglass-org/tinkerglass) mod to [build yourself](docs/BUILD.md#the-dji-goggles-3) | bench only, not flown; keeps DJI's system |

The Ascent VRX, the P1 units, the SteadyDigital and the Dracos are built on Artosyn's
AR9311: fpvOS runs its own Linux 6.18 on them, with Wave5 hardware decoding and
the AR8030 radio on Open8030. They install to internal flash, into the bank
stock isn't running from, and keep stock in the other one.

The features fpvOS has on each device, and each device's specs (SoC, RAM,
kernel, decoder and decode time, sensor, video modes), are in
**[docs/HARDWARE.md](docs/HARDWARE.md)**.

**Known issues in 2026.12:**

- **4:3, the 50 fps modes and 1080p120 are new:** try them close by first.
- **Two fpvOS links close to each other, both on AUTO HOP,** can land on the
  same channel. Give each pilot a fixed channel, far apart.
- **Ascent Nexus X5 / X5S:** needs 2026.12.beta2 or newer.

More in [Troubleshooting](docs/TROUBLESHOOTING.md#known-issues).

## Before you fly

fpvOS is **beta** software, and it runs the video link you fly by.

- **Keep a way back.** On the VRX Pro, a stock card; on every other device,
  the Companion's way back to stock.
- **A freeze or a dropout mid-flight can cost you the aircraft, or worse.**
  Bench-test it, then fly line-of-sight or over open ground until you trust it.
- **RF compliance is your responsibility.** Check your country's rules for 5 GHz
  video transmitters.
- **The VRX Pro's WiFi is 2.4 GHz,** off until you switch it on, and then on at every boot. It sits
  next to a 2.4 GHz RC link: plug in an external antenna and range-test first.
- **No warranty.** Provided as is, at your own risk: sections 15 and 16 of the
  [GPLv3](LICENSE).

## Help and docs

| | |
|---|---|
| [Install](docs/INSTALL.md) · [User guide](docs/GUIDE.md) · [Hardware](docs/HARDWARE.md) · [FAQ](docs/FAQ.md) · [Troubleshooting](docs/TROUBLESHOOTING.md) | flying it, and the known issues |
| [Discord](https://discord.gg/CXhNKYFF2v) · [Report a bug](https://github.com/gehee/fpvOS/issues/new/choose) · [Releases](https://github.com/gehee/fpvOS/releases) | questions, bugs, what changed ([SUPPORT.md](SUPPORT.md)) |
| [About](docs/ABOUT.md) · [Building](docs/BUILD.md) · [Architecture](docs/ARCHITECTURE.md) · [Kernel](docs/KERNEL.md) · [Contributing](CONTRIBUTING.md) | how it's made, and changing it |

<div align="center">

Built on Artosyn's AR8030 and AR9311, and on hardware by Caddx, BETAFPV, Skyzone and HGLRC, with thanks. Thank you to [mh1412](https://github.com/mh1412) for [Open8030](https://github.com/gehee/Open8030), the open radio firmware fpvOS runs on both ends. [GPLv3](LICENSE), details in [About](docs/ABOUT.md#license).

**fpvOS**: the whole link is open now, from the camera to the screen.

</div>
