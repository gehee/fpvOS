# SPDX-License-Identifier: GPL-2.0-or-later
"""The P1 AIO's updater (backends/p1-aio) on a file standing in for its 32 MiB
SPI NOR: the NOR tool (nor.c) with the real verifier and image checks (libfdt
stands in, as in test_p1_gnd), then the whole exchange the fpvOS web flasher
has with the unit - through the real receiver and the board's own helper
script - for an update and for the return to stock.

What must hold: stock's bank 0, its GPT record 0 and everything below them
are never written; bank 1 is written only while stock is selected, and fpvOS
is selected only once bank 1 reads back right; a power cut at any point
leaves stock or the new fpvOS selected, never a half-written bank."""
import hashlib
import importlib.util
import os
from pathlib import Path
import pty
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import tty
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[3]
PKG = ROOT / 'br-external/package/fpvos-update'
SRC = PKG / 'src'
BACKEND = PKG / 'backends/p1-aio'
BOARD_DIR = ROOT / 'br-external/board/p1-aio'
sys.path.insert(0, str(ROOT / 'tools/fpvos-update'))
from boards import get_profile  # noqa: E402
import package  # noqa: E402
import client as CLIENT  # noqa: E402

_spec = importlib.util.spec_from_file_location('mkar9311img', ROOT / 'boot/mkar9311img.py')
mkar = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mkar)

BOARD = get_profile('p1-aio')
FLASH = 0x2000000
TAIL, TAIL_SIZE = 0x1ffb000, 0x5000
SECTOR = 0x1000
# mtd: (name, offset, size), as fpvOS's device tree numbers the NOR
PARTS = {4: ('gpt', 0x90000, 0x10000),
         12: ('kernel0', 0x3c0000, 0x3a0000), 13: ('kernel1', 0x760000, 0x3a0000),
         14: ('dtb0', 0xb00000, 0x40000), 15: ('dtb1', 0xb40000, 0x40000),
         16: ('userapp0', 0xb80000, 0x830000), 17: ('userapp1', 0x13b0000, 0x830000)}
BANK1 = [PARTS[13], PARTS[15], PARTS[17]]
RECORD0 = (BOARD_DIR / 'stock-2.1.2-gpt-primary.bin').read_bytes()

# The device-tree rule alone: a root compatible list kept as plain strings
# after a 40-byte header (test_p1_gnd's stand-in for libfdt).
FDT_STUB = r"""
#include <stddef.h>
#include <string.h>
static inline int fdt_check_full(const void *d, size_t n) { (void)d; return n < 40; }
static inline size_t fdt_totalsize(const void *d) { return 40 + strlen((const char *)d + 40) + 1 + strlen((const char *)d + 40 + strlen((const char *)d + 40) + 1) + 1; }
static inline int fdt_node_check_compatible(const void *d, int node, const char *c)
{
    const char *first = (const char *)d + 40, *second = first + strlen(first) + 1;
    (void)node;
    return strcmp(first, c) && strcmp(second, c);
}
"""


def kernel_img(seed=b'kernel', name=b'fpvOS P1 AIO'):
    """An OTRA container around an ARM64 LZ4 uImage named for the board, as
    post-image.sh makes kernel.img."""
    payload = b'\x04\x22\x4d\x18\x64\x40\xa7' + hashlib.sha256(seed).digest() * 40
    h = bytearray(64)
    struct.pack_into('>7I4B', h, 0, 0x27051956, 0, 0, len(payload), 0x20200000, 0x20200000,
                     zlib.crc32(payload), 5, 22, 2, 5)
    h[32:32 + len(name)] = name
    struct.pack_into('>I', h, 4, zlib.crc32(h))
    return mkar.wrap(bytes(h) + payload)


def dtb(compatible=b'betafpv,p1-aio'):
    return bytes(40) + compatible + b'\0artosyn,proxima-9311\0'


def bundle(directory, seed=b'one', release='2026.12.test', **images):
    d = Path(directory)
    d.mkdir(parents=True, exist_ok=True)
    (d / 'kernel.img').write_bytes(images.get('kernel', kernel_img(seed)))
    (d / 'betafpv-p1-aio.dtb').write_bytes(images.get('dtb', dtb()))
    (d / 'rootfs.squashfs').write_bytes(images.get('root', b'hsqs' + hashlib.sha256(seed).digest() * 300))
    data = package.build(d, BOARD, release)
    path = d / 'fpvos.fwu'
    path.write_bytes(data)
    return path, data


class Base(unittest.TestCase):
    """The build, the simulated NOR and the checks; no tests of its own."""

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.d = d = Path(cls.temp.name)
        cls.work = d / 'work'
        (d / 'include').mkdir()
        (d / 'include/libfdt.h').write_text(FDT_STUB)
        subprocess.run([sys.executable, str(PKG / 'generate-profile.py'), str(BACKEND / 'profile.json'),
                        str(d / 'profile.c')], check=True)
        subprocess.run([sys.executable, str(BACKEND / 'gen-gpt.py'), str(BOARD_DIR), str(d / 'aio-gpt.c')], check=True)
        cc = ['cc', '-O2', '-Wall', '-Wextra', '-Werror', '-I' + str(SRC), '-I' + str(d / 'include')]
        subprocess.run(cc + [str(SRC / 'verify.c'), str(d / 'profile.c'), str(BACKEND / 'images.c'),
                             '-o', str(d / 'verify')], check=True)
        subprocess.run(cc + ['-DAIO_FILE_TEST', f'-DAIO_FLASH="{d}/flash"', f'-DAIO_SYSFS="{d}/sysfs"',
                             f'-DAIO_WORK="{cls.work}"', f'-DAIO_IDENTITY="{d}/identity"',
                             f'-DAIO_VERIFY="{d}/verify"', str(BACKEND / 'nor.c'), str(d / 'profile.c'),
                             str(d / 'aio-gpt.c'), '-o', str(d / 'nor')], check=True)
        # The unit's own build: the real MTD erase, as Buildroot compiles it.
        subprocess.run(cc + ['-c', str(BACKEND / 'nor.c'), '-o', str(d / 'nor-target.o')], check=True)
        # What a tail selecting bank 1 is: the generator's, from mkgptbank.py.
        subprocess.run([sys.executable, str(BOARD_DIR / 'mkgptbank.py'), str(BOARD_DIR / 'stock-2.1.2-gpt-primary.bin'),
                        str(d / 'tail.bin')], check=True)
        cls.tail = (d / 'tail.bin').read_bytes()
        sysfs = d / 'sysfs'
        (sysfs / 'mtd0').mkdir(parents=True)
        (sysfs / 'mtd0/size').write_text(f'{FLASH}\n')
        (sysfs / 'mtd0/erasesize').write_text(f'{SECTOR}\n')
        (sysfs / 'mtd0/type').write_text('nor\n')
        for n, (name, offset, size) in PARTS.items():
            (sysfs / f'mtd{n}').mkdir()
            (sysfs / f'mtd{n}/name').write_text(name + '\n')
            (sysfs / f'mtd{n}/offset').write_text(f'{offset}\n')
            (sysfs / f'mtd{n}/size').write_text(f'{size}\n')

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        # Stock 2.1.2 as it leaves the NOR: its loaders and data (marked here),
        # GPT record 0, bank 0, and the tail erased.
        flash = bytearray(b'\xff' * FLASH)
        for i, (offset, size) in enumerate([(0, 0x90000), (0xa0000, 0x160000), (0x200000, 0x1c0000)]):
            flash[offset:offset + size] = bytes([0x11 * (i + 1)]) * size
        flash[0x90000:0x90000 + len(RECORD0)] = RECORD0
        flash[0x3c0000:0x3c0004] = b'OTRA'
        flash[0xb00000:0xb00004] = b'\xd0\x0d\xfe\xed'
        flash[0xb80000:0xb80004] = b'hsqs'
        (self.d / 'flash').write_bytes(flash)
        self.stock = bytes(flash)
        if self.work.exists():
            shutil.rmtree(self.work)
        self.work.mkdir(mode=0o700)
        (self.work / 'clean').touch()
        (self.d / 'identity').unlink(missing_ok=True)

    def nor(self, *args, env=None):
        return subprocess.run([str(self.d / 'nor'), *map(str, args)], capture_output=True, text=True,
                              env={**os.environ, **(env or {})}).returncode

    def flash(self):
        return (self.d / 'flash').read_bytes()

    def status(self):
        return (self.work / 'status').read_text().strip()

    def assert_stock_untouched(self, flash):
        """Everything but bank 1 and the tail is as stock left it."""
        keep = bytearray(flash)
        for _, offset, size in BANK1:
            keep[offset:offset + size] = self.stock[offset:offset + size]
        keep[TAIL:] = self.stock[TAIL:]
        self.assertTrue(keep == self.stock, 'something outside bank 1 and the tail was written')

    def assert_installed(self, flash, data, images):
        for (name, offset, size), image in zip(BANK1, images):
            self.assertEqual(flash[offset:offset + len(image)], image, name)
            pad = -len(image) % SECTOR
            self.assertEqual(flash[offset + len(image):offset + len(image) + pad], b'\xff' * pad)
        tail = flash[TAIL:]
        self.assertEqual(tail[0xe00:], self.tail[0xe00:], 'the tail selecting bank 1')
        stamp = b'FPVOSHA1' + hashlib.sha256(data).hexdigest().encode()
        self.assertEqual(tail[:72], stamp)
        self.assertEqual(struct.unpack_from('<I', tail, 72)[0], zlib.crc32(stamp))
        self.assertEqual(tail[76:0xe00], b'\xff' * (0xe00 - 76))

    def images(self, folder):
        return [(Path(folder) / n).read_bytes() for n in BOARD['names']]


class Nor(Base):
    """The NOR tool alone."""

    def test_preflight_is_stock_2_1_2_with_its_bank_intact(self):
        self.assertEqual(self.nor('preflight'), 0)
        for name, offset in (('record 0', 0x90100), ('kernel0', 0x3c0000), ('userapp0', 0xb80000)):
            with self.subTest(name):
                f = bytearray(self.stock)
                f[offset] ^= 1
                (self.d / 'flash').write_bytes(f)
                self.assertEqual(self.nor('preflight'), 1)
        # A tail neither erased nor fpvOS's is left alone.
        f = bytearray(self.stock)
        f[TAIL + 0x2000] = 0
        (self.d / 'flash').write_bytes(f)
        self.assertEqual(self.nor('preflight'), 1)

    def test_install_writes_bank_one_then_selects_it_with_its_hash(self):
        path, data = bundle(self.d / 'b1')
        self.assertEqual(self.nor('install', path), 0)
        flash = self.flash()
        self.assert_installed(flash, data, self.images(self.d / 'b1'))
        self.assert_stock_untouched(flash)
        self.assertEqual(self.status(), '100 4 installed on bank 1; restart to run it')
        # The next boot reports what runs.
        self.assertEqual(self.nor('boot'), 0)
        self.assertEqual((self.d / 'identity').read_text(), hashlib.sha256(data).hexdigest() + '\n')
        # An update over it: the newer bundle, and nothing of the older left.
        path2, data2 = bundle(self.d / 'b2', seed=b'two', release='2026.12.test2')
        self.assertEqual(self.nor('install', path2), 0)
        flash = self.flash()
        self.assert_installed(flash, data2, self.images(self.d / 'b2'))
        self.assert_stock_untouched(flash)

    def test_another_units_record_gets_its_own_tail(self):
        """Each unit's record 0 has its own GUIDs (a second tester's, from its
        installer log): the tail selecting bank 1 is made from it, byte for
        byte what mkgptbank.py makes from that record (and the Flasher
        Companion), and boot and stock know it as fpvOS's."""
        unit2 = (BOARD_DIR / 'tests/stock-2.1.2-gpt-primary-unit2.bin').read_bytes()
        tail2 = (BOARD_DIR / 'tests/gpt-tail-unit2.bin').read_bytes()
        self.assertNotEqual(unit2, RECORD0)
        f = bytearray(self.stock)
        f[0x90000:0x90000 + len(unit2)] = unit2
        (self.d / 'flash').write_bytes(f)
        self.stock = bytes(f)
        self.assertEqual(self.nor('preflight'), 0)
        path, data = bundle(self.d / 'b1')
        self.assertEqual(self.nor('install', path), 0)
        flash = self.flash()
        self.assertEqual(flash[TAIL + 0xe00:], tail2[0xe00:], "the unit's tail")
        self.assertNotEqual(tail2[0xe00:], self.tail[0xe00:])
        self.assert_stock_untouched(flash)
        self.assertEqual(self.nor('boot'), 0)
        self.assertEqual((self.d / 'identity').read_text(), hashlib.sha256(data).hexdigest() + '\n')
        self.assertEqual(self.nor('stock'), 0)
        self.assertEqual(self.flash()[TAIL:], b'\xff' * TAIL_SIZE)

    def test_a_record_with_a_guid_its_crcs_do_not_cover_is_refused(self):
        """GUIDs may differ, but the record must be whole: a GUID changed
        without its CRCs (or a CRC changed alone) is refused, nothing written."""
        for offset in (0x90000 + 512 + 56, 0x90000 + 1024 + 16, 0x90000 + 512 + 16, 0x90000 + 512 + 88):
            with self.subTest(offset=hex(offset)):
                f = bytearray(self.stock)
                f[offset] ^= 0x55
                (self.d / 'flash').write_bytes(f)
                self.assertEqual(self.nor('preflight'), 1)
                path, data = bundle(self.d / 'b1')
                self.assertEqual(self.nor('install', path), 1)
                self.assertEqual(self.flash(), bytes(f))

    def test_stock_erases_the_record_and_nothing_else(self):
        path, data = bundle(self.d / 'b1')
        self.assertEqual(self.nor('install', path), 0)
        installed = self.flash()
        self.assertEqual(self.nor('stock'), 0)
        flash = self.flash()
        self.assertEqual(flash[TAIL:], b'\xff' * TAIL_SIZE)
        self.assertEqual(flash[:TAIL], installed[:TAIL], 'bank 1 is kept, unselected')
        self.assertEqual(self.nor('stock'), 0, 'already stock: nothing to do')
        self.assertEqual(self.nor('boot'), 0)
        self.assertFalse((self.d / 'identity').exists(), 'stock selected: no fpvOS bundle reported')

    def test_a_power_cut_while_bank_one_is_written_leaves_stock_selected(self):
        path, data = bundle(self.d / 'b1')
        self.assertEqual(self.nor('install', path), 0)
        for cut in (0x760000 + 0x1000, 0xb40000, 0x13b0000 + 0x1000):  # in each part's written bytes
            with self.subTest(cut=hex(cut)):
                path2, _ = bundle(self.d / 'b2', seed=b'two')
                self.assertEqual(self.nor('install', path2, env={'AIO_FAIL_AT': str(cut)}), 1)
                flash = self.flash()
                self.assertEqual(flash[TAIL:], b'\xff' * TAIL_SIZE, 'stock selected')
                self.assert_stock_untouched(flash)
                self.assertEqual(self.status(), '0 -1 install failed; stock selected: install again')
                # Installing again recovers.
                self.assertEqual(self.nor('install', path2), 0)

    def test_a_power_cut_as_the_record_is_written_leaves_it_erased(self):
        path, data = bundle(self.d / 'b1')
        self.assertEqual(self.nor('install', path, env={'AIO_FAIL_TAIL': '1'}), 1)
        flash = self.flash()
        self.assertEqual(flash[TAIL:], b'\xff' * TAIL_SIZE)
        self.assert_stock_untouched(flash)
        self.assertEqual(self.status(), '0 -1 install failed at the boot record: install again')

    def test_a_driver_that_cuts_addresses_is_caught_before_stock_is_touched(self):
        """An erase or write above 16 MiB landing 16 MiB lower (the address's
        top byte dropped) would hit stock's bank: the check on bank 1's own
        sectors refuses first, and the flash is left exactly as it was."""
        path, data = bundle(self.d / 'b1')
        self.assertEqual(self.nor('install', path, env={'AIO_WRAP': '1'}), 1)
        self.assertEqual(self.flash(), self.stock)
        self.assertEqual(self.status(), '0 -1 install failed; nothing was changed')
        self.assertEqual(self.nor('install', path), 0)
        installed = self.flash()
        self.assertEqual(self.nor('stock', env={'AIO_WRAP': '1'}), 1)
        self.assertEqual(self.flash(), installed, 'fpvOS still selected, nothing erased')

    def test_the_addressing_check_leaves_its_sectors_as_found(self):
        path, data = bundle(self.d / 'b1')
        self.assertEqual(self.nor('install', path), 0)
        low, high = 0x760000 + 0x3a0000 - SECTOR, 0x760000 + 0x3a0000 - SECTOR + 0x1000000
        for fill in (None, b'\x5a'):  # blank, and holding something (an older image's end)
            with self.subTest(fill=fill):
                self.assertEqual(self.nor('install', path), 0)
                flash = bytearray(self.flash())
                if fill:
                    flash[low:low + SECTOR] = fill * SECTOR
                    flash[high:high + SECTOR] = fill * SECTOR
                    (self.d / 'flash').write_bytes(flash)
                before = bytes(flash)
                self.assertEqual(self.nor('stock'), 0)
                after = self.flash()
                self.assertEqual(after[TAIL:], b'\xff' * TAIL_SIZE)
                self.assertEqual(after[:TAIL], before[:TAIL])

    def test_a_power_cut_in_the_records_erase_leaves_no_header(self):
        """The record's header (the flash's last sector) is erased first: a
        cut then leaves entries without a header, which is no record."""
        path, data = bundle(self.d / 'b1')
        self.assertEqual(self.nor('install', path), 0)
        installed = self.flash()
        self.assertEqual(self.nor('stock', env={'AIO_TAIL_CUT': '1'}), 1)
        flash = self.flash()
        self.assertEqual(flash[-SECTOR:], b'\xff' * SECTOR, 'no header')
        self.assertEqual(flash[:-SECTOR], installed[:-SECTOR], 'the rest as it was')
        # What is left is known for fpvOS's own record in part: stock clears
        # it, and so does an install (which erases the record first).
        self.assertEqual(self.nor('preflight'), 0)
        self.assertEqual(self.nor('boot'), 0)
        self.assertFalse((self.d / 'identity').exists(), 'no record: no fpvOS bundle reported')
        self.assertEqual(self.nor('stock'), 0)
        self.assertEqual(self.flash()[TAIL:], b'\xff' * TAIL_SIZE)
        # Anything else there is not ours, and is left alone.
        flash = bytearray(installed)
        flash[TAIL + 0x2000] ^= 0x01
        (self.d / 'flash').write_bytes(flash)
        self.assertEqual(self.nor('stock'), 1)
        self.assertEqual(self.flash(), bytes(flash))

    def test_refusals_change_nothing(self):
        good, _ = bundle(self.d / 'good')
        cases = {
            'another kernel name': bundle(self.d / 'k', kernel=kernel_img(name=b'fpvOS P1 recovery'))[0],
            'another device tree': bundle(self.d / 't', dtb=dtb(b'betafpv,p1-air'))[0],
            'not a squashfs': bundle(self.d / 'r', root=b'\x1f\x8b\x08' + bytes(300))[0],
        }
        for name, path in cases.items():
            with self.subTest(name):
                self.assertEqual(self.nor('install', path), 1)
                self.assertEqual(self.flash(), self.stock)
        (self.work / 'clean').unlink()
        self.assertEqual(self.nor('install', good), 1, 'not in clean mode')
        self.assertEqual(self.flash(), self.stock)


class FlasherExchange(Base):
    """The web flasher's exchange (fpvOS_flasher stages/fpvos.js, here
    tools/fpvos-update/client.py) with the real receiver and the board's own
    helper script, its system paths pointed into the test directory."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        d = cls.d
        defs = {'CLEAN_BOOT_MARKER': 'clean-boot', 'USB_MODE_FILE': 'usb-mode', 'LOCATION_FILE': 'location',
                'CLOCK_FILE': 'clock', 'RTC_DEVICE': 'rtc', 'STOCK_ROOT_FILE': 'stock-root',
                'VERSION_FILE': 'fpvos-version'}
        subprocess.run(['cc', '-O2', '-Wall', '-Wextra', '-Werror', *[f'-D{k}="{d / v}"' for k, v in defs.items()],
                        '-I' + str(SRC), str(SRC / 'receiver.c'), str(d / 'profile.c'), '-o', str(d / 'receiver')],
                       check=True)
        helper = (BACKEND / 'update-helper').read_text()
        for real, test in (('/usr/sbin/fpvos-update nand', str(d / 'nor')), ('/run/fpvos-update', str(cls.work)),
                           ('/usr/libexec/fpvos-update-verify', str(d / 'verify')), ('/proc/mounts', str(d / 'mounts')),
                           ('/etc/init.d/', str(d / 'init.d') + '/'), ('/sbin/reboot', f'touch {d / "rebooted"}')):
            assert real in helper, real
            helper = helper.replace(real, test)
        (d / 'helper').write_text(helper)
        (d / 'helper').chmod(0o700)
        (d / 'init.d').mkdir()
        # Running from RAM: only virtual filesystems mounted.
        (d / 'mounts').write_text('fpvos-ram / tmpfs rw 0 0\nproc /proc proc rw 0 0\ntmpfs /run tmpfs rw 0 0\n')

    def setUp(self):
        super().setUp()
        (self.work / 'clean').unlink()
        (self.d / 'rebooted').unlink(missing_ok=True)
        self.master, slave = pty.openpty()
        tty.setraw(self.master)
        self.slave = slave
        self.process = subprocess.Popen([str(self.d / 'receiver'), os.ttyname(slave), str(self.work),
                                         str(self.d / 'helper')])
        self.client = CLIENT.Client(self.master, BOARD, timeout=10)

    def tearDown(self):
        self.process.terminate()
        self.process.wait(10)
        os.close(self.master)
        os.close(self.slave)

    def wait_reboot(self):
        deadline = time.monotonic() + 10
        while not (self.d / 'rebooted').exists():
            self.assertLess(time.monotonic(), deadline, 'no reboot requested')
            time.sleep(0.1)

    def test_an_update_from_the_web_flasher(self):
        info = self.client.info()
        self.assertEqual((info['device'], info['hardware']), ('fpvOS updater', 'P1_AIO'))
        self.assertEqual(info['detail'], 'normal mode')
        path, data = bundle(self.d / 'b1')
        # clean answers in place (no restart: fpvOS runs from RAM), then the
        # upload, the install and its status - as the flasher's stages do it.
        result = self.client.verify(path, install=True)
        self.assertEqual((result['state'], result['progress']), (4, 100))
        self.assertEqual(self.client.info()['detail'], 'installed on bank 1; restart to run it')
        self.assert_installed(self.flash(), data, self.images(self.d / 'b1'))
        self.assert_stock_untouched(self.flash())
        self.client.ack(3, b'reboot'.ljust(32, b'\0'))
        self.wait_reboot()

    def test_the_return_to_stock_from_the_web_flasher(self):
        path, data = bundle(self.d / 'b1')
        self.client.verify(path, install=True)
        installed = self.flash()
        # The flasher's stock request (stockReturn 'bank'): acknowledged, then
        # the unit restarts into stock.
        reply = self.client.ack(3, b'stock'.ljust(32, b'\0'))
        self.assertEqual(reply[4:].split(b'\0')[0], b'rebooting into stock firmware')
        self.wait_reboot()
        flash = self.flash()
        self.assertEqual(flash[TAIL:], b'\xff' * TAIL_SIZE)
        self.assertEqual(flash[:TAIL], installed[:TAIL])

    def test_a_flash_filesystem_mounted_refuses_clean_mode(self):
        (self.d / 'mounts').write_text('/dev/root / squashfs ro 0 0\n')
        try:
            with self.assertRaisesRegex(ValueError, 'rejected 0x03'):
                self.client.clean()
        finally:
            (self.d / 'mounts').write_text('fpvos-ram / tmpfs rw 0 0\nproc /proc proc rw 0 0\ntmpfs /run tmpfs rw 0 0\n')
        self.assertEqual(self.flash(), self.stock)


if __name__ == '__main__':
    unittest.main()
