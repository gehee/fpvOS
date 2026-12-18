# DVR > USB Storage

The receiver's recordings card as a USB drive on the computer, so recordings
copy at the card's own speed with the computer's file tools, not through the
Companion's gallery over the USB network.

- kestrel-gnd: the row DVR > USB Storage, its panel, and the refusals
  (`ui/usb_storage_flow.hpp`, `dvr/usb_storage.hpp`).
- fpvOS: `/usr/sbin/fpvos-usb-storage` does the work
  (`br-external/board/common/ar9311/rootfs-overlay/usr/sbin/`, also installed
  on the VRX Pro), and the receivers' kernels gain the configfs mass-storage
  function (`CONFIG_USB_CONFIGFS_MASS_STORAGE=y`).

## Choices

**Added beside the network and the serial port, only while it is on.** The
gadget stays CDC-NCM (192.168.3.1) + CDC-ACM (the updater, ttyGS0). Turning
the mode on adds a `mass_storage.dvr` function to the same configuration, after
the other two (their interface numbers do not move), by unbinding and binding
the gadget once; turning it off takes it away the same way. So:

- the updater and the Companion keep finding and reaching the unit while the
  card is shared (the USB network blips for about a second each way; usb0's
  address is put back);
- with the mode off the USB descriptors are exactly what they were, so nothing
  changes for Windows, the updater or recovery when it is not used;
- no empty "card reader" drive on Windows the rest of the time, as an
  always-present LUN with no medium would give.

**Read-write, with a check on the way back.** Read-write lets the user delete
recordings on the computer, which is half the point. The host and the receiver
never both have the filesystem: kestrel-gnd closes its files on the card (the
SD log), the helper unmounts the card (retrying a busy unmount for 3 s, then
refusing - never a lazy unmount), and only then gives the block device to the
LUN. On the way back it flushes the caches, re-reads the partition table (the
computer may have changed it), runs `fsck.exfat -p` (or `fsck.fat -a`) on the
card's partitions - a card pulled without ejecting mounts clean again - and
mounts it with the board's own script.

**What is shared.** AR9311 receivers (P1 goggles and VRX/Nano VRX, Ascent VRX,
SteadyDigital): the whole removable card (`/dev/mmcblkN`), which is never the
system's there; the host sees its real partition table. VRX Pro: only the
recordings partition (`/dev/mmcblk1p4`): the card is its system disk, so the
host gets an unpartitioned exFAT volume (macOS and Windows both mount these
on removable media). The LUN is `removable=1`, so the computer's eject closes
it.

**How it ends.** The menu turning it off (or ENTER on its panel); the computer
ejecting the drive (the LUN's file goes empty); USB unplugged (the controller's
state "not attached" for 3 s, where it can tell); the gadget stopped under it.
Every way gives the card back and mounts it. A reboot ends it too: nothing is
saved, so the receiver always starts recording. A kestrel-gnd started while
the card was away (no card folder to record to) is restarted once the card is
back.

**Recording while it is on.** Refused, not deferred: REC, Record on Arm,
playback, deleting and Format all say "USB Storage is on". Record on Arm gives
the failure tone as for any refused start. The recorders also refuse on their
own (the VRX Pro's DVR checks the flag; the AR9311s find no storage).

**On screen.** A panel in the middle of the screen (the shared prompt, drawn
the same by both engines) for as long as the card is away: USB STORAGE, what is
shared, ENTER to give it back. It takes every key, so the menu is out of reach
until the card is back - nothing in it may touch the card meanwhile. A failure
to share (the card busy) is said on the same panel until a key.

**Refused when** there is no card (no recordings partition on a VRX Pro), the
card is mounted anywhere else, a format is running, the gadget is not bound,
or the kernel has no mass-storage function ("Needs updated fpvOS firmware");
in kestrel-gnd, while recording or playing, armed, or a screen mode is on
trial.

## On the P1 Nano VRX (2026-12-18)

Kernel module built out of tree for the running alpha6 kernel, helper copied
in, kestrel-gnd from this branch's runtime; all reverted afterwards.

- macOS mounts it as `DVR` (exFAT, 32 GB) with 192.168.3.1 still answering.
- Copies: 440 MB recording to the Mac 12.8-14.3 MB/s; 315 MB to the card
  13.6 MB/s; read back uncached 14.1 MB/s. The card alone reads 22 MB/s on
  the Nano; read-ahead makes no difference, so the cap is the gadget's
  2 x 16 KB buffers, not the card. More buffers (16, an experimental module)
  ended in a reboot under a read: kept at the kernel's default.
- Eject on the Mac: card mounted again, recording works (a clip written).
- ENTER on the panel with the drive still mounted: back in 1.5 s, fsck
  included; macOS drops the drive.
- Unplug (controller soft-disconnect): back within 8 s, "off USB unplugged".
- The panel on the screen matches ui-sim's.
- CPU during a copy, with the link up: the whole Nano 21-24 % idle, 31 %
  copying; the copy adds about 8 points (kernel reads, no TCP: unlike a copy
  over the USB network, 30-38 %). Live video stays on: holding it back was
  tried and cost more, the HUD's full-width no-video warning redrawn every
  frame (kestrel-gnd 28 % against 15 %).


- Windows: not tried. The composite is NCM (with its Microsoft OS descriptor)
  + ACM + MSC under an interface-association device class; Windows binds MSC
  by class with no descriptor, but this is unverified.
- A real cable pull (simulated with soft-disconnect) and REC/arm refusal on
  hardware (unit tests only).
- Only the P1 Nano VRX has run it. The SteadyDigital, Ascent VRX, P1 goggles
  and VRX Pro have not (the VRX Pro's gadget script is its own, and its
  partition is the only unpartitioned case).
- The Companion's gallery could see the mode (the status line, below) and
  point the user at the drive.

## Status line

`/run/fpvos-usb-storage.status` holds one line, which kestrel-gnd follows and
anything else (the Companion over SSH, say) can read:

    starting | on <what> | stopping | off <why> | failed <why>
