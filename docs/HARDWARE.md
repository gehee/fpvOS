# Hardware

What fpvOS does on each device it runs on, and each device's specs, as of
2026.12.beta2. How each device installs and goes back to stock is in the
[README](../README.md#install).

## Features

✅ works on that device · ❌ not yet · — not on that device

Everything on fpvOS links with everything else on fpvOS: any air unit below
flies with any receiver or goggles below. A stock air unit links too, but its
picture has too many artifacts to fly.

**Air units**

| Feature | Ascent Lite | Ascent Lite+ | P1 Air |
|---|---|---|---|
| Video to every fpvOS receiver and goggles | ✅ | ✅ | ✅ |
| Video modes | 720p50/60/100, 864p120, 1080p50/60/100 | 720p50/60/100, 864p120/144, 1080p50/60/100/120 | 720p50/60/90/100, 1080p50/60 |
| 4:3 picture | ✅ | ✅ | ✅ |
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
| Install and update from the Companion | ✅ | ✅ | ✅ (its desktop app on macOS and Windows from stock) |
| Back to stock | ✅ stock kept on its other bank; the original firmware from the Companion at any time | ✅ as the Lite | ✅ stock kept on its other bank |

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
| [USB Video](USB-VIDEO.md): the screen as a USB camera | not yet tried on a goggle | — | — | — | — | — |
| Settings and pairing kept across reboots and updates | ✅ on the card | ✅ internal flash | ✅ internal flash | ✅ internal flash | ✅ internal flash | ✅ internal flash |
| Time and time zone from the Companion | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Battery clock: the time kept through power-off | ✅ | ✅ | ✅ | ✅ | ✅ | — |
| Supply voltage on the HUD (RX SUPPLY) | — | ✅ | ✅ | ✅ | ✅ | — |
| Status LEDs | — | — | ✅ | ✅ | ✅ | — |
| Bridge mode: the radio over USB for another device | — | ✅ | ✅ | ✅ | ✅ | ✅ |
| USB network (CDC-NCM, `192.168.3.1`) and SSH | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Install and update | ✅ write a new card | ✅ Companion | ✅ Companion | ✅ Companion | ✅ Companion | ✅ Companion |
| Back to stock | ✅ take the card out | ✅ Caddx's own VRX update, from the Companion | ✅ stock kept on its other bank | ✅ stock kept on its other bank | ✅ stock kept on its other bank | ✅ stock kept on its other bank |

On macOS and Windows, the first install on a stock P1 HD VRX, VR04 HD, VR04 HD
Pro, SteadyDigital or Draco goes through the fpvOS Companion's desktop app, which
the page offers when it's needed.

**Experimental air units**

| Feature | Ascent GT Pro 4W | Ascent Nexus X5 / X5S | Draco A2 Pro Air |
|---|---|---|---|
| Firmware | 2026.12.beta2 | 2026.12.beta2 or newer | no released image yet: [build it](https://github.com/gehee/fpvOS/blob/next/br-external/board/draco-air/README.md) |
| Video modes | 720p50/60, 1080p50/60 | 720p60/100, 864p120/144, 1080p60/100 | 720p60 |
| Reactive HUD | flight controller gyro | flight controller gyro | flight controller gyro |
| Top TX power | 4 W; 25 mW until a receiver asks for more | 26 dBm | 28 dBm |
| Install and update from the Companion | ✅ | ✅ | ✅ with your own image |
| Back to stock | ✅ stock kept on its other bank | ✅ stock kept on its other bank | ✅ stock kept on its other bank |

- **Ascent GT Pro 4W:** its radio starts at every power-up with a battery, so fit
  the antennas first.
- **Ascent Nexus X5 / X5S:** a flight controller and an air unit on one board. The
  computer sees the air unit with the USB board's switch on VTX; replug it after
  switching.
- **Draco A2 Pro Air:** with the A2 camera. The camera of the Draco A1 Lite works on it too, tried by
  one tester. The Draco A1 Pro air unit itself is untested.

**BETAFPV P1 AIO:** the P1 Air's board on NOR flash, with the P1 Air's camera,
radio, video modes and features.

**HGLRC Draco VRX (experimental).** A contributed port, built as a variant of
the SteadyDigital's image: the same runtime, kernel, decoder, radio profile and
updater. It has eight front keys (the SteadyDigital's seven and a REC key) and
the supply voltage readout, and no bridge mode or beeper. The Companion installs it, with stock kept
on the other bank; its
[board notes](../br-external/board/draco/README.md#first-installation-from-b07)
describe the install by hand.

**Ascent Goggles CX10 (experimental, build only).** A contributed board target
that can't be installed yet: a build from this repository still shows wrong
colours, and the way back to stock is not proven. Its
[board notes](../br-external/board/ascent-f401/README.md) list what is known and
what is left.

## Specs

Every device uses an Artosyn AR8030 baseband for the radio. The decode times
below are what fpvOS measured on the bench, not the vendor's figures.

**Air units**

| Brand | Device | SoC, CPU | RAM | Sensor | Encoder | Video modes | IMU | Radio link |
|---|---|---|---|---|---|---|---|---|
| Caddx | **Ascent Lite** | HiSilicon Hi3516CV610, 2× Cortex-A7 | 128 MiB (64 Linux, 64 media) | CV2004 | H.265, sent slice by slice, intra refresh | 720p and 1080p up to 100 fps, 864p120 | camera IMU | SDIO |
| Caddx | **Ascent Lite+** | HiSilicon Hi3516CV610, 2× Cortex-A7 | 128 MiB (64 Linux, 64 media) | OS02K10 | H.265, sent slice by slice, intra refresh | 720p and 1080p up to 100 fps, 864p120, 864p144, 1080p120 (1856x1044, 97% of the width) | — | SDIO |
| Caddx | **Ascent GT Pro 4W** (experimental) | HiSilicon Hi3516CV610 family (3516C616), 2× Cortex-A7 | — | PS5280 | H.265, sent slice by slice, intra refresh | 1080p50/60, 720p50/60 | — | SDIO |
| Caddx | **Ascent Nexus X5 / X5S** (experimental) | HiSilicon Hi3516CV610, 2× Cortex-A7 | — | OS02K10 | H.265, sent slice by slice, intra refresh | 720p60/100, 864p120/144, 1080p60/100 | — | SDIO |
| BETAFPV | **P1 Air** | Artosyn AR9311, 2× Cortex-A53 | 256 MiB | SC231AI | Wave5 HEVC, 4 slices a picture, intra refresh | 1080p50/60, 720p50/60/90/100 | — | SDIO |
| HGLRC | **Draco A2 Pro Air** (experimental) | Artosyn AR9311, 2× Cortex-A53 | 256 MiB (128 Linux, 128 media) | OS04J10 or NT99235 | Wave5 HEVC, intra refresh | 720p60, scaled from 1080p | — | SDIO |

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
