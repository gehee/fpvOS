#!/usr/bin/env python3
"""fpvos-usb-storage (DVR > USB Storage) against a stand-in card, gadget and
init scripts: the card unmounted before it is shared, the drive added to the
gadget and taken away again, and every way it ends - the menu, the computer's
eject, USB unplugged - giving the card back for recording. Shared by every
AR9311 receiver (common/ar9311's overlay); the VRX Pro takes the same script."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest

BOARD = Path(__file__).resolve().parents[1]
SCRIPT = BOARD.parent/'common/ar9311/rootfs-overlay/usr/sbin/fpvos-usb-storage'
GADGET = 'sys/kernel/config/usb_gadget/fpvos'


@unittest.skipUnless(shutil.which('flock') and shutil.which('setsid'), 'needs flock and setsid')
class UsbStorage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = root = Path(self.tmp.name).resolve()
        self.bin = root/'bin'
        text = SCRIPT.read_text()
        text = text.replace('PATH=/sbin:', f'PATH={self.bin}:/sbin:')
        text = text.replace('"/dev/', f'"{root}/dev/').replace(' /dev/$', f' {root}/dev/$')
        # Plain files stand in for the block devices.
        text = text.replace('[ -b ', '[ -e ').replace('[ ! -b ', '[ ! -e ')
        for prefix in ('/run/', '/sys/', '/proc/', '/mnt/sd', '/etc/init.d/', '/etc/default/'):
            text = text.replace(prefix, str(root)+prefix)
        self.script = root/'fpvos-usb-storage'
        self.script.write_text(text)
        self.script.chmod(0o755)
        for d in ('run', 'proc', 'mnt/sd', 'etc/init.d', 'dev', 'sys/class/block',
                  'sys/class/udc/8000000.usb', GADGET + '/configs/c.1', GADGET + '/functions/ncm.usb0'):
            (root/d).mkdir(parents=True)
        (root/GADGET/'UDC').write_text('8000000.usb\n')
        (root/'sys/class/udc/8000000.usb/state').write_text('configured\n')
        card = root/'sys/devices/platform/1c00000.mmc/mmc_host/mmc0/mmc0:aaaa/block/mmcblk0'
        (card/'device').mkdir(parents=True)
        (card/'device/type').write_text('SD\n')
        (card/'size').write_text('62333952\n')
        (card/'mmcblk0p1').mkdir()
        (card/'mmcblk0p1/partition').write_text('1\n')
        (root/'sys/class/block/mmcblk0').symlink_to(card)
        (root/'dev/mmcblk0').write_text('')
        (root/'dev/mmcblk0p1').write_text('')
        self.mounted(True)
        self.bin.mkdir()
        mounted = root/'mounted'
        self.command('mountpoint', f'[ -e "{mounted}" ]')
        # configfs makes a function's LUN as its directory is made.
        self.command('mkdir', f'''for a; do case "$a" in -*) ;; *)
            /bin/mkdir -p "$a" || exit 1
            case "$a" in */functions/mass_storage.*)
                [ -e "{root}/no-mass-storage" ] && {{ rmdir "$a"; exit 1; }}
                /bin/mkdir -p "$a/lun.0"
                for f in file removable cdrom ro inquiry_string forced_eject; do : > "$a/lun.0/$f"; done ;;
            esac ;; esac; done''')
        self.command('rmdir', 'for a; do case "$a" in */functions/mass_storage.*) rm -r "$a" ;; *) /bin/rmdir "$a" ;; esac; done')
        self.command('blockdev', f'echo "blockdev $*" >> "{root}/calls"')
        self.command('blkid', 'echo "$1: TYPE=\\"exfat\\""')
        self.command('fsck.exfat', f'echo "fsck.exfat $*" >> "{root}/calls"')
        self.command('ip', ':')
        self.command('pidof', 'exit 1')
        self.command('sync', ':')
        p = root/'etc/init.d/S45ar9311-sd'
        p.write_text(f'#!/bin/sh\necho "S45ar9311-sd $*" >> "{root}/calls"\n'
                     f'case "$1" in stop) rm -f "{mounted}" ;; start) : > "{mounted}" ;; esac\n')
        p.chmod(0o755)

    def mounted(self, on):
        (self.root/'proc/mounts').write_text('/dev/mmcblk0p1 /mnt/sd exfat rw 0 0\n' if on else '')
        if on: (self.root/'mounted').write_text('')
        elif (self.root/'mounted').exists(): (self.root/'mounted').unlink()

    def command(self, name, body):
        p = self.bin/name
        p.write_text(f'#!/bin/sh\n{body}\n')
        p.chmod(0o755)

    def run_script(self, verb):
        return subprocess.run(['sh', str(self.script), verb], capture_output=True, text=True, timeout=10)

    def status(self):
        return self.run_script('status').stdout.strip()

    def calls(self):
        p = self.root/'calls'
        return p.read_text() if p.exists() else ''

    def wait_for(self, predicate, timeout=10):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if predicate(): return
            time.sleep(.05)
        self.fail('timed out: ' + self.status())

    def lun(self):
        return self.root/GADGET/'functions/mass_storage.dvr/lun.0'

    def share(self):
        r = self.run_script('on')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('Sharing the SD card, 31.9 GB', r.stdout)
        self.wait_for(lambda: self.status().startswith('on '))
        self.assertEqual(self.status(), 'on SD card, 31.9 GB')
        self.assertIn('S45ar9311-sd stop', self.calls())
        self.assertFalse((self.root/'mounted').exists(), 'unmounted before it is shared')
        self.assertEqual((self.lun()/'file').read_text().strip(), f'{self.root}/dev/mmcblk0', 'the whole card')
        self.assertEqual((self.lun()/'removable').read_text().strip(), '1')
        self.assertEqual((self.lun()/'ro').read_text().strip(), '0')
        self.assertTrue((self.root/GADGET/'configs/c.1/mass_storage.dvr').is_symlink(), 'in the configuration')
        self.assertEqual((self.root/GADGET/'UDC').read_text().strip(), '8000000.usb', 'bound again')

    def assertBack(self, why):
        self.wait_for(lambda: self.status().startswith('off'))
        self.assertEqual(self.status(), f'off {why}')
        self.assertTrue((self.root/'mounted').exists(), 'mounted again')
        self.assertFalse((self.root/GADGET/'functions/mass_storage.dvr').exists(), 'the drive taken away')
        self.assertFalse((self.root/GADGET/'configs/c.1/mass_storage.dvr').exists())
        self.assertIn(f'fsck.exfat -p {self.root}/dev/mmcblk0p1', self.calls(), 'checked before it is mounted')
        self.assertIn('blockdev --rereadpt', self.calls())
        self.assertTrue((self.root/'mnt/sd/fpvos/recordings').is_dir(), 'the folder made again')
        self.assertEqual((self.root/GADGET/'UDC').read_text().strip(), '8000000.usb')

    def test_check(self):
        r = self.run_script('check')
        self.assertEqual((r.returncode, r.stdout.strip()), (0, 'SD card, 31.9 GB'))

    def test_no_card(self):
        (self.root/'dev/mmcblk0').unlink()
        r = self.run_script('on')
        self.assertEqual((r.returncode, r.stdout.strip()), (1, 'No SD card'))
        self.assertEqual(self.calls(), '')

    def test_kernel_without_mass_storage(self):
        (self.root/'no-mass-storage').write_text('')
        r = self.run_script('check')
        self.assertEqual((r.returncode, r.stdout.strip()), (1, 'Needs updated fpvOS firmware'))

    def test_card_used_elsewhere(self):
        (self.root/'proc/mounts').write_text(f'{self.root}/dev/mmcblk0p1 /mnt/other exfat rw 0 0\n')
        r = self.run_script('check')
        self.assertEqual((r.returncode, r.stdout.strip()), (1, 'The card is in use'))

    def test_turned_off(self):
        self.share()
        second = self.run_script('on')
        self.assertEqual((second.returncode, second.stdout.strip()), (1, 'USB Storage is already on'))
        r = self.run_script('off')
        self.assertEqual((r.returncode, r.stdout.strip()), (0, 'Giving the card back'))
        self.assertBack('turned off')
        self.assertEqual(self.run_script('off').stdout.strip(), 'USB Storage is off')

    def test_ejected_on_the_computer(self):
        self.share()
        (self.lun()/'file').write_text('\n')   # f_mass_storage closes it on the eject
        self.assertBack('ejected on the computer')

    def test_unplugged(self):
        self.share()
        (self.root/'sys/class/udc/8000000.usb/state').write_text('not attached\n')
        self.assertBack('USB unplugged')

    def test_card_busy(self):
        # A file kept open on the card: the unmount never happens.
        (self.root/'etc/init.d/S45ar9311-sd').write_text(
            f'#!/bin/sh\necho "S45ar9311-sd $*" >> "{self.root}/calls"\n')
        self.assertEqual(self.run_script('on').returncode, 0)
        self.wait_for(lambda: self.status().startswith('failed'), timeout=15)
        self.assertEqual(self.status(), 'failed the card is in use')
        self.assertFalse((self.root/GADGET/'functions/mass_storage.dvr').exists(), 'never shared')


if __name__ == '__main__':
    unittest.main()
