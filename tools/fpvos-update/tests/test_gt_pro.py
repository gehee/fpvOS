# SPDX-License-Identifier: GPL-2.0-or-later
"""The Ascent GT Pro's gtpro-serial against a simulated unit: the updater and the
shell on one port, the switch back to stock, and an update that keeps stock's bank
whichever that is."""
import os
from pathlib import Path
import pty
import select
import signal
import struct
import subprocess
import sys
import tempfile
import time
import tty
import unittest

from test_lite import BANK, FPVOS_NAMES, PKG, SRC, Unit, asw, bank_sections, bsel

BACKEND = PKG / 'backends/ascent-gt-pro'


class GtUnit(Unit):
    """fpvOS on BOOTED, stock on the other bank with read-only nodes alone."""

    def __init__(self, bin_dir, booted=1):
        super().__init__(bin_dir, booted=booted)
        self.booted = booted
        self.exe = Path(bin_dir) / 'gtpro-serial'
        (self.root / 'etc/app.version').unlink()
        (self.root / 'factory/mp_cfg.json').unlink()
        (self.root / 'etc/fpvos-version').write_text('2026.12.alpha11+gabcdef12\n')
        shell = self.root / 'shell'
        shell.write_text('#!/bin/sh\necho "shell $(tty)"\nPS1="gt# " exec /bin/sh -i 2>&1\n')
        shell.chmod(0o755)
        self.shell = shell

    def guard(self):
        for n in (0, 1, 5) + BANK[not self.booted]:
            p = self.root / f'dev/mtd{n}'
            p.rename(f'{p}ro')
            os.chmod(f'{p}ro', 0o444)

    def mtd(self, n):
        p = self.root / f'dev/mtd{n}'
        return (p if p.exists() else Path(f'{p}ro')).read_bytes()

    def start(self):
        self.master, self.slave = pty.openpty()
        tty.setraw(self.master)
        self.process = subprocess.Popen([str(self.exe), os.ttyname(self.slave), str(self.shell)],
                                        env=self.environ(), start_new_session=True)
        self.seq = 0

    def hear(self, what, timeout=5):
        out, deadline = b'', time.time() + timeout
        while what not in out:
            r, _, _ = select.select([self.master], [], [], max(0, deadline - time.time()))
            assert r, out
            out += os.read(self.master, 4096)
        return out

    def quiet(self):
        while select.select([self.master], [], [], 0.3)[0]:
            os.read(self.master, 4096)


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory()
        b = Path(cls.build.name)
        subprocess.run([sys.executable, str(PKG / 'generate-profile.py'), str(BACKEND / 'profile.json'), str(b / 'profile.c')], check=True)
        flags = ['-O2', '-Wall', '-Wextra', '-Werror', '-I' + str(SRC)]
        for name in ('receiver', 'verify'):
            subprocess.run(['cc', *flags, f'-Dmain=fpvos_{name}_main', '-c', str(SRC / f'{name}.c'), '-o', str(b / f'{name}.o')], check=True)
        subprocess.run(['cc', *flags, str(SRC / 'main.c'), str(b / 'receiver.o'), str(b / 'verify.o'), str(b / 'profile.c'),
                        str(BACKEND / 'gt.c'), '-o', str(b / 'gtpro-serial')], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.build.cleanup()

    def unit(self, names=None, **kw):
        u = GtUnit(self.build.name, **kw)
        self.addCleanup(u.close)
        for data, n in zip(bank_sections(**({'names': names} if names else {})), BANK[not u.booted]):
            u.put(n, data)
        u.guard()
        self.before = {n: u.mtd(n) for n in range(10)}
        u.start()
        u.hear(b'gt# ')
        return u

    def assert_only(self, u, *changed):
        for n in range(10):
            if n not in changed:
                self.assertEqual(u.mtd(n), self.before[n], f'mtd{n}')

    def test_identity(self):
        f = self.unit().find()
        self.assertEqual((f['name'], f['firmware'], f['hardware'], f['detail'], f['sdk'], f['status']),
                         ('Ascent_GT_pro', 'Ascent_G_Sky_17_5_16', 'FPV-Ascent-Sky-486-V1.0-1.0', 'normal mode',
                          '2026.12.alpha11+gabcdef12', 0))

    def test_back_to_stock(self):
        u = self.unit()
        self.assertEqual(u.reboot('stock'), (0, 'rebooting into stock firmware'))
        self.assertTrue(u.rebooted())
        for b in range(8):
            self.assertEqual(u.block(2, b)[:10], bsel(0))
        self.assert_only(u, 2)

    def test_no_stock_there(self):
        for names, why in ((FPVOS_NAMES, 'holds fpvOS'), (['fpv'], 'no intact stock')):
            u = self.unit(names)
            status, detail = u.reboot('stock')
            self.assertEqual(status, -1)
            self.assertIn(why, detail)
            self.assert_only(u)
            self.assertFalse(u.rebooted(0.5))

    def test_back_to_stock_on_bank_1(self):
        u = self.unit(booted=0)
        self.assertEqual(u.reboot('stock'), (0, 'rebooting into stock firmware'))
        self.assertEqual(u.block(2, 0)[:10], bsel(1))
        self.assert_only(u, 2)

    def test_update_mode_is_a_restart(self):
        """Asked for on the app volume, for app-volume to find; not without one."""
        u = self.unit()
        self.assertEqual(u.reboot('clean'), (-1, 'the app volume is not mounted'))
        self.assertEqual(u.ack(u.send(0x72)), (-1, 'enter clean mode first'))
        (u.root / 'run/usrdata.mounted').write_text('')
        self.assertEqual(u.reboot('clean'), (0, 'rebooting into clean mode'))
        self.assertTrue((u.root / 'usrdata/update-mode').exists())
        self.assertTrue(u.rebooted())
        self.assert_only(u)

    def test_an_update_keeps_the_stock_bank(self):
        """In the update system (in RAM: none of the bank in use), on either bank,
        with a root filesystem of its own each time."""
        for booted in (1, 0):
            with self.subTest(booted=booted):
                u = GtUnit(self.build.name, booted=booted)
                self.addCleanup(u.close)
                (u.root / 'run/update-mode').write_text('')
                for bank, names in ((not booted, {}), (booted, {'names': FPVOS_NAMES})):
                    for data, n in zip(bank_sections(**names), BANK[bank]):
                        u.put(n, data)
                u.guard()
                before = {n: u.mtd(n) for n in range(10)}
                u.start()
                u.hear(b'gt# ')
                self.assertEqual(u.find()['detail'], 'clean RAM mode')
                new = bank_sections(FPVOS_NAMES)
                image = asw([b'boot', b'env'] + new, board=4, version=(17, 5, 16), upgrade=(0, 0, 1, 1, 1))
                self.assertEqual(u.upload(image, '/tmp/pc/Ascent_G_Sky_17_5_16.img'), (0, 'OK'))
                self.assertEqual(u.wait_installed(), (4, f'installed in bank {booted}'))
                for n in (0, 1, 5) + BANK[not booted]:
                    self.assertEqual(u.mtd(n), before[n], f'mtd{n}')
                for data, n in zip(new, BANK[booted]):
                    self.assertEqual(u.mtd(n)[:len(data)], data, f'mtd{n}')
                self.assertEqual(u.block(2, 0)[:10], bsel(booted))

    def test_a_lite_s_image_is_refused(self):
        u = GtUnit(self.build.name)
        self.addCleanup(u.close)
        rc, detail = u.install(asw([b'boot', b'env'] + bank_sections(FPVOS_NAMES), board=3))
        self.assertEqual((rc, detail), (1, 'install failed: image for board 3, this unit 4'))

    def settings_tool(self, u, body):
        tool = u.root / 'usr/sbin/gtpro-settings'
        tool.parent.mkdir(parents=True, exist_ok=True)
        (u.root / 'run').mkdir(exist_ok=True)
        tool.write_text('#!/bin/sh\n' + body)
        tool.chmod(0o755)

    def test_settings_saved(self):
        u = self.unit()
        self.settings_tool(u, 'echo "gtpro-settings 1"; echo end\n')
        p = u.send(209)
        self.assertEqual((struct.unpack('<i', p[:4])[0], p[4:]), (0, b'gtpro-settings 1\nend\n'))
        for body, why in (('echo no chip ID; exit 1\n', 'no chip ID'), ('exit 1\n', 'settings not readable'),
                          ('head -c 40000 /dev/zero | tr "\\0" x\n', 'settings not readable'), ('exit 0\n', 'settings not readable')):
            self.settings_tool(u, body)
            self.assertEqual(u.ack(u.send(209)), (-1, why))
        self.assertFalse(u.rebooted(0.3))
        self.assert_only(u)

    def test_settings_restored(self):
        u = self.unit()
        self.settings_tool(u, f'[ "$1" = restore ] && cp "$2" {u.root}/got && echo OK\n')
        text = b'gtpro-settings 1\n' + b'x' * 9000 + b'\nend\n'
        self.assertEqual(u.ack(u.send(210, text)), (0, 'OK'))
        self.assertEqual((u.root / 'got').read_bytes(), text)
        self.assertFalse((u.root / 'run/gtpro-settings.in').exists())
        self.assertTrue(u.rebooted())
        self.assert_only(u)

    def test_settings_refused(self):
        u = self.unit()
        self.settings_tool(u, "echo \"these are another unit's settings\"; exit 1\n")
        self.assertEqual(u.ack(u.send(210, b'x')), (-1, "these are another unit's settings"))
        self.assertEqual(u.ack(u.send(210)), (-1, 'invalid settings'))
        self.assertEqual(u.ack(u.send(210, b'x' * 32769)), (-1, 'invalid settings'))
        self.assertFalse(u.rebooted(0.5))

    def test_shell_and_updater_share_the_port(self):
        u = self.unit()
        os.write(u.master, b'echo $((40 + 2))\n')
        u.hear(b'42')
        u.quiet()
        for _ in range(5):
            u.find()
        time.sleep(3.2)
        os.write(u.master, b'echo $((50 + 3))\n')
        self.assertNotIn(b'OTRA', u.hear(b'53'))
        # a job the terminal stops, as on any other
        os.write(u.master, b'sleep 60\n')
        time.sleep(0.5)
        os.write(u.master, b'\x03')
        u.hear(b'gt# ')
        os.write(u.master, b'exit\n')
        u.hear(b'gt# ')

    def test_a_noisy_shell_does_not_reach_the_updater_s_replies(self):
        u = self.unit()
        os.write(u.master, b'while :; do echo noise; done\n')
        u.hear(b'noise')
        os.write(u.master, struct.pack('<4sH', b'OTRA', 3292)[:6])      # the shell unheard from here
        u.quiet()
        time.sleep(3.2)
        os.write(u.master, b'\x03')

    def test_goes_with_its_port(self):
        u = self.unit()
        u.find()
        os.close(u.slave)
        os.close(u.master)
        u.process.wait(timeout=5)
        time.sleep(1.5)
        r = subprocess.run(['pgrep', '-f', str(u.root)], capture_output=True, text=True)
        self.assertEqual(r.stdout, '')
        u.process = None


if __name__ == '__main__':
    unittest.main()
