fpvOS for the BETAFPV P1 AIO: flash install
===========================================
EXPERIMENTAL. For a P1 AIO on stock P1_SKY_AIO 2.1.2 only; the installer
refuses anything else. fpvOS has booted on an AIO from RAM, not yet from flash.

The AIO's NOR has two banks. Stock runs from bank 0 and is never written.
Stage 1 writes fpvOS to bank 1: the unit still boots stock. Stage 2 writes the
GPT's backup record, which selects bank 1: the unit then boots fpvOS. Erasing
that record brings stock back.

You need: the AIO on stock with its RNDIS network (PC at 192.168.3.50),
BETAFPV's root password, an OpenSSH client, and fpvos-p1-aio-install.tar in
the current directory. Windows: run these in Command Prompt (cmd), not
PowerShell (it has no "<" redirection).

This bundle selects bank 1 with a boot record made for one unit's GUIDs (each
AIO's are its own): on any other unit, check stops at "GPT record 0 is not
the one this bundle was made for". The fpvOS Flasher Companion makes the
bundle for the unit plugged in; use it instead.

A unit that runs stock from bank 1
----------------------------------
Some units are the other way round: stock runs from bank 1, selected by the
backup record, and record 0 is erased. The installer sees it from the kernel's
command line and takes the other bank there too: stage 1 ("bank1" is still its
name) writes fpvOS to bank 0, and stage 2 writes GPT record 0 to the gpt
partition. Stock's bank 1 and its backup record are never written. Such a unit
needs its own bundle (gpt-head.bin and gpt1.sha256 in place of gpt-tail.bin
and gpt0.sha256), which the Flasher Companion makes. Back to stock there:
"sf probe", then "sf erase 90000 10000" (the gpt partition, which then holds
nothing else). NEVER "sf erase 1ff0000 10000" on such a unit: that is stock's
own record. The Flasher Companion's "Back to stock" tells the two apart.

1. Check (writes nothing)
-------------------------
  ssh -o HostKeyAlgorithms=+ssh-rsa root@192.168.3.99 "cd /tmp && rm -rf fpvos-p1-aio-install && tar -xf - && sh fpvos-p1-aio-install/install.sh check" < fpvos-p1-aio-install.tar
It must end with "all checks pass; nothing written". Any STOP: send its output
and don't go on. (If .99 doesn't answer, try 192.168.3.100.)

2. Stage 1: write bank 1 (stock still boots)
--------------------------------------------
  ssh -o HostKeyAlgorithms=+ssh-rsa root@192.168.3.99 "cd /tmp && rm -rf fpvos-p1-aio-install && tar -xf - && sh fpvos-p1-aio-install/install.sh bank1" < fpvos-p1-aio-install.tar
It erases and writes about 7 MB of NOR: a few minutes. Don't unplug it until
it says "bank 1 written and verified". Then test bank 1 with a RAM boot whose
root is the flash, before going on.

3. Stage 2: select bank 1 (the unit boots fpvOS from now on)
------------------------------------------------------------
  ssh -o HostKeyAlgorithms=+ssh-rsa root@192.168.3.99 "cd /tmp && rm -rf fpvos-p1-aio-install && tar -xf - && sh fpvos-p1-aio-install/install.sh select" < fpvos-p1-aio-install.tar
When it says "selected", power-cycle the AIO (unplug, wait, plug in). It comes
up as "P1 AIO - fpvOS" with USB Ethernet (NCM):
  ssh root@192.168.2.1        (password: root)
Settings and pairing are kept in RAM only for now: a reboot forgets them.

Going back to stock
-------------------
Erase the backup record from U-Boot's USB loader (1d6b:0100, "USB download
gadget"): "sf probe", then "sf erase 1ff0000 10000" (the flash's last 64 KiB,
which hold nothing else). The next power cycle boots stock. (A unit whose
stock runs from bank 1 is the other way round: see above.)
- From fpvOS, the loader starts with:  fpvos-p1-aio-loader yes
  (fpvOS images before 2026-12-04 have no such command, and no /dev/mem for
  devmem: on those, "echo c > /proc/sysrq-trigger" three times in a row,
  waiting for fpvOS each time, gets there, as a crash does.)
- If fpvOS crashes or hangs, the loader starts by itself after three failed
  boots in a row.
- If fpvOS never starts, or runs but can't be reached over USB, the only way
  back is the serial console (U-Boot, same sf commands). Report it.
fpvOS also has "fpvos-p1-aio-stock yes", which erases the record from Linux;
its flash write path is not yet proven on an AIO, so prefer the loader.
