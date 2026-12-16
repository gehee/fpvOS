<div align="center">

<img src="assets/fpvos-logo.png" alt="fpvOS" width="460">

### Open firmware for digital FPV: Caddx, BETAFPV and Skyzone.

**Install it from your browser, fly.**

[![Download](https://img.shields.io/badge/Download-latest%20release-8be36f)](https://github.com/gehee/fpvOS/releases/latest)
[![Discord](https://img.shields.io/badge/Discord-join%20the%20server-5865F2?logo=discord&logoColor=white)](https://discord.gg/CXhNKYFF2v)

[Why fly it](#why-fly-it) · [Install](#install) · [FAQ](docs/FAQ.md) · [Hardware support](#hardware-support) · [Help and docs](#help-and-docs)

`GPLv3` · `status: beta, flies today`

<br>

<img src="assets/link-up-and-arm.webp" alt="The fpvOS idle screen, then the live picture as the aircraft links up and arms" width="720">
<br><sub>The idle screen, then the warp into the live picture as the aircraft links up.<br>▶ <a href="https://youtu.be/LEFZF-XOgMg">Watch a full flight on YouTube</a></sub>

</div>

---

fpvOS replaces the stock firmware on AR8030 digital FPV gear with an open one:
air units, receivers and goggles from Caddx, BETAFPV and Skyzone. The receivers
and goggles run the same Kestrel interface, and the radio runs an open firmware
on both ends, [Open8030](https://github.com/gehee/Open8030) by
[mh1412](https://github.com/mh1412).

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
<td width="40%"><b>Record and play back on the receiver.</b><br><br><b>FPV</b> keeps the camera's stream, <b>SCREEN</b> records video and HUD together at up to 100 fps, and the gallery plays, seeks and deletes without a computer.</td>
<td align="center"><img src="assets/gallery.webp" alt="The DVR gallery on the receiver" width="440"></td>
</tr>
<tr>
<td width="40%"><b>Yours.</b><br><br>Five themes, settings for camera, video, radio and display, and every pixel on screen is code you can read and change.</td>
<td align="center"><img src="assets/themes.webp" alt="The HUD in each of the five themes in turn: KESTREL, EMBER, ICE, MONO and VIOLET" width="440"></td>
</tr>
</table>

The goal is zero regressions: anything stock does, fpvOS should do. The full
tour is in the [user guide](docs/GUIDE.md); questions in the [FAQ](docs/FAQ.md).

## Install

**Air units, receivers and goggles:** open the
**[fpvOS Flasher](https://gehee.github.io/fpvOS_flasher/)** in Chrome or Edge,
plug the device in over USB, press **Connect**, then **Install**. The page finds
the device and picks its firmware.

- **On macOS and Windows**, the first install on a stock BETAFPV P1 Air, P1 HD
  VRX, VR04 goggles or Skyzone SteadyDigital goes through the **fpvOS Flasher
  Companion** app, which the page offers when it's needed. On Linux and ChromeOS
  the page does it itself.
- **Stock is kept.** fpvOS installs on the flash bank stock isn't running
  from: see [Back to stock](#back-to-stock).

**Caddx Ascent VRX Pro:** it boots fpvOS from a microSD card instead.

1. **Write** [`fpvos-ascent-vrxpro-<version>.img.xz`](https://github.com/gehee/fpvOS/releases/latest)
   from the latest release to a microSD card (2 GB or more) with
   [balenaEtcher](https://etcher.balena.io/), as it is: no unpacking.
2. **Put the card in the VRX Pro and power it on.** The fpvOS idle screen means
   you're on fpvOS.
3. **Flash your air unit with fpvOS too**, from the [flasher](https://gehee.github.io/fpvOS_flasher/), then fly. A stock air
   unit links, but its picture has too many artifacts to fly.

Nothing is written to the VRX Pro itself: **pull the card and it boots exactly
as before.** Step by step: **[docs/INSTALL.md](docs/INSTALL.md)**.

## Back to stock

| Device | How |
|---|---|
| **Ascent VRX Pro** | Take the card out: it boots stock, which fpvOS never touched. |
| **Ascent Lite and Lite+** | Connect it to the [flasher](https://gehee.github.io/fpvOS_flasher/) and press **Tools › Switch to stock**: it restarts into the stock firmware kept on its other bank. You can also always flash the original firmware with fpvOS flasher. |
| **Ascent VRX** | Download Caddx's VRX update for the stock version the VRX had, and install it from the [flasher](https://gehee.github.io/fpvOS_flasher/) with **Choose a local file**: the flasher checks it matches the stock system still on the VRX, and puts back its kernel. |
| **P1 Air, P1 HD VRX, VR04 HD and HD Pro, SteadyDigital** | Connect it to the [flasher](https://gehee.github.io/fpvOS_flasher/) and press **Tools › Switch to stock**: it restarts into the stock firmware kept on its other bank. fpvOS stays installed on its own bank, and starts again once you install it from the flasher. |

## Hardware support

Every device below is verified and has its firmware on the
[releases page](https://github.com/gehee/fpvOS/releases/latest).

**Everything on fpvOS links with everything else on fpvOS:** any of these air
units flies with any of these receivers and goggles, whatever the brand.

| Brand | Device | Role | Install | On fpvOS |
|---|---|---|---|---|
| Caddx | **Ascent Lite+** | air unit | [Flasher](https://gehee.github.io/fpvOS_flasher/) | 720p60/100, 864p120/144, 1080p60/100 |
| | **Ascent Lite** | air unit | [Flasher](https://gehee.github.io/fpvOS_flasher/) | 720p60/100, 864p120, 1080p60/100 |
| | **Ascent VRX Pro** | receiver | microSD card | HDMI, up to 1080p120 |
| | **Ascent VRX** | receiver | [Flasher](https://gehee.github.io/fpvOS_flasher/) | HDMI, up to 1080p60 or 720p120 |
| | **Ascent Goggles CX10** | goggles | — (experimental board target, see `br-external/board/ascent-f401/README.md`) | internal 1080p screen; clean-build colours not yet correct |
| BETAFPV | **P1 Air** | air unit | [Flasher](https://gehee.github.io/fpvOS_flasher/) | 720p60/90/100, 1080p60 |
| | **P1 HD VRX** (Standard and Nano) | receiver | [Flasher](https://gehee.github.io/fpvOS_flasher/) | HDMI, up to 1080p60 |
| | **VR04 HD** and **VR04 HD Pro** | goggles | [Flasher](https://gehee.github.io/fpvOS_flasher/) | screen, up to 1080p60 or 720p60 |
| Skyzone | **SteadyDigital** | receiver | [Flasher](https://gehee.github.io/fpvOS_flasher/) | HDMI, up to 1080p60 |
| HGLRC | **Draco VRX** (experimental) | receiver | [by hand](br-external/board/draco/README.md) | HDMI, up to 1080p60 |

The Ascent VRX, the P1 units, the SteadyDigital and the Draco are built on Artosyn's
AR9311: fpvOS runs its own Linux 6.18 on them, with Wave5 hardware decoding and
the AR8030 radio on Open8030. They install to internal flash, into the bank
stock isn't running from, and keep stock in the other one.

The features fpvOS has on each device, and each device's specs (SoC, RAM,
kernel, decoder and decode time, sensor, video modes), are in
**[docs/HARDWARE.md](docs/HARDWARE.md)**.

**Known issues in 2026.11.beta1:**

- **Ascent VRX:** fpvOS doesn't use its battery clock yet, so the time is lost
  at power-off until the flasher syncs it again.
- **HDMI on the AR9311 receivers:** the output modes aren't filtered by what
  the screen supports yet.

## Before you fly

fpvOS is **beta** software, and it runs the video link you fly by.

- **Keep a way back.** On the VRX Pro, a stock card; on every other device,
  the flasher's way back to stock.
- **A freeze or a dropout mid-flight can cost you the aircraft, or worse.**
  Bench-test it, then fly line-of-sight or over open ground until you trust it.
- **RF compliance is your responsibility.** Check your country's rules for 5 GHz
  video transmitters.
- **The VRX Pro's WiFi access point is 2.4 GHz,** off at every boot. Switched on, it sits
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

Built on Artosyn's AR8030 and AR9311, and on hardware by Caddx, BETAFPV and Skyzone, with thanks. Thank you to [mh1412](https://github.com/mh1412) for [Open8030](https://github.com/gehee/Open8030), the open radio firmware fpvOS runs on both ends. [GPLv3](LICENSE), details in [About](docs/ABOUT.md#license).

**fpvOS**: the whole link is open now, from the camera to the screen.

</div>
