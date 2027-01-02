# DVR > USB Video

The VRX Pro's screen, video and HUD, as a USB camera on the computer, beside
the goggle's own HDMI picture. OBS, QuickTime, the Camera app and anything else
that takes a webcam can show or record it, with no driver.

> **Tested on a VRX Pro** with an Ascent Lite+ and a Samsung Galaxy Tab S7+
> (Android): the camera and live video together. The rest was tested in a virtual
> machine (see [What was tested](#what-was-tested)). The delay to the computer's
> screen, and what the camera does to the HDMI picture's, are
> [not measured yet](#measuring-the-delay).

## Using it

1. **GOGGLE › DVR › USB Video: ON.** USB drops for a moment, the network and the
   updater's port included, and comes back with a camera beside them.
2. Connect the goggle to the computer and pick the camera, **fpvOS goggle** or
   **Ascent VRX Pro - fpvOS**.
3. In the app, choose **MJPEG**, the size it offers and 60 or 30 fps.

It stays on across restarts until it is turned off. Fly on the HDMI picture; the
USB one always comes later.

For the least delay in the computer's app:

- **OBS:** in the source's properties, *Use Buffering*: **Disable**.
- **ffplay (Linux):** `ffplay -f v4l2 -input_format mjpeg -video_size 1920x1080
  -framerate 60 -fflags nobuffer -flags low_delay /dev/video0`

## Delay

**The HDMI picture waits for nothing here.** The picture for USB is put together
after the refresh that showed it, from the same buffers, as a screen recording's
is. What is left is sharing: memory, and the RGA that composites. A screen
recording at 100 fps, which does more, was measured to cost the live picture
about half a millisecond. While no program has the camera open, nothing is
composited or encoded.

**The USB picture**, measured on a VRX Pro at 1080p with 60 asked for: **30
pictures a second**, 255 KB each, **48 ms** (median; 62 at most) from the
refresh that showed a picture to the end of its USB transfer. The computer's
app comes on top. About where it goes, as estimated:

| Step | Estimate |
|---|---|
| Video and HUD put together (RGA) | ~5 ms |
| JPEG (the RK3568's encoder), 1080p | ~25-30 ms |
| USB 2, 255 KB a picture, with what the kernel queues ahead | ~10-14 ms |

The JPEG encoder most likely sets the rate: Rockchip's datasheet gives it 90 million pixels
a second, 43 pictures of 1080p at most, and with USB after it every second
refresh of a 60 Hz screen is what fits. The camera has the one size the
goggle's screen has. At 720p, with under half the pixels, 60 should fit; that
is not measured.

What keeps it there:

- **Every picture is a JPEG of its own.** No picture waits for another one, and
  one damaged on USB costs only itself. Computers do not take H.265 from a USB
  camera, so the air unit's stream cannot be passed on as it is, and 1080p60
  uncompressed is seven times what USB 2 carries.
- **Nothing queues.** `fpvos-uvc` asks kestrel-gnd for a picture only when USB
  will have room for it, and gets the newest one then. A slow computer gets
  fewer pictures, not older ones.
- **The kernel's queue is halved**, from 64 to 32 USB microframes (up to 4 ms).

`/etc/default/fpvos-usb-video` has the USB knobs. `usb_video_kbps` in kestrel's
settings is the most the JPEGs may take (120000 by default); lower makes each
picture smaller and sooner across.

## Measuring the delay

**Does the HDMI picture get slower?** Measure it as [LATENCY.md](LATENCY.md)
does, three times on the same settings: USB Video off, on with no program using
the camera, and on with one showing it.

**How late is the USB picture leaving the goggle?** While a program shows the
camera, over SSH (`root@192.168.3.1`):

```sh
tail -f /var/log/fpvos-uvc.log
```

Every 10 s it gives the pictures a second, their size, and the time from the
refresh that showed a picture to the end of its USB transfer, median and most.

**How late is it on the computer's screen?** Put the HDMI screen and the
computer's window side by side, film both with a phone at 240 fps, move the
camera quickly or switch a light on in front of it, and count the frames between
the two. Each is 4.2 ms.

## How it works

| Part | Where | Does |
|---|---|---|
| `fpvos-usb-video` | the same package, `/usr/sbin/` | adds the UVC function to the USB gadget, runs `fpvos-uvc`, takes both out again |
| `fpvos-uvc` | `br-external/package/fpvos-uvc` | answers the computer for the camera, passes on the pictures |
| `dvr/usb_video.*`, `hal/rockchip/mpp_jpeg.*` | kestrel-gnd (`package/kestrel/0010-dvr-usb-video.patch`) | the screen's composites, as JPEGs, to `/run/kestrel-usb-video.sock` |

- **Off, USB is what it was.** `S30usbgadget` is unchanged; the camera is added
  after the network and the serial port, so their interfaces keep their numbers.
- **The kernel keeps the whole gadget off USB until `fpvos-uvc` runs,** the
  updater's port too. So it is started first, started again if it ends, and
  after three quick ends the camera is taken out and the menu says why.
- **USB Storage** can be on at the same time, if the controller has endpoints
  for both. The camera is not added or removed while USB Storage or the radio's
  bridge mode is on; the row says what it waits for.
- **A screen recording** and the camera share one compositor: a recording's
  pictures go to both. A recording comes first.

The one status line is in `/run/fpvos-usb-video.status`, `fpvos-uvc`'s log in
`/var/log/fpvos-uvc.log`.

## What was tested

In a virtual machine running the goggle's kernel source (Rockchip 6.12, built
for x86) with a virtual USB controller. `S30usbgadget`, `fpvos-usb-video`,
`fpvos-uvc` and kestrel-gnd's socket code were the real ones; the pictures came
from a stand-in for the JPEG encoder. Linux's own webcam driver was the computer:

- 1080p at 60 and 30 a second, at USB 2 and USB 3 speeds, every byte checked;
- opened and closed repeatedly; kestrel-gnd restarted and `fpvos-uvc` killed
  with the camera on; the gadget bound again by another program;
- off again: the gadget as before, the network's address kept.

On a VRX Pro, with an Ascent Lite+ and a Samsung Galaxy Tab S7+ (Android): the
camera works, and live video with it on.

**Not checked yet:** 720p, the camera together with USB Storage, Windows, macOS,
the updater with the camera on, and the HDMI picture's delay with the camera open.
