# Hardware

What fpvOS does on each device it runs on, and each device's specs, as of
2026.11.beta1. How each device installs and goes back to stock is in the
[README](../README.md#install).

## Features

✅ works on that device · ❌ not yet · — not on that device · ? not checked yet

Everything on fpvOS links with everything else on fpvOS: any air unit below
flies with any receiver or goggles below. A stock air unit links too, but its
picture has too many artifacts to fly.

**Air units**

| Feature | Ascent Lite | Ascent Lite+ | P1 Air |
|---|---|---|---|
| Video to every fpvOS receiver and goggles | ✅ | ✅ | ✅ |
| Video modes | 720p60/100, 864p120, 1080p60/100 | 720p60/100, 864p120/144, 1080p60/100 | 720p60/90/100, 1080p60 |
| Steady latency: intra refresh instead of keyframe bursts | ✅ | ✅ | ✅ |
| Latency measured end to end, capture to screen | ✅ | ✅ | ✅ |
| Camera settings (EV, white balance, 3D DNR, rotation, video modes) | ✅ | ✅ | ✅ |
| Max Exposure and White Balance Lock, live | ✅ | ✅ | ✅ |
| Reactive HUD | ✅ camera IMU | ✅ flight controller gyro | ✅ flight controller gyro |
| Flight controller telemetry and Betaflight OSD over MSP | ✅ | ✅ | ✅ |
| Bitrate up to 40 Mbit/s, with a cap from the receiver | ✅ | ✅ | ✅ |
| Automatic 40 MHz width | ✅ | ✅ | ✅ |
| AUTO TX power, up to the unit's own top level | ✅ 19 dBm | ✅ 26 dBm | ✅ 23 dBm |
| Thermal back-off: low power on the bench, TX capped in flight | ✅ | ✅ | ✅ |
| Bridge mode: the radio over USB for another device | ✅ | ✅ | ✅ kept across reboots |
| USB network (CDC-NCM, `192.168.2.1`) and SSH | ✅ | ✅ | ✅ |
| Install and update from the flasher | ✅ | ✅ | ✅ (Flasher Companion on macOS and Windows from stock) |
| Back to stock | ✅ stock kept on the other bank until an fpvOS update; the original firmware from the flasher at any time | ✅ as the Lite | ✅ stock kept on its other bank |

**Receivers and goggles**

| Feature | Ascent VRX Pro | Ascent VRX | P1 HD VRX | VR04 HD | VR04 HD Pro | SteadyDigital |
|---|---|---|---|---|---|---|
| Kestrel UI, menus driven by the keys | ✅ | ✅ | ✅ keypad | ✅ | ✅ | ✅ front keys |
| Screen | HDMI | HDMI | HDMI | internal panel | internal panel | HDMI |
| Live video from every fpvOS air unit, decoded as it arrives | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Canopy HUD, Betaflight OSD, five themes | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Stats screen: latency per stage, link, temperatures | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| DVR to the SD card, gallery (play, seek, delete) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| DVR › Format | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| RADIO › Link Profile (LOW LATENCY, BALANCED, QUALITY) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Channel FIXED, AUTO and AUTO HOP | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Automatic 40 MHz width, AUTO TX power | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Remembers every paired air unit | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| DISPLAY › Screen Mode | ✅ | ✅ six HDMI modes | ✅ | — fixed panel | — fixed panel | ✅ |
| Refresh Sync: the screen follows the camera | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| WiFi spectator view for phones | ✅ | — | — | — | — | — |
| Settings and pairing kept across reboots and updates | ✅ on the card | ✅ internal flash | ✅ internal flash | ✅ internal flash | ✅ internal flash | ✅ internal flash |
| Time and time zone from the flasher | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Battery clock: the time kept through power-off | ✅ | ❌ not used yet | ✅ | ✅ | ✅ | ? |
| Supply voltage on the HUD (RX SUPPLY) | — | ✅ | ✅ | ✅ | ✅ | — |
| Status LEDs | — | — | ✅ | ✅ | ✅ | — |
| Bridge mode: the radio over USB for another device | — | ✅ | ✅ | ✅ | ✅ | ✅ |
| USB network (CDC-NCM, `192.168.3.1`) and SSH | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Install and update | ✅ write a new card | ✅ flasher | ✅ flasher | ✅ flasher | ✅ flasher | ✅ flasher |
| Back to stock | ✅ take the card out | ✅ Caddx's own VRX update, from the flasher | ✅ stock kept on its other bank | ✅ stock kept on its other bank | ✅ stock kept on its other bank | ✅ stock kept on its other bank |

On macOS and Windows, the first install on a stock P1 HD VRX, VR04 HD, VR04 HD
Pro or SteadyDigital goes through the fpvOS Flasher Companion app, which the
flasher offers when it's needed.

**HGLRC Draco VRX (experimental).** A contributed port, built as a variant of
the SteadyDigital's image: the same runtime, kernel, decoder, radio profile and
updater. It has no column above until more units have run it. Checked on one
Draco (hardware B07) by the port's author: HDMI video, pairing and live video
from an Ascent Lite+, all eight front keys (the SteadyDigital's seven and a
REC key), the supply voltage readout, and install from stock, twice. Not on
this unit: bridge mode and a beeper. The flasher does not offer it yet: it
installs by hand, as its
[board notes](../br-external/board/draco/README.md#first-installation-from-b07)
describe, with stock kept on the other bank.

**Ascent Goggles CX10 (experimental):** an in-tree board target
(`br-external/board/ascent-f401/`) exists, but a clean build's
colours are still garbled and it is not installable for general
use yet; it is not in the tables above. See that directory's
README for verified vs unverified items.

## Specs

Every device uses an Artosyn AR8030 baseband for the radio. The decode times
below are what fpvOS measured on the bench, not the vendor's figures.

**Air units**

| Brand | Device | SoC, CPU | RAM | Sensor | Encoder | Video modes | IMU | Radio link |
|---|---|---|---|---|---|---|---|---|
| Caddx | **Ascent Lite** | HiSilicon Hi3516CV610, 2× Cortex-A7 | 128 MiB (64 Linux, 64 media) | CV2004 | H.265, sent slice by slice, intra refresh | 720p and 1080p up to 100 fps, 864p120 | camera IMU | SDIO |
| Caddx | **Ascent Lite+** | HiSilicon Hi3516CV610, 2× Cortex-A7 | 128 MiB (64 Linux, 64 media) | OS02K10 | H.265, sent slice by slice, intra refresh | 720p and 1080p up to 100 fps, 864p120, 864p144 | — | SDIO |
| BETAFPV | **P1 Air** | Artosyn AR9311, 2× Cortex-A53 | 256 MiB | SC231AI | Wave5 HEVC, 4 slices a picture, intra refresh | 1080p60, 720p60/90/100 | — | SDIO |

**Receivers and goggles**

| Brand | Device | SoC, CPU | RAM | fpvOS kernel | Decoder | Decode time | Video out | Radio link |
|---|---|---|---|---|---|---|---|---|
| Caddx | **Ascent VRX Pro** | Rockchip RK3568, 4× Cortex-A55 | 1 GiB | Linux 6.12.69 (Rockchip `develop-6.12`) | rkvdec2, H.264/H.265, decodes each slice as it lands | **2.0 ms** from the last slice to the frame (5.1 ms for a whole picture), 1080p100 | HDMI, up to 1080p120 | USB |
| Caddx | **Ascent VRX** (Gnd485) | Artosyn AR9311, 2× Cortex-A53 | 512 MiB (256 Linux, 256 codec) | Linux 6.18.36 | Wave5, H.264/H.265 | not measured yet | HDMI (Lontium LT9511): 720p50–120, 1080p50/60 | SDIO |
| BETAFPV | **P1 HD VRX** (Standard and Nano) | Artosyn AR9311, 2× Cortex-A53 | 256 MiB (148 Linux, 107 codec) | Linux 6.18.36 | Wave5, H.264/H.265 | not measured yet | HDMI (Lontium LT9611EX), up to 1080p60 | SDIO |
| BETAFPV | **VR04 HD** | Artosyn AR9311, 2× Cortex-A53 | 256 MiB (148 Linux, 108 reserved) | Linux 6.18.36 | Wave5, H.264/H.265 | 1080p60 played at 59.9 fps, no late frames (time per picture not measured yet) | internal 1920×1080 panel, 60 Hz | SDIO |
| BETAFPV | **VR04 HD Pro** | Artosyn AR9311, 2× Cortex-A53 | 256 MiB (148 Linux, 108 reserved) | Linux 6.18.36 | Wave5, H.264/H.265 | not measured yet | internal 1080p panel behind a GM8773C bridge | SDIO |
| HGLRC | **Draco VRX** (experimental) | Artosyn AR9311, 2× Cortex-A53 | 256 MiB (104 of them the codec's, lent to Linux while unused) | Linux 6.18.36 | Wave5, H.264/H.265 | not measured yet | HDMI (Lontium LT9611), up to 1080p60 | SDIO |
| Skyzone | **SteadyDigital** | Artosyn AR9311, 2× Cortex-A53 | 256 MiB (148 Linux, the rest media) | Linux 6.18.36 | Wave5, H.264/H.265, strips decoded in place | **~3.6 ms** a strip (P1 Air at 2 strips); two 1920×592 decoders at 147 pictures/s together | HDMI (LT9611): 720p60 (720p120 corrupts scaled pictures), 1080p60 at most | SDIO |

The Ascent air image keeps the stock kernel and its memory split: `mem=64m` for
Linux, and the media pool (MMZ) above it from `0x44000000`. The P1 Air runs
fpvOS's Linux 6.18. End to end, a P1 Air into a VRX Pro lights row 0 of the
picture **33.5 ms** after capture (encode 19, radio 5.1, decode 1.0, display
7.8 ms), and 32.0 ms when the VRX Pro decodes it in 4 strips.
