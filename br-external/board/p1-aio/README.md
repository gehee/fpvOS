# BETAFPV P1 AIO

The P1 AIO (stock `P1_SKY_AIO`, hardware `V1.3`) is the P1 Air's board on
SPI NOR flash. Its stock 2.1.2 device tree is the Air's, line for line, except
for the flash node: same SC231AI camera, AR8030 radio on SDIO, GPIOs, LEDs,
bind button and memory map. Stock 2.1.2 is built from the same tree as the
Air's 2.1.2 (`1c34cf1`).

`./build.sh p1-aio` runs the P1 Air's source kernel, camera pipeline, Open8030
radio and Kestrel Air on the AIO. It builds an install bundle,
`fpvos-p1-aio-install.tar`, that is run on stock over SSH. The bundle writes
fpvOS to the NOR's bank 1 and selects it, leaving stock in bank 0. The build
refuses any image that doesn't fit its partition. **Nothing has booted on an
AIO yet.** Once installed, the fpvOS web flasher updates it and returns it to
stock (`fpvos-p1-aio.fwu`, below). There is no recovery for this board yet.

## How it differs from the P1 Air

| | P1 Air | P1 AIO |
|---|---|---|
| Flash | 128 MiB SPI NAND, chip select 1 | 32 MiB SPI NOR (Puya `py25q256lc`), chip select 0, 4 KiB erase sectors |
| Root, data | UBI / UBIFS | squashfs root in `userapp`, jffs2 `factory` and `usr_data` |
| Banks | `kernel` 6 MiB, `userapp` 45 MiB each | `kernel` 3.6 MiB, `userapp` 8.2 MiB each |
| `factory`, `usr_data` | 6 MiB each | 512 KiB each |
| U-Boot | 0x8e320 bytes, NAND | 0x7b480 bytes, NOR, a different build |
| Bootloader entry from stock | `ota_upgrade` takes the 9-byte packet on `ttyGS0` | no `ota_upgrade`: only `/etc/fb_reboot 9311`, over SSH |

## NOR map

Read from a stock 2.1.2 unit's `/proc/mtd` and GPT (2026-11-29; the report is
`aio-report-stock-2.1.2.txt` in the AIO reference files). The SPL's own four
partitions come first, then the GPT's entries in order, at GPT LBA × 512 +
0x90000. Stock numbers them mtd1–mtd17 under the whole flash (mtd0,
`artosyn_qspi`), and the device tree lists them in that order.

| Partition | Offset | Size |
|---|---|---|
| romcode, spl0, spl1, gpt | 0x000000 | 0x0a0000 |
| vendor | 0x0a0000 | 0x060000 |
| factory | 0x100000 | 0x080000 |
| usr_data | 0x180000 | 0x080000 |
| env0 / env1 | 0x200000 / 0x240000 | 0x040000 |
| uboot0 / uboot1 | 0x280000 / 0x320000 | 0x0a0000 |
| kernel0 / kernel1 | 0x3c0000 / 0x760000 | 0x3a0000 |
| dtb0 / dtb1 | 0xb00000 / 0xb40000 | 0x040000 |
| userapp0 / userapp1 | 0xb80000 / 0x13b0000 | 0x830000 |
| (not partitioned) | 0x1be0000 | 0x41be00 |
| backup GPT record | 0x1ffbe00 | 0x4200 |

The device tree lists them all read-only, as `mtd1`–`mtd17`. `S43factory` checks that `factory`
is the expected read-only NOR partition and mounts it as jffs2, read-only, for
the radio's per-unit power calibration (`/factory/ar8030_pwr.json`). Without
it, the radio starts on the board defaults at up to 14 dBm. The kernel keeps
the chip's write-protect bits as they are (`MTD_SPI_NOR_SWP_KEEP`). NOR reads
run on one line at 25 MHz: 4-line reads are not proven on this board.

## How the AIO boots from the NOR

Read from the stock 2.1.2 SPL: the 256 KiB `spl0` image, the OTRA package's
`ddr` blob, code at +0x200, linked at 0x20001000. A unit's report confirms the
result: rebuilding `part_info` from its GPT record 0 by these rules gives
exactly the 2735 its kernel booted with.

**The SPL boots Linux itself** (U-Boot's Falcon mode, `spi_load_image_os`).
U-Boot only runs when the boot-request word at 0x0a106138 asks for it, which is
what `/etc/fb_reboot 9311` sets for the USB loader. On a normal boot the SPL:

1. Reads the two GPT records and picks one (below).
2. Loads the active `kernel` partition: an OTRA header, then a uImage at +0x40
   (magic 0x27051956), unpacked if compressed. Stock's is LZ4 (type 5), like the
   fpvOS kernel, so LZ4 is proven here; gzip and lzo are not. The header is
   `mkar9311img.py`'s, unsigned, with a byte-sum checksum, and stock's kernel0
   is exactly that format.
3. Loads the active `dtb` to 0x22080000.
4. Requires an active `userapp`, then edits the DTB's `/chosen/bootargs`:
   - the number after `mtdblock` becomes that userapp's GPT entry number + 4;
   - everything from `mtdparts=` on is replaced with
     `mtdparts=artosyn_qspi:64k@0(romcode),256k(spl0),256k(spl1),64k(gpt)`, a
     `,<size>K(<name>)` for every GPT entry in order, and ` part_info=<mask>`.
     The mask has bit i−1 set for each entry i that is active.
5. Jumps to the kernel.

The `part_info=5463` in stock's DTB file is a leftover that the SPL replaces
on every boot. A unit on bank 0 boots with `part_info=2735` (0xaaf).

**The GPT** is a standard EFI GPT on a "disk" that starts at 0x90000, in
512-byte sectors:

| Record | Where | Size |
|---|---|---|
| 0 (primary) | 0x90000: protective MBR, header, 16 KiB of entries | 0x4400 |
| 1 (backup) | the end of the flash: entries at size − 0x4200, header in the last 512 bytes | 0x4200 |

**On a stock unit, record 1 is blank** (all 0xff): stock 2.1.2 writes record 0
only (generation 1, bank 0). So the SPL uses record 0.

The two records never share an erase sector. The SPL validates each as a GPT
header (record 1 as the backup: `my_lba` = `last_usable_lba` + 0x21). When both
are valid it takes the one with the higher u32 generation at record byte 532,
the header's reserved field. A tie goes to record 0. That is exactly the P1
Air's rule, which `fpvos-update`'s `ar9311-gpt.h` / `p1-air/layout.h` already
implement. The difference is where the records live: on the Air they are two
NAND partitions, `gpt0` and `gpt1`.

**Banks:** a lookup for `kernel`, `dtb`, `userapp` or `uboot` takes the entry
named `<name>0` or `<name>1` that has GPT attribute bit 47 set, as on the Air.
Switching banks means moving bit 47 to the other bank's entries in a new
record with a higher generation. Stock's own Linux upgrade script
(`/etc/artosyn-upgrade.sh`) never writes the GPT: it only rewrites a named
partition in place.

### How fpvOS boots from it

fpvOS goes into bank 1 as stock's own images do: the OTRA-wrapped LZ4 kernel in
`kernel1`, the device tree in `dtb1`, and an XZ squashfs root in `userapp1`.
The kernel mounts the root read-only from the NOR, then `/sbin/init` copies it
into RAM and runs from the copy (see "Updates from the web flasher"). There is
no UBI.

- **The command line comes from the DTB** (`CMDLINE_FORCE` off). Its bootargs
  have `root=/dev/mtdblock17 rootfstype=squashfs rootwait ro`, then stock's
  `mtdparts=` last, for the SPL to rewrite. The SPL sets `mtdblock17` for bank
  1, which is `userapp1`.
- **Partitions come from the device tree, not from `mtdparts`.** With
  `MTD_PARTITIONED_MASTER`, the whole flash is mtd0, and the tree's 17
  partitions, in the SPL's order, are mtd1–mtd17. That is the numbering the
  SPL's `root=` assumes, without `MTD_CMDLINE_PARTS`. It also keeps every
  partition read-only, which `S43factory` checks. (`cmdlinepart` would also
  need the flash named `artosyn_qspi`, a `get_name` in `spi-ar9301`.)
- **The root is read-only**: `/etc/dropbear` points to `/run`, Kestrel's state
  is in `/run`, and `/factory` is in the image as a mount point
  (`post-build.sh`). `DEVTMPFS_MOUNT` gives `/dev` without an initramfs.
- **The radio needs factory calibration.** It starts only when `/factory`
  is mounted, never on the board's fallback power.
- **A failed boot reaches the USB loader.** The kernel's boot guard counts
  boots that end in a panic or a watchdog reset. On the third in a row it sets
  the boot-request word to 3, the value stock's `fb_reboot 9311` writes, and
  the SPL starts U-Boot's USB loader instead (`uboot0` stays active).

## Installing

`output/p1-aio/images/fpvos-p1-aio-install.tar` holds the padded images, the
GPT tail, `install.sh`, stock's `/proc/mtd` and `SHA256SUMS`, plus a
`README.txt` with the commands. It is streamed over stock's SSH and unpacked in
`/tmp`:

```
ssh -o HostKeyAlgorithms=+ssh-rsa root@192.168.3.99 "cd /tmp && rm -rf fpvos-p1-aio-install && tar -xf - && sh fpvos-p1-aio-install/install.sh check" < fpvos-p1-aio-install.tar
```

`check` writes nothing. It refuses unless the unit is stock 2.1.2 running from
bank 0, with stock's exact `/proc/mtd`, the GPT record 0 the bundle was made
for (`gpt0.sha256`) and an erased backup area. Every unit's record 0 is
stock's but for its GUIDs, random per unit, and the CRCs over them, so the
backup record is made from the unit's own: the Flasher Companion reads record
0 off the unit, checks it is stock's layout (`mkgptbank.py`'s masked check)
and makes the bundle's `gpt-tail.bin` and `gpt0.sha256` from it. The build's
bundle is for the reference unit (`stock-2.1.2-gpt-primary.bin`) only. Then, in two runs:

1. `bank1` erases, writes and reads back `kernel1`, `dtb1` and `userapp1` with
   stock's own `/etc/flash_erase` and `dd`. The unit still boots stock, and
   fpvOS can be RAM-booted with its root on `userapp1` to test what was
   written;
2. `select` checks that bank 1 holds the bundle, then writes the flash's last 20 KiB (0x1ffb000): 0xe00 bytes of 0xff,
   then GPT record 1 from `mkgptbank.py`. That record is the unit's record 0 with
   bit 47 moved from `kernel0`/`dtb0`/`userapp0` to the bank-1 entries, and
   generation 2.

Until step 2, stock boots as before. A half-written record
fails its CRC, so stock boots then too.

**Back to stock**, which stays intact in bank 0: erase the backup record.

- From the USB loader (after three failed boots, or `fpvos-p1-aio-loader yes`
  on fpvOS): `sf probe`, then `sf erase 1ff0000 10000`, the flash's last 64
  KiB, which hold nothing else. This is stock's own U-Boot driver. (On a unit
  whose stock runs from bank 1: `sf erase 90000 10000` instead; see above.)
  `fpvos-p1-aio-loader` and the updater's `loader` request restart through
  the kernel's "bootloader" reboot mode (the device tree's
  syscon-reboot-mode, value 3), which writes nothing: fpvOS has no /dev/mem,
  so `devmem` cannot. Images before 2026-12-04 have neither; three crashes
  in a row (`echo c > /proc/sysrq-trigger`) reach the loader there.
- On fpvOS: **Back to stock** in the web flasher, or `fpvos-p1-aio-stock yes`
  from a shell. Both erase the backup record through `fpvos-update nand stock`,
  which first checks bank 0 still holds stock's kernel, tree and root. Its
  write path (our kernel's SPI-NOR erase and program above 16 MiB) has not run
  on an AIO yet.

### A unit whose stock runs from bank 1

A tester's unit (2026-12-04, hardware V1.3, stock 2.1.2.rel) is the other way
round: stock runs from bank 1 (`root=/dev/mtdblock17`, `part_info=5463`),
selected by record 1 at the end of the flash (generation 1), and record 0 is
erased. An older stock is on bank 0. Its record 1 is
`stock-2.1.2-gpt-backup-bank1.bin` (the flash's last 0x5000 bytes). It differs
from a bank-0 unit's entries in three ways: `env1`, `uboot1`, `kernel1`,
`dtb1` and `userapp1` are the active ones; its header counts LBAs from the
start of the flash (`my_lba` 0xffff); and each entry's last 8 name bytes hold
two 16-bit flags and 4 bytes left over from whatever made it, where a bank-0
unit's are zero.

fpvOS takes the bank stock is not on, everywhere:

| | Stock on bank 0 | Stock on bank 1 |
|---|---|---|
| Stock's record | record 0 (gpt partition) | record 1 (end of the flash) |
| fpvOS's bank | `kernel1`, `dtb1`, `userapp1` | `kernel0`, `dtb0`, `userapp0` |
| fpvOS's record | record 1: the flash's last 0x5000 bytes (`gpt-tail.bin`) | record 0: the gpt partition's first 0x5000 bytes (`gpt-head.bin`) |
| Made by | `mkgptbank.py` from record 0 | `mkgptbank.py --from-backup` from record 1 |
| Back to stock | erase the flash's last 64 KiB | erase the gpt partition |
| Never written | bank 0, record 0 | bank 1, record 1 |

The SPL does the rest: read from stock 2.1.2's, it takes a record whose
signature, header CRC, own LBA (1 for record 0; the last usable LBA + 0x21 for
record 1) and entries CRC hold, and of two the one with the higher generation
(record 0 on a tie). So record 0 with generation 2 wins over stock's record 1,
`kernel0` is loaded, and the root becomes `mtdblock16`. The image itself has
nothing bank-specific in it.

- `install.sh` reads the bank from the kernel's command line and needs the
  bundle made for that kind of unit. It writes record 0's entries first and
  its first 1024 bytes (the protective MBR and the header) last.
- `nor.c`'s `unit()` tells the two apart from the records. On a bank-1 unit
  it writes nothing at or above 16 MiB (`userapp0` crosses it: a root that
  would reach it is refused before anything is erased), so nothing depends on
  this kernel's erases up there, and the stamp goes after record 0.
- The Flasher Companion reads the command line and both records, makes the
  bundle for the unit, and its loader "Back to stock" erases only the record
  that is fpvOS's, made from a stock record that is whole.
- `tests/install-sim-bank1.sh` and `test_p1_aio.py`'s `NorBank1` run all of it
  on a simulated unit. A tester's bank-1 unit has started fpvOS from bank 0
  (2026-12-04). Its active U-Boot is `uboot1`, which the Companion's loader
  check had not seen before.

### Stock on bank 1 by a record 1 in the factory's form

Another tester's unit (2026-12-22, hardware V1.3, stock 2.1.2.rel) runs stock
from bank 1 with record 0 erased too, but its record 1
(`stock-2.1.2-gpt-backup-bank1-factory.bin`) is not the one above: it is the
factory's record 0 with every active bit moved to bank 1, in a backup record's
place (generation 1, `my_lba` 0xfb7f, entries at 0xfb5f), with no flags or
leftover bytes in the entries and zeros after the header. What wrote it is not
known.

fpvOS takes bank 0 there as in the table, by a record 0 in the factory's form
(`tests/gpt-head-bank1-factory.bin`): the factory's own record 0 but for the
generation (2) and `env1` and `uboot1` left active. `install.sh`, `nor.c`, the
Companion and `mkgptbank.py --from-backup` take either form of record 1.
fpvOS 2026.12.alpha11 and older do not know this one: their updater would
refuse updates and the return to stock, so the Companion does not install them
on such a unit. Simulated only (`tests/install-sim-bank1.sh ... factory`,
`test_p1_aio.py`'s `NorBank1Factory` and `FlasherExchangeBank1Factory`).

### A record 0 written by stock's updater

That bank-1 record is what stock's own updater writes when it moves stock to
the other bank; it erases the record it leaves. Updated again, a unit runs
stock from bank 0 once more, by a record 0 in the same form (a tester's,
2026-12-05, `stock-2.1.2-gpt-primary-updater.bin`): bank 0 active, the
entries' flags and leftover bytes, `my_lba` 1 with the alternate LBA 0xffff,
0xff after the header, and a protective MBR that size. The P1 maintenance
tool writes the factory's record 0 back.

Such a unit is a bank-0 unit like the others: fpvOS takes bank 1, and its
record 1 is the record 0 with the active bit moved, generation 2, in the
updater's form (LBA 0xffff, entries at 0xffdf, 0xff after the header), with
the unit's GUIDs and leftover bytes (`tests/gpt-tail-updater.bin`, from
`mkgptbank.py`). It differs from stock's own bank-1 record exactly as fpvOS's
bank-0 record differs from that unit's record 1: `env` and `uboot` stay on
the bank stock was on, and so do the entries' flags. `install.sh`, `nor.c`
and the Companion take either form of record 0; back to stock erases the
flash's last 64 KiB. Simulated only (`tests/install-sim.sh`, `test_p1_aio.py`).

## Updates from the web flasher

The build also makes `fpvos-p1-aio-<version>.fwu` (board `P1AI`, 0x50314149:
kernel, tree, squashfs), and the image runs the fpvOS updater on its USB serial
port (`1d6b:0104`, hardware `P1_AIO`, serial `fpvos-p1-aio`). The flasher's
`fpvos-p1-aio` profile sends it; `fpvos-update`'s `backends/p1-aio` installs it.

- **fpvOS runs from RAM.** `/sbin/init` copies the squashfs root into a 64 MiB
  tmpfs and pivots into it before BusyBox init, so nothing is mounted from the
  NOR and bank 1 can be rewritten in place. If that fails the unit runs from the
  NOR as before, and the updater refuses (flash in use).
- **Clean:** stops Kestrel and the settings and factory services, checks only
  virtual filesystems are mounted and the NOR layout is the one expected
  (`nand preflight`). No restart.
- **Install** (`nor.c`, power-safe): verify the bundle, erase the backup record
  (stock is selected from here), write and read back `kernel1`, `dtb1` and
  `userapp1`, then write the record with the bundle's SHA-256 stamped in its
  padding. A power cut before the last step boots stock; install again.
- **After restart** `fpvos-update nand boot` reads the stamp into
  `/etc/fpvos-installed-sha256`, which the flasher checks against the bundle.
  A unit installed from stock has no stamp, so it reports no hash until its
  first update.
- Only bank-1 partitions and the record are ever erased; bank 0, U-Boot and
  `factory` are refused by the tool itself.
- **Before the first erase above 16 MiB** (the record, `userapp1`) the tool
  proves the flash driver addresses it right: it marks `kernel1`'s last sector,
  erases and writes the sector 16 MiB above it (in `userapp1`), and checks the
  low one did not change. A driver that dropped the address's top byte would
  otherwise erase stock's bank, 16 MiB below. Both sectors are left as found.
- **The record's header sector is erased first** (it is the flash's last), so
  a cut erase never leaves a header over erased entries. What a cut leaves
  (whole pages of the record, or erased ones) is known as fpvOS's own: `nand
  stock`, an install, and stock's `install.sh` all erase it; anything else
  there is left alone.

`tools/fpvos-update/tests/test_p1_aio.py` runs `nor.c` and the real receiver
and helper on a simulated 32 MiB NOR: update, stock return, power cuts during
each partition, the record's write and its erase, a driver that cuts addresses,
and refusals.

## Build

```
./build.sh p1-aio
```

Output is under `output/p1-aio/images/`:

- `fpvos-p1-aio-install.tar`: the bundle above.
- `kernel.img` / `uImage`: the guarded kernel, LZ4, the format the Air
  boots and the SPL loads. It is for `kernel1`.
- `rootfs.squashfs`: the root, for `userapp1`. `rootfs.cpio.xz` /
  `rootfs.cpio.uboot` are the same tree as a RAM boot's initrd.
- `betafpv-p1-aio-noflash.dtb`: the same tree with the QSPI controller
  disabled, for a first RAM boot in which Linux never touches the NOR.
- `betafpv-p1-aio.dtb`: the AIO's device tree. It includes the Air's
  (`board/p1-air/dts`) and replaces the flash node and `/chosen`. Its
  compatible, `betafpv,p1-aio`, is the AIO's own: the P1 Air's NAND updater
  checks for `betafpv,p1-air`, so it refuses this board.

### Sizes

`post-image.sh` fails the build when an image is over its partition.

Build of 2026-11-30:

| Image | Size | Partition | Free |
|---|---|---|---|
| `kernel.img` | 3,739,136 | `kernel0/1`, 3,801,088 | 61,952 (60 KiB) |
| `betafpv-p1-aio.dtb` | 11,740 | `dtb0/1`, 262,144 | 250,404 |
| `rootfs.squashfs` | 1,904,640 | `userapp0/1`, 8,585,216 | 6,680,576 |

The kernel is the tight one. Squashfs cost it 15 KiB (its XZ decoder was
already there for the initrd). If it grows past the partition, the cheap cuts
are `KALLSYMS`, `IKCONFIG` and `DEBUG_FS`. They are kept for now because they
help read an oops on a board nothing has run on.

`tests/install-sim.sh` runs `install.sh` with stock 2.1.2's own busybox (a
chroot of stock's root) on a simulated stock flash: files for `/dev/mtdN`, a
`flash_erase` that writes 0xff. It checks that each image lands in bank 1, that
bank 0 and record 0 are untouched, that `select` refuses before `bank1`, that
`bank1` leaves the backup area erased, and that a second run refuses.

## Not done

- **TODO: boot straight from the NOR.** The root is copied into RAM at every
  boot only so the updater can rewrite bank 1 while fpvOS runs. That costs
  about 7 MiB of RAM and some boot time, and adds a `pivot_root` step to the
  boot. The aim is to run from the NOR's squashfs directly, as stock does, and
  move the rewrite of bank 1 somewhere fpvOS is not running from bank 1: for
  example, the updater restarts into a RAM-loaded updater (the USB loader, or a
  small initramfs image), which writes the bank and selects it.
- **Hardware:** on a tester's AIO, fpvOS has been written to bank 1 from stock,
  started from RAM through stock's U-Boot USB loader, selected, and booted
  from the NOR (the SPL loading our kernel and DTB, the squashfs root); it binds
  and flies. Not yet run: any write to the NOR from our kernel, and, unless
  that unit's build already had it, the run-from-RAM `/sbin/init`.
  That U-Boot's `bootm` only takes `kernel.img` (it hangs unless its first
  address holds "OTRA"), sub-commands included. 6.18 has no named entry for the `py25q256lc` (stock's
  4.9 has one), so it relies on the chip's SFDP tables.
- **A unit that boots but can't be reached** over USB (no crash, so no boot
  guard) can only go back to stock through the serial console.
- **4-byte addressing:** 32 MiB of NOR needs 4-byte addresses. If the kernel
  leaves the chip in 4-byte mode, a watchdog reset could stop the boot ROM
  reading it until a power cycle. Stock Linux has the same problem and copes,
  but check it.
- **Settings:** Kestrel's settings and pairing live on stock's `usr_data`
  (jffs2, 512 KiB, read-write in the device tree), in `fpvos/kestrel-air`
  beside stock's own files (`S45settings`); if it does not mount, Kestrel
  runs on defaults in RAM. Not yet run on hardware.
- **Updates:** not run on hardware: the run-from-RAM `pivot_root`, the
  updater on the AIO's USB serial port, and writes to the NOR (`mtd0` must be
  writable; the stage-1 kit asks for its flags).
- **Recovery:** none. The kernel has 3.6 MiB and no room for the Air's
  embedded recovery. The 4 MiB past `userapp1` is unpartitioned and could hold
  one.
- **Entry from stock in the apps:** stock has no `ota_upgrade` (a tester's
  serial reboot packet was ignored), only `/etc/fb_reboot 9311` over SSH. Over
  SSH it needs `PATH=/sbin:/usr/sbin:/bin:/usr/bin` in front: dropbear's PATH
  has no `/sbin`, where `devmem` and `reboot` are.
