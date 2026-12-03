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
which hold nothing else). The next power cycle boots stock.
- From fpvOS, the loader starts with:  devmem 0x0a106138 32 3; reboot
- If fpvOS crashes or hangs, the loader starts by itself after three failed
  boots in a row.
- If fpvOS never starts, or runs but can't be reached over USB, the only way
  back is the serial console (U-Boot, same sf commands). Report it.
fpvOS also has "fpvos-p1-aio-stock yes", which erases the record from Linux;
its flash write path is not yet proven on an AIO, so prefer the loader.
