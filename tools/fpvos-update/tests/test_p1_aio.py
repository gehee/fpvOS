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

    def test_a_record_stocks_updater_wrote_gets_a_tail_in_its_form(self):
        """A unit stock's own updater moved back to bank 0 (a tester's,
        2026-12-05): record 0 in the updater's form. fpvOS takes bank 1 there
        too, by the tail mkgptbank.py makes from that record (the Flasher
        Companion's, likewise); updates stay on bank 1, and stock erases the
        tail. Its entries' leftover bytes are the unit's own, like its GUIDs."""
        upd = (BOARD_DIR / 'stock-2.1.2-gpt-primary-updater.bin').read_bytes()
        tailu = (BOARD_DIR / 'tests/gpt-tail-updater.bin').read_bytes()
        f = bytearray(self.stock)
        f[0x90000:0x90000 + len(upd)] = upd
        (self.d / 'flash').write_bytes(f)
        self.stock = bytes(f)
        self.assertEqual(self.nor('preflight'), 0)
        for seed in (b'one', b'two', b'three'):
            path, data = bundle(self.d / seed.decode(), seed=seed, release='2026.12.' + seed.decode())
            self.assertEqual(self.nor('install', path), 0, seed)
            flash = self.flash()
            self.assertEqual(flash[TAIL + 0xe00:], tailu[0xe00:], "the unit's tail, in the updater's form")
            for (name, offset, size), image in zip(BANK1, self.images(self.d / seed.decode())):
                self.assertEqual(flash[offset:offset + len(image)], image, name)
            self.assert_stock_untouched(flash)
            self.assertEqual(self.nor('boot'), 0)
            self.assertEqual((self.d / 'identity').read_text(), hashlib.sha256(data).hexdigest() + '\n')
        self.assertEqual(self.nor('stock'), 0)
        self.assertEqual(self.flash()[TAIL:], b'\xff' * TAIL_SIZE)
        self.assert_stock_untouched(self.flash())
        # Another such unit: its own GUIDs and leftover bytes, CRCs holding.
        other = bytearray(upd)
        other[512 + 56:512 + 72] = b'\x5a' * 16
        for i in range(13):
            other[1024 + i * 128 + 16:1024 + i * 128 + 32] = bytes([i + 1]) * 16
            other[1024 + i * 128 + 124:1024 + i * 128 + 128] = bytes([0xa0 + i]) * 4
        struct.pack_into('<I', other, 512 + 88, zlib.crc32(bytes(other[1024:1024 + 16384])))
        other[512 + 16:512 + 20] = bytes(4)
        struct.pack_into('<I', other, 512 + 16, zlib.crc32(bytes(other[512:512 + 92])))
        (self.d / 'other.bin').write_bytes(other)
        subprocess.run([sys.executable, str(BOARD_DIR / 'mkgptbank.py'), str(self.d / 'other.bin'),
                        str(self.d / 'other-tail.bin')], check=True)
        f = bytearray(self.stock)
        f[0x90000:0x90000 + len(other)] = other
        (self.d / 'flash').write_bytes(f)
        self.stock = bytes(f)
        path, data = bundle(self.d / 'b4', seed=b'four')
        self.assertEqual(self.nor('install', path), 0)
        self.assertEqual(self.flash()[TAIL + 0xe00:], (self.d / 'other-tail.bin').read_bytes()[0xe00:])
        # Its flags not stock's (an entry's active flag cleared, CRCs holding): refused.
        bad = bytearray(other)
        bad[1024 + 7 * 128 + 120] = 0
        struct.pack_into('<I', bad, 512 + 88, zlib.crc32(bytes(bad[1024:1024 + 16384])))
        bad[512 + 16:512 + 20] = bytes(4)
        struct.pack_into('<I', bad, 512 + 16, zlib.crc32(bytes(bad[512:512 + 92])))
        f = bytearray(self.stock)
        f[0x90000:0x90000 + len(bad)] = bad
        f[TAIL:] = b'\xff' * TAIL_SIZE
        (self.d / 'flash').write_bytes(f)
        self.assertEqual(self.nor('preflight'), 1)
        self.assertEqual(self.nor('install', path), 1)
        self.assertEqual(self.flash(), bytes(f))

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

    def test_the_loader_restart_needs_no_flash(self):
        self.assertEqual(self.nor('loader'), 0)
        self.assertTrue((self.work / 'restarted-into-loader').exists())
        self.assertEqual(self.flash(), self.stock)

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

    def test_the_next_update_goes_to_the_same_bank(self):
        """An update over an installed fpvOS: written to bank 1 again, its
        own hash reported, stock's bank 0 and record 0 untouched throughout."""
        if isinstance(self, Bank1Unit):
            self.skipTest('the bank-1 unit has its own')
        for seed, release in ((b'one', '2026.12.test'), (b'two', '2026.12.test2'), (b'three', '2027.01.test')):
            with self.subTest(release):
                path, data = bundle(self.d / release, seed=seed, release=release)
                result = self.client.verify(path, install=True)
                self.assertEqual((result['state'], result['progress']), (4, 100))
                self.assertEqual(self.client.info()['detail'], 'installed on bank 1; restart to run it')
                self.assert_installed(self.flash(), data, self.images(self.d / release))
                self.assert_stock_untouched(self.flash())
                self.assertEqual(self.nor('boot'), 0)
                self.assertEqual((self.d / 'identity').read_text(), hashlib.sha256(data).hexdigest() + '\n')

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

    def test_the_usb_loader_restart_writes_nothing(self):
        """The flasher's loader request: acknowledged, then the board's
        helper restarts into the USB loader (here a mark), with the flash
        as it was."""
        path, data = bundle(self.d / 'b1')
        self.client.verify(path, install=True)
        installed = self.flash()
        mark = self.work / 'restarted-into-loader'
        mark.unlink(missing_ok=True)
        reply = self.client.ack(3, b'loader'.ljust(32, b'\0'))
        self.assertEqual(reply[4:].split(b'\0')[0], b'rebooting into the USB loader')
        deadline = time.monotonic() + 10
        while not mark.exists():
            self.assertLess(time.monotonic(), deadline, 'no restart into the loader')
            time.sleep(0.1)
        self.assertEqual(self.flash(), installed)
        # a request with anything after its name is refused
        with self.assertRaisesRegex(ValueError, 'rejected'):
            self.client.ack(3, b'loader\0x'.ljust(32, b'\0'))

    def test_a_flash_filesystem_mounted_refuses_clean_mode(self):
        (self.d / 'mounts').write_text('/dev/root / squashfs ro 0 0\n')
        try:
            with self.assertRaisesRegex(ValueError, 'rejected 0x03'):
                self.client.clean()
        finally:
            (self.d / 'mounts').write_text('fpvos-ram / tmpfs rw 0 0\nproc /proc proc rw 0 0\ntmpfs /run tmpfs rw 0 0\n')
        self.assertEqual(self.flash(), self.stock)


# ---- a unit whose stock runs from bank 1 ---------------------------------------
HEAD, HEAD_SIZE, RECORD0_SIZE = 0x90000, 0x5000, 0x4400
ABOVE = 0x1000000
BANK0 = [PARTS[12], PARTS[14], PARTS[16]]


def spl_choice(flash):
    """What stock 2.1.2's SPL boots from (read from it): each record valid by
    its signature, header CRC, own LBA (1; the backup's last usable + 0x21)
    and entries CRC; of two, the higher generation, record 0 on a tie.
    (record number, the active entries' names), or None."""
    r0 = flash[HEAD:HEAD + RECORD0_SIZE]
    r1 = bytes(512) + flash[-512:] + flash[-0x4200:-512]

    def valid(r, backup):
        h = r[512:604]
        check = bytearray(h)
        check[16:20] = bytes(4)
        my, last = struct.unpack_from('<Q', h, 24)[0], struct.unpack_from('<Q', h, 48)[0]
        n, size = struct.unpack_from('<II', h, 80)
        return (h[:8] == b'EFI PART' and zlib.crc32(check) == struct.unpack_from('<I', h, 16)[0] and
                my == (last + 0x21 if backup else 1) and n * size == 0x4000 and
                zlib.crc32(r[1024:1024 + 0x4000]) == struct.unpack_from('<I', h, 88)[0])

    def gen(r):
        return struct.unpack_from('<I', r, 532)[0]

    v0, v1 = valid(r0, False), valid(r1, True)
    if not v0 and not v1:
        return None
    n = 0 if v0 and (not v1 or gen(r0) >= gen(r1)) else 1
    r = (r0, r1)[n]
    names = set()
    for i in range(128):
        e = r[1024 + i * 128:][:128]
        if any(e[:16]) and struct.unpack_from('<Q', e, 48)[0] >> 47 & 1:
            names.add(e[56:].decode('utf-16-le', 'replace').split('\0')[0])
    return n, names


STOCK_ON_1 = {'vendor', 'factory', 'usr_data', 'env1', 'uboot1', 'kernel1', 'dtb1', 'userapp1'}
FPVOS_ON_0 = {'vendor', 'factory', 'usr_data', 'env1', 'uboot1', 'kernel0', 'dtb0', 'userapp0'}


class Bank1Unit:
    """Stock 2.1.2 on bank 1, selected by the tail's record 1 (a tester's
    unit); record 0 erased; an older stock on bank 0, its root reaching past
    16 MiB. fpvOS must take bank 0 and record 0, and write nothing else:
    not stock's bank 1, not the tail, and nothing at or above 16 MiB."""
    # Its record 1 in the form stock's updater writes, and the head made from it.
    stock1_file = BOARD_DIR / 'stock-2.1.2-gpt-backup-bank1.bin'
    stock1 = stock1_file.read_bytes()
    head_record = (BOARD_DIR / 'tests/gpt-head-bank1.bin').read_bytes()
    leftovers = True      # each entry's last 4 bytes are the unit's own

    def setUp(self):
        super().setUp()
        flash = bytearray(b'\xff' * FLASH)
        for i, (offset, size) in enumerate([(0, 0x90000), (0xa0000, 0x160000), (0x200000, 0x1c0000)]):
            flash[offset:offset + size] = bytes([0x11 * (i + 1)]) * size
        flash[TAIL:] = self.stock1
        for (_, offset, size), magic, fill in zip(BANK1, (b'OTRA', b'\xd0\x0d\xfe\xed', b'hsqs'), (0x21, 0x22, 0x23)):
            flash[offset:offset + size // 2] = bytes([fill]) * (size // 2)
            flash[offset:offset + 4] = magic
        for (_, offset, size), magic, fill in zip(BANK0, (b'OTRA', b'\xd0\x0d\xfe\xed', b'hsqs'), (0x31, 0x32, 0x33)):
            n = size - 0x100000 if size > 0x100000 else size // 2      # the root: 7 MiB, past 16 MiB
            flash[offset:offset + n] = bytes([fill]) * n
            flash[offset:offset + 4] = magic
        assert BANK0[2][1] + BANK0[2][2] - 0x100000 > ABOVE
        (self.d / 'flash').write_bytes(flash)
        self.stock = bytes(flash)
        self.assertEqual(spl_choice(self.stock), (1, STOCK_ON_1))

    def assert_stock_untouched(self, flash):
        """Everything but bank 0 below 16 MiB and the head is as it was."""
        keep = bytearray(flash)
        for _, offset, size in BANK0:
            end = min(offset + size, ABOVE)
            keep[offset:end] = self.stock[offset:end]
        keep[HEAD:HEAD + HEAD_SIZE] = self.stock[HEAD:HEAD + HEAD_SIZE]
        self.assertTrue(keep == self.stock, 'something outside bank 0 below 16 MiB and the head was written')

    def assert_installed(self, flash, data, images, record=None):
        record = record or self.head_record
        for (name, offset, size), image in zip(BANK0, images):
            self.assertEqual(flash[offset:offset + len(image)], image, name)
            pad = -len(image) % SECTOR
            self.assertEqual(flash[offset + len(image):offset + len(image) + pad], b'\xff' * pad)
        head = flash[HEAD:HEAD + HEAD_SIZE]
        self.assertEqual(head[:RECORD0_SIZE], record[:RECORD0_SIZE], 'record 0 selecting bank 0')
        stamp = b'FPVOSHA1' + hashlib.sha256(data).hexdigest().encode()
        self.assertEqual(head[RECORD0_SIZE:RECORD0_SIZE + 72], stamp)
        self.assertEqual(struct.unpack_from('<I', head, RECORD0_SIZE + 72)[0], zlib.crc32(stamp))
        self.assertEqual(head[RECORD0_SIZE + 76:], b'\xff' * (HEAD_SIZE - RECORD0_SIZE - 76))
        self.assertEqual(spl_choice(flash), (0, FPVOS_ON_0), 'the SPL boots bank 0 by record 0')

    def assert_stock_selected(self, flash):
        self.assertEqual(flash[HEAD:HEAD + HEAD_SIZE], b'\xff' * HEAD_SIZE)
        self.assertEqual(spl_choice(flash), (1, STOCK_ON_1))


class NorBank1(Bank1Unit, Base):
    """The NOR tool alone, on such a unit."""

    def test_the_fixture_is_what_mkgptbank_makes(self):
        subprocess.run([sys.executable, str(BOARD_DIR / 'mkgptbank.py'), '--from-backup',
                        str(self.stock1_file), str(self.d / 'head.bin')], check=True)
        self.assertEqual((self.d / 'head.bin').read_bytes(), self.head_record)

    def test_preflight_knows_the_unit_and_its_stock_bank(self):
        self.assertEqual(self.nor('preflight'), 0)
        for name, offset in (('the tail', TAIL + 0xe00 + 40), ('kernel1', 0x760000), ('userapp1', 0x13b0000),
                             ('something in the head', HEAD + 0x2000)):
            with self.subTest(name):
                f = bytearray(self.stock)
                f[offset] ^= 1
                (self.d / 'flash').write_bytes(f)
                self.assertEqual(self.nor('preflight'), 1)

    def test_install_writes_bank_zero_then_selects_it_with_its_hash(self):
        path, data = bundle(self.d / 'b1')
        self.assertEqual(self.nor('install', path), 0)
        flash = self.flash()
        self.assert_installed(flash, data, self.images(self.d / 'b1'))
        self.assert_stock_untouched(flash)
        self.assertEqual(self.status(), '100 4 installed on bank 0; restart to run it')
        self.assertEqual(self.nor('preflight'), 0)
        self.assertEqual(self.nor('boot'), 0)
        self.assertEqual((self.d / 'identity').read_text(), hashlib.sha256(data).hexdigest() + '\n')
        path2, data2 = bundle(self.d / 'b2', seed=b'two', release='2026.12.test2')
        self.assertEqual(self.nor('install', path2), 0)
        flash = self.flash()
        self.assert_installed(flash, data2, self.images(self.d / 'b2'))
        self.assert_stock_untouched(flash)

    def test_a_driver_that_cuts_addresses_has_nothing_to_cut(self):
        """Nothing is erased or written at or above 16 MiB on such a unit, so
        a driver that dropped an address's top byte changes nothing."""
        path, data = bundle(self.d / 'b1')
        self.assertEqual(self.nor('install', path, env={'AIO_WRAP': '1'}), 0)
        flash = self.flash()
        self.assert_installed(flash, data, self.images(self.d / 'b1'))
        self.assert_stock_untouched(flash)
        self.assertEqual(self.nor('stock', env={'AIO_WRAP': '1'}), 0)
        self.assert_stock_selected(self.flash())

    def test_a_root_that_would_reach_past_16_mib_is_refused_before_anything(self):
        big = b'hsqs' + bytes(ABOVE - 0xb80000)        # one sector past 16 MiB in userapp0
        path, _ = bundle(self.d / 'big', root=big)
        self.assertEqual(self.nor('install', path), 1)
        self.assertEqual(self.flash(), self.stock)
        self.assertEqual(self.status(), '0 -1 install failed; nothing was changed')
        fits = b'hsqs' + bytes(ABOVE - 0xb80000 - 4)   # ends exactly at 16 MiB
        path, data = bundle(self.d / 'fits', root=fits)
        self.assertEqual(self.nor('install', path), 0)
        self.assert_stock_untouched(self.flash())

    def test_another_units_record_gets_its_own_head(self):
        """Another such unit: its own GUIDs and entry leftovers. Its record 0
        is byte for byte what mkgptbank.py --from-backup makes from its tail."""
        tail = bytearray(self.stock1)
        tail[0x4e00 + 56:0x4e00 + 72] = hashlib.md5(b'disk').digest()
        for i in range(13):
            tail[0xe00 + i * 128 + 16:0xe00 + i * 128 + 32] = hashlib.md5(b'part%d' % i).digest()
            if self.leftovers:
                tail[0xe00 + i * 128 + 124:0xe00 + i * 128 + 128] = hashlib.md5(b'left%d' % i).digest()[:4]
        struct.pack_into('<I', tail, 0x4e00 + 88, zlib.crc32(bytes(tail[0xe00:0x4e00])))
        tail[0x4e10:0x4e14] = bytes(4)
        struct.pack_into('<I', tail, 0x4e10, zlib.crc32(bytes(tail[0x4e00:0x4e5c])))
        (self.d / 'tail2.bin').write_bytes(tail)
        subprocess.run([sys.executable, str(BOARD_DIR / 'mkgptbank.py'), '--from-backup', str(self.d / 'tail2.bin'),
                        str(self.d / 'head2.bin')], check=True)
        head2 = (self.d / 'head2.bin').read_bytes()
        self.assertNotEqual(head2, self.head_record)
        f = bytearray(self.stock)
        f[TAIL:] = tail
        (self.d / 'flash').write_bytes(f)
        self.stock = bytes(f)
        path, data = bundle(self.d / 'b1')
        self.assertEqual(self.nor('install', path), 0)
        flash = self.flash()
        self.assert_installed(flash, data, self.images(self.d / 'b1'), record=head2)
        self.assert_stock_untouched(flash)
        self.assertEqual(self.nor('boot'), 0)
        self.assertEqual((self.d / 'identity').read_text(), hashlib.sha256(data).hexdigest() + '\n')
        self.assertEqual(self.nor('stock'), 0)
        self.assert_stock_selected(self.flash())

    def test_a_tail_its_crcs_do_not_cover_or_of_another_layout_is_refused(self):
        def crcs(t):
            struct.pack_into('<I', t, 0x4e00 + 88, zlib.crc32(bytes(t[0xe00:0x4e00])))
            t[0x4e10:0x4e14] = bytes(4)
            struct.pack_into('<I', t, 0x4e10, zlib.crc32(bytes(t[0x4e00:0x4e5c])))
        cases = {}
        for name, offset in (('a GUID alone', 0xe00 + 16), ('the header CRC', 0x4e00 + 16), ('the entries CRC', 0x4e00 + 88)):
            t = bytearray(self.stock1)
            t[offset] ^= 0x55
            cases[name] = t
        others = [] if self.leftovers else [('an entry\'s leftover bytes', 0xe00 + 124, 0x55),
                                            ('0xff after the header', 0x4e00 + 92, 0xff)]
        for name, offset, value in (('uboot0 active', 0xe00 + 5 * 128 + 53, 0x80), ('generation 2', 0x4e00 + 20, 2),
                                    ('kernel1 elsewhere', 0xe00 + 8 * 128 + 32, 0x81), ('a flag', 0xe00 + 120, self.stock1[0xe00 + 120] ^ 1),
                                    ('something before the record', 0x100, 0), *others):
            t = bytearray(self.stock1)
            t[offset] = value
            crcs(t)
            cases[name] = t
        path, _ = bundle(self.d / 'b1')
        for name, t in cases.items():
            with self.subTest(name):
                f = bytearray(self.stock)
                f[TAIL:] = t
                (self.d / 'flash').write_bytes(f)
                self.assertEqual(self.nor('preflight'), 1)
                self.assertEqual(self.nor('install', path), 1)
                self.assertEqual(self.nor('stock'), 1)
                self.assertEqual(self.flash(), bytes(f))

    def test_stock_erases_the_head_and_nothing_else(self):
        path, data = bundle(self.d / 'b1')
        self.assertEqual(self.nor('install', path), 0)
        installed = self.flash()
        self.assertEqual(self.nor('stock'), 0)
        flash = self.flash()
        self.assert_stock_selected(flash)
        self.assertEqual(flash[:HEAD] + flash[HEAD + HEAD_SIZE:], installed[:HEAD] + installed[HEAD + HEAD_SIZE:],
                         'bank 0 is kept, unselected')
        self.assertEqual(self.nor('stock'), 0, 'already stock: nothing to do')
        self.assertEqual(self.nor('boot'), 0)
        self.assertFalse((self.d / 'identity').exists())

    def test_a_power_cut_while_bank_zero_is_written_leaves_stock_selected(self):
        path, data = bundle(self.d / 'b1')
        self.assertEqual(self.nor('install', path), 0)
        for cut in (0x3c0000 + 0x1000, 0xb00000, 0xb80000 + 0x1000):
            with self.subTest(cut=hex(cut)):
                path2, _ = bundle(self.d / 'b2', seed=b'two')
                self.assertEqual(self.nor('install', path2, env={'AIO_FAIL_AT': str(cut)}), 1)
                flash = self.flash()
                self.assert_stock_selected(flash)
                self.assert_stock_untouched(flash)
                self.assertEqual(self.status(), '0 -1 install failed; stock selected: install again')
                self.assertEqual(self.nor('install', path2), 0)

    def test_a_power_cut_as_the_record_is_written_leaves_it_erased(self):
        path, data = bundle(self.d / 'b1')
        self.assertEqual(self.nor('install', path, env={'AIO_FAIL_TAIL': '1'}), 1)
        flash = self.flash()
        self.assert_stock_selected(flash)
        self.assert_stock_untouched(flash)
        self.assertEqual(self.status(), '0 -1 install failed at the boot record: install again')

    def test_a_record_without_its_header_is_no_record(self):
        """Record 0's header is in the head's first sector, erased first and
        written last. Without it, whatever else is there, the SPL boots
        stock, and what is left is known for fpvOS's own and cleared."""
        path, data = bundle(self.d / 'b1')
        self.assertEqual(self.nor('install', path), 0)
        installed = self.flash()
        self.assertEqual(self.nor('stock', env={'AIO_TAIL_CUT': '1'}), 1)
        flash = self.flash()
        self.assertEqual(flash[HEAD:HEAD + SECTOR], b'\xff' * SECTOR, 'no header')
        self.assertEqual(flash[HEAD + SECTOR:], installed[HEAD + SECTOR:], 'the rest as it was')
        self.assertEqual(spl_choice(flash), (1, STOCK_ON_1))
        self.assertEqual(self.nor('preflight'), 0)
        self.assertEqual(self.nor('boot'), 0)
        self.assertFalse((self.d / 'identity').exists())
        self.assertEqual(self.nor('stock'), 0)
        self.assert_stock_selected(self.flash())
        # as a cut write leaves it: everything but the first 1024 bytes
        flash = bytearray(installed)
        flash[HEAD:HEAD + 1024] = b'\xff' * 1024
        (self.d / 'flash').write_bytes(flash)
        self.assertEqual(spl_choice(bytes(flash)), (1, STOCK_ON_1))
        self.assertEqual(self.nor('preflight'), 0)
        self.assertEqual(self.nor('install', path), 0)
        self.assert_installed(self.flash(), data, self.images(self.d / 'b1'))
        # anything else there is not ours, and is left alone
        flash = bytearray(installed)
        flash[HEAD + 0x2000] ^= 0x01
        (self.d / 'flash').write_bytes(flash)
        self.assertEqual(self.nor('stock'), 1)
        self.assertEqual(self.flash(), bytes(flash))

    def test_both_records_stock_is_no_unit_to_write(self):
        """Record 0 a bank-0 unit's and the tail a bank-1 unit's: the tail is
        then not fpvOS's, and nothing is written."""
        f = bytearray(self.stock)
        f[HEAD:HEAD + len(RECORD0)] = RECORD0
        f[0x3c0000:0x3c0004] = b'OTRA'
        (self.d / 'flash').write_bytes(f)
        path, _ = bundle(self.d / 'b1')
        for cmd in (('preflight',), ('install', path), ('stock',)):
            self.assertEqual(self.nor(*cmd), 1)
        self.assertEqual(self.flash(), bytes(f))


class FlasherExchangeBank1(Bank1Unit, FlasherExchange):
    """The web flasher's exchange with such a unit."""

    def test_the_next_update_goes_to_the_same_bank(self):
        """An update over an installed fpvOS: written to bank 0 again, its
        own hash reported, stock's bank 1 and record untouched throughout."""
        for seed, release in ((b'one', '2026.12.test'), (b'two', '2026.12.test2'), (b'three', '2027.01.test')):
            with self.subTest(release):
                path, data = bundle(self.d / release, seed=seed, release=release)
                result = self.client.verify(path, install=True)
                self.assertEqual((result['state'], result['progress']), (4, 100))
                self.assertEqual(self.client.info()['detail'], 'installed on bank 0; restart to run it')
                self.assert_installed(self.flash(), data, self.images(self.d / release))
                self.assert_stock_untouched(self.flash())
                self.assertEqual(self.nor('boot'), 0)
                self.assertEqual((self.d / 'identity').read_text(), hashlib.sha256(data).hexdigest() + '\n')

    def test_an_update_from_the_web_flasher(self):
        path, data = bundle(self.d / 'b1')
        result = self.client.verify(path, install=True)
        self.assertEqual((result['state'], result['progress']), (4, 100))
        self.assertEqual(self.client.info()['detail'], 'installed on bank 0; restart to run it')
        self.assert_installed(self.flash(), data, self.images(self.d / 'b1'))
        self.assert_stock_untouched(self.flash())
        self.client.ack(3, b'reboot'.ljust(32, b'\0'))
        self.wait_reboot()

    def test_the_return_to_stock_from_the_web_flasher(self):
        path, data = bundle(self.d / 'b1')
        self.client.verify(path, install=True)
        installed = self.flash()
        reply = self.client.ack(3, b'stock'.ljust(32, b'\0'))
        self.assertEqual(reply[4:].split(b'\0')[0], b'rebooting into stock firmware')
        self.wait_reboot()
        flash = self.flash()
        self.assert_stock_selected(flash)
        self.assertEqual(flash[:HEAD] + flash[HEAD + HEAD_SIZE:], installed[:HEAD] + installed[HEAD + HEAD_SIZE:])


# ---- and by a record 1 in the factory's form ------------------------------------
class FactoryForm:
    """The same, for a unit whose record 1 is in the factory's form (a
    tester's, 2026-12-22): the factory's record 0 with every active bit on
    bank 1, in a backup record's place."""
    stock1_file = BOARD_DIR / 'stock-2.1.2-gpt-backup-bank1-factory.bin'
    stock1 = stock1_file.read_bytes()
    head_record = (BOARD_DIR / 'tests/gpt-head-bank1-factory.bin').read_bytes()
    leftovers = False


class NorBank1Factory(FactoryForm, NorBank1):
    """The NOR tool alone, on such a unit."""

    def test_its_records_are_the_factorys_but_for_the_bank(self):
        """Record 1 is the factory's record 0 with bank 1 active; the record
        0 fpvOS makes differs from the factory's in its generation, and in
        env1 and uboot1 left active, alone (GUIDs and CRCs aside)."""
        def plain(header, entries):
            header, entries = bytearray(header), bytearray(entries)
            for at, n in ((16, 4), (56, 16), (88, 4)):
                header[at:at + n] = bytes(n)
            for i in range(13):
                entries[i * 128 + 16:i * 128 + 32] = bytes(16)
            return header, entries
        h0, e0 = plain(RECORD0[512:1024], RECORD0[1024:])
        h1, e1 = plain(self.stock1[0x4e00:], self.stock1[0xe00:0x4e00])
        hh, eh = plain(self.head_record[512:1024], self.head_record[1024:RECORD0_SIZE])
        self.assertEqual(self.head_record[:512], RECORD0[:512], 'the protective MBR')
        self.assertEqual([i for i in range(512) if hh[i] != h0[i]], [20])
        moved = [i * 128 + 53 for i in range(3, 13)]
        self.assertEqual([i for i in range(len(e0)) if e1[i] != e0[i]], moved)
        self.assertEqual([i for i in range(len(e0)) if eh[i] != e0[i]], moved[:4])
        self.assertEqual(h1[20:24], h0[20:24], 'generation 1')
        self.assertEqual(h1[40:56], h0[40:56], 'the usable LBAs')


class FlasherExchangeBank1Factory(FactoryForm, FlasherExchangeBank1):
    """The web flasher's exchange with such a unit."""


if __name__ == '__main__':
    unittest.main()
