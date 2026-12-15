# P1: the root mounted from flash

The P1 Air, the P1 ground units (goggles, goggles Pro, VRX / Nano VRX, one
`p1-gnd` image) and the `p1-goggle` bring-up profile now start their system
the way the SteadyDigital does: the root is a squashfs inside the bundle in the
fpvOS bank's `userapp` volume, mounted where it lies (UBI's block device, a
loop device at the root's offset) with a RAM overlay on top. Before, the
recovery read the whole bundle, hashed it and unpacked a gzip cpio into RAM on
every boot.

What stays the same: anything written to the system (`/etc`, `/usr`...) is
lost at reboot, as before; settings and pairing live where they did. The bank
choice, the GPT selection, the boot guard and the stock bank are unchanged.

## What a boot checks now

The whole bundle is hashed and read back from flash once, at install. The
install then records, in the settings volume, the bundle's SHA-256 and its
header CRC for that bank (`fpvos-installed-<bank>`), after the readback. A
boot reads only:

- the record for the bank SPL booted (none: stay in the update service);
- the bundle header, whose CRC must be the recorded one;
- the DTB (its hash, and the same bytes as the bank's `dtb`);
- the kernel's first 4 KiB (the same as the bank's `kernel`);
- the root's squashfs superblock.

Anything else leaves the recovery running, with nothing held: a boot that
attached the root and then failed releases it (`ar9311-nandctl release`), so
an install to that bank still works. An install drops the bank's record before
it writes anything, so a half-written bank never passes the check.

The slim upload recovery (`kernel-recovery.img`, the HID loader's) has no
squashfs, overlay or ubiblock: on a unit that already runs fpvOS it stays in
the update service instead of starting the system without its screen.

## Images

`./build.sh p1-gnd` (and `recovery`), `./build.sh p1-air-source` (and
`recovery`) make, next to the usual files:

| File | What |
| --- | --- |
| `fpvos-<unit>.fwu` (vr04-hd, p1-hd-vrx, vr04-hd-pro), `fpvos-p1-air.fwu` | the new bundle: kernel, DTB, `rootfs.squashfs` |

A unit installed before this change has a recovery that takes only the cpio
format, and refuses the new bundle before writing anything. In the field such
a unit goes back to stock and is prepared again: the RAM recovery the flasher
loads installs the new bundle. The builds make no bridge bundle. On a bench a
bridge can still be made by hand (step 2): the same kernel and DTB with the
root as `rootfs.cpio.gz`, which the old recovery installs (its own, proven,
install path); the new kernel starts, its recovery finds no install record and
stays in the update service, and that recovery installs the new bundle.
Downgrading works as before, through an older release's RAM recovery.

## Testing it on a bench unit, safely

Each step writes no more than the one before, and each has its way back.
Nothing here writes SPL, U-Boot, the environment, factory calibration or the
bank stock is on; the GPT is written exactly as every install writes it today.
Use a unit already on fpvOS (any earlier P1 release), on its native USB port.
Below, the P1 ground unit: `--board p1-gnd`, `192.168.3.1`; for the P1 Air,
`--board p1-air` and `192.168.2.1`.

```sh
PORT=/dev/serial/by-id/usb-...fpvos-p1-gnd...   # the updater's ACM port
C="python3 tools/fpvos-update/client.py --board p1-gnd --port $PORT"
IMG=output/p1-gnd/images
```

### 0. Off the unit

- `python3 -m unittest discover -s tools/fpvos-update/tests` (the P1 boot,
  the record, the release, the bridge; the same tests run for each backend).
- Audit the build, not just its success: the kernel `.config` has
  `MTD_UBI_BLOCK`, `OVERLAY_FS`, `TMPFS_XATTR`, `TMPFS_POSIX_ACL`, `SQUASHFS`
  with zlib, the recovery kernel's has none of the first two; the squashfs and
  the cpio hold the same files, modes and owners; the kernel's embedded
  recovery is the one just built (`boot/recovery-current.sh`).

### 1. A record of the flash as it is (reads only)

```sh
ssh root@192.168.3.1 fpvos-diag > before-diag.txt
ssh root@192.168.3.1 'for n in $(sed -n "s/^mtd\([0-9]*\):.*/\1/p" /proc/mtd); do
  echo "$(cat /sys/class/mtd/mtd$n/name) $(md5sum < /dev/mtd$n | cut -c1-32)"; done' > before-mtd.txt
```

Note which bank holds stock (`fpvos-diag`, section GPT). Keep both files.

### 2. The bridge (writes the fpvOS bank, with today's installer)

The build makes none; package the unit's own files with the root as the cpio:

```sh
python3 tools/fpvos-update/package.py --board p1-gnd --release "$(cat output/p1-gnd/target/etc/fpvos-version)" \
    --root-name rootfs.cpio.gz $IMG/p1-gnd-vr04-hd $IMG/fpvos-vr04-hd-bridge.fwu --replace
$C install --no-reboot $IMG/fpvos-vr04-hd-bridge.fwu
$C reboot
$C info
```

Expected: the new kernel starts and its recovery stays in the update service
(`info` answers; the unit shows no video). Over SSH, `fpvos-diag` shows
`/etc/fpvos-version` as the new build and the clean boot marker present; the
UART console says "no install record for bank N".

Way back: `$C stock` selects the stock bank. If the new kernel itself does not
start, the boot guard ends in U-Boot's USB downloader after three tries (leave
the unit powered); from there the previous release's RAM recovery reinstalls
the previous bundle.

### 3. The new bundle (writes the same bank again, with the new installer)

```sh
$C install $IMG/fpvos-vr04-hd.fwu
```

Expected: the install reboots into fpvOS and reports the bundle's hash. Then:

```sh
ssh root@192.168.3.1 'mount | grep -E "loop|overlay"; fpvos-diag | sed -n "/root from flash/,/mounts/p"; grep MemAvailable /proc/meminfo'
```

shows a `squashfs` on `/rom` from `/dev/loopN`, `overlay` on `/`, a loop over
`/dev/ubiblockM_0`, and more free memory than on the old image. Video,
the menus and settings as before; a reboot keeps settings and pairing; a file
written to `/etc` is gone after a reboot.

### 4. Nothing else moved (reads only)

Repeat step 1 into `after-*.txt` and compare: every partition is unchanged
except `boot-state` (the GPT selection), the fpvOS bank's `kernel`, `dtb` and
`userapp`, and `usr_data`. The stock bank's three, `factory`, `stock-spl`,
`stock-vendor` and `stock-bootloaders` must be identical.

### 5. The ways out, from the new system

- An update in place: `$C install $IMG/fpvos-vr04-hd.fwu` again. The
  clean request reboots into the recovery, which must not attach the root, and
  the install must succeed.
- Attach and release by hand, in that recovery (after `$C clean`), over SSH:
  `ar9311-nandctl boot` (attaches: `fpvos-diag` lists the ubiblock and loop),
  then `ar9311-nandctl release` (both gone), then an install, which must work.
- Back to stock: `$C stock`. The stock bank is chosen even though the running
  root holds the fpvOS bank's volume. Stock must boot as before; returning to
  fpvOS from stock is the usual first-install path.

Report anything unexpected with `fpvos-diag` from the recovery.
