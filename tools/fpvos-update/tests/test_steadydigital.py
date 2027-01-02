# SPDX-License-Identifier: GPL-2.0-or-later
"""SteadyDigital install: which bank it writes, what is checked before that bank is
touched, and the order after; a boot reads the root of the bank SPL booted."""
from pathlib import Path
import hashlib
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from test_update import ROOT, SRC
from test_p1 import TARGETS, REFUSALS, STOCK_BANKS, every_scenario, booted_stock, stock_banks, written_to

sys.path.insert(0, str(ROOT / 'tools/fpvos-update'))
import package  # noqa: E402

BACKEND = ROOT / 'br-external/package/fpvos-update/backends/skyzone-steadydigital'
# The simulator's board: the real names and limits, board id 0.
BOARD = {'board_id': 0, 'names': ['kernel.img', 'skyzone-steadydigital.dtb', 'rootfs.squashfs'],
         'limits': [6291456, 61440, 25165824], 'counts': [3, 0], 'bundle_limits': [33554432, 512]}


def squashfs(size=8192):
    root = bytearray(size)
    root[:4] = b'hsqs'
    struct.pack_into('<IIHHHHHH', root, 12, 131072, 0, 1, 17, 0, 1, 4, 0)
    struct.pack_into('<Q', root, 40, size - 100)
    return bytes(root)


def bundle(directory, dtb=b'D' * 300, root=None):
    images = directory / 'images'
    images.mkdir()
    (images / 'kernel.img').write_bytes(bytes(range(256)) * 40)
    (images / 'skyzone-steadydigital.dtb').write_bytes(dtb)
    (images / 'rootfs.squashfs').write_bytes(root or squashfs())
    return package.build(images, BOARD)


class SteadyDigitalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(); cls.build = Path(cls.temp.name)
        common = ['cc', '-O2', '-Wall', '-Wextra', '-Werror', '-ffunction-sections', '-fdata-sections',
                  '-I' + str(SRC), '-I' + str(BACKEND), '-DP1_WORK="work"', '-DP1_ROOT="work/root"']
        renames = ['p1_preflight', 'p1_stock', 'p1_state_mount', 'p1_state_unmount', 'p1_bundle_read',
                   'p1_bundle_write', 'p1_bundle_present', 'p1_active_bank', 'p1_mtd',
                   'p1_bundle_open', 'p1_root_attach']
        subprocess.run(common + ['-D' + s + '=unused_' + s for s in renames] +
                       ['-c', str(BACKEND / 'storage.c'), '-o', str(cls.build / 'storage.o')], check=True)
        subprocess.run(common + [str(Path(__file__).with_name('sd_transaction_sim.c')), str(cls.build / 'storage.o'),
                                 str(SRC / 'bootstrap-common.c'), '-Wl,--gc-sections', '-Wl,--wrap=execlp',
                                 '-Wl,--wrap=lstat', '-o', str(cls.build / 'transaction')], check=True)

    @classmethod
    def tearDownClass(cls): cls.temp.cleanup()

    def transaction(self, mode, prepare=None, banks='r1sf'):
        """MODE: an install fault, "boot..." or "stock". BANKS: what runs, the
        booted bank, then what bank 0 and bank 1 hold (sd_transaction_sim.c)."""
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup); d = Path(temp.name)
        (d / 'work/state').mkdir(parents=True, mode=0o700)
        for bank in (0, 1): (d / f'volume{bank}').write_bytes(b'previous volume %d' % bank)
        (d / 'upload').write_bytes(b'v' * 600)
        if prepare:
            prepare(d)
        r = subprocess.run([str(self.build / 'transaction'), mode, banks], cwd=d, capture_output=True)
        events = (d / 'events').read_text().splitlines() if (d / 'events').exists() else []
        return d, r, events

    def test_both_banks_are_checked_before_anything_is_selected_or_written(self):
        d, r, events = self.transaction('ok')
        self.assertEqual(r.returncode, 0, r.stderr)
        order = ['verify', 'active-bank', 'bundle-present', 'bundle-present', 'select-stock', 'kernel', 'dtb',
                 'write', 'readback', 'activate']
        self.assertEqual([e for e in events if e in order], order)
        self.assertEqual((d / 'volume1').read_bytes(), b'v' * 600)

    # Scenario -> the bank written, as for the P1 (test_p1.py).
    TARGETS = TARGETS

    def test_the_target_bank_is_chosen_from_what_each_bank_holds(self):
        for banks, target in self.TARGETS.items():
            with self.subTest(banks=banks):
                d, r, events = self.transaction('ok', banks=banks)
                self.assertEqual(r.returncode, 0, r.stderr)
                for written in ('kernel', 'dtb', 'write', 'readback', 'activate'):
                    self.assertIn(f'{written}@{target}', events)
                self.assertIn(f'select-stock@{1 - target}', events)
                self.assertEqual((d / f'volume{target}').read_bytes(), b'v' * 600)
                self.assertEqual((d / f'volume{1 - target}').read_bytes(), b'previous volume %d' % (1 - target))

    def test_booted_stock_is_never_written(self):
        for banks, target in self.TARGETS.items():
            if not booted_stock(banks):
                continue
            with self.subTest(banks=banks):
                d, r, events = self.transaction('ok', banks=banks)
                self.assertNotEqual(target, int(banks[1]))
                self.assertFalse(written_to(events, int(banks[1])))

    def test_refusals_change_nothing(self):
        for (fault, banks), said in {**REFUSALS, ('gpt', 'r1sf'): b''}.items():
            with self.subTest(fault=fault, banks=banks):
                d, r, events = self.transaction(fault, banks=banks)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(said, r.stderr)
                for touched in ('mount', 'select-stock', 'kernel', 'dtb', 'write', 'activate'):
                    self.assertNotIn(touched, events)
                for bank in (0, 1):
                    self.assertEqual((d / f'volume{bank}').read_bytes(), b'previous volume %d' % bank)

    def test_a_booted_fpvos_whose_root_is_in_use_never_takes_the_stock_bank(self):
        # Normal mode holds the booted bank's bundle as the running root
        # (ubiblock); a recovery after a root that did not mount can too.
        for banks in ('r0us', 'r1su', 'r0ds', 'r1sd'):
            with self.subTest(banks=banks):
                d, r, events = self.transaction('ok', banks=banks)
                stock = 1 - int(banks[1])
                self.assertFalse(written_to(events, stock))
                self.assertEqual((d / f'volume{stock}').read_bytes(), b'previous volume %d' % stock)

    def test_every_case_keeps_a_stock_bank(self):
        for banks in every_scenario():
            with self.subTest(banks=banks):
                d, r, events = self.transaction('ok', banks=banks)
                if r.returncode:
                    for touched in ('mount', 'select-stock', 'kernel', 'dtb', 'write', 'activate'):
                        self.assertNotIn(touched, events)
                    continue
                target = [b for b in (0, 1) if f'write@{b}' in events]
                self.assertEqual(len(target), 1)
                if stock_banks(banks):
                    self.assertIn(1 - target[0], stock_banks(banks))

    def test_stock_selects_the_bank_that_holds_stock(self):
        # 'r0us'/'r1su': normal mode, the root held from the booted bank's
        # volume, the one place the Flasher offers "Switch to stock".
        for banks, expected in STOCK_BANKS.items():
            with self.subTest(banks=banks):
                d, r, events = self.transaction('stock', banks=banks)
                if expected is None:
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn(b'no stock bank', r.stderr)
                else:
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertEqual(r.stdout.strip(), b'stock bank %d' % expected)

    def test_stock_never_selects_a_bank_without_stock(self):
        for banks in every_scenario():
            with self.subTest(banks=banks):
                d, r, events = self.transaction('stock', banks=banks)
                if r.returncode == 0:
                    self.assertIn(int(r.stdout.split()[-1]), stock_banks(banks))

    def test_an_install_records_the_bundle_it_wrote(self):
        d, r, events = self.transaction('ok')
        self.assertEqual(r.returncode, 0, r.stderr)
        upload = b'v' * 600
        crc = struct.unpack_from('<I', upload, 508)[0]
        self.assertEqual((d / 'work/state/fpvos-installed').read_text(),
                         f'{hashlib.sha256(upload).hexdigest()} {crc:08x}\n')
        self.assertLess(events.index('readback'), events.index('activate'))
        self.assertNotIn('gzip', events)

    def installed(self, data, record=True, crc_delta=0, bank=1):
        def prepare(d):
            (d / f'volume{bank}').write_bytes(data)
            if record:
                crc = (struct.unpack_from('<I', data, 508)[0] + crc_delta) & 0xffffffff
                (d / 'work/state/fpvos-installed').write_text(f'{hashlib.sha256(data).hexdigest()} {crc:08x}\n')
        return prepare

    def test_a_boot_mounts_the_installed_root_where_it_lies(self):
        with tempfile.TemporaryDirectory() as temp:
            data = bundle(Path(temp))
        d, r, events = self.transaction('boot', self.installed(data))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([e for e in events if e.startswith('compare') and '@' not in e], ['compare-kernel', 'compare-dtb'])
        self.assertNotIn('readback', events)
        self.assertNotIn('verify', events)
        offset = 512 + 10240 + 300
        self.assertEqual((d / 'attached').read_text(), f'{offset} 8192\n')
        self.assertEqual(os.readlink(d / 'work/root/rootfs.squashfs'), '/dev/loop7')
        self.assertEqual((d / 'work/root/installed-sha256').read_text(), hashlib.sha256(data).hexdigest() + '\n')
        self.assertFalse((d / 'work/root/kernel-head').exists())

    def test_a_boot_reads_the_root_and_checks_the_kernel_of_the_booted_bank(self):
        for bank in (0, 1):
            with self.subTest(bank=bank):
                with tempfile.TemporaryDirectory() as temp:
                    data = bundle(Path(temp))
                banks = 'r0fs' if bank == 0 else 'r1sf'
                d, r, events = self.transaction('boot', self.installed(data, bank=bank), banks=banks)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn(f'open@{bank}', events)
                self.assertEqual([e for e in events if e.startswith('compare') and '@' in e],
                                 [f'compare-kernel@{bank}', f'compare-dtb@{bank}'])

    def test_a_boot_refuses_anything_but_the_installed_bundle(self):
        with tempfile.TemporaryDirectory() as temp:
            good = bundle(Path(temp))
        with tempfile.TemporaryDirectory() as temp:
            bad_root = bundle(Path(temp), root=b'x' * 8192)
        torn_dtb = bytearray(good); torn_dtb[512 + 10240] ^= 1
        torn_header = bytearray(good); torn_header[100] ^= 1
        cases = {'no record': self.installed(good, record=False),
                 'another bundle': self.installed(good, crc_delta=1),
                 'header': self.installed(bytes(torn_header)),
                 'dtb': self.installed(bytes(torn_dtb)),
                 'root': self.installed(bad_root)}
        for name, prepare in cases.items():
            with self.subTest(case=name):
                d, r, events = self.transaction('boot', prepare)
                self.assertEqual(r.returncode, 1, r.stderr)
                self.assertNotIn('attach', events)
                self.assertFalse((d / 'work/root/installed-sha256').exists())
        # The volume is larger than the bundle, as on UBI; one too small fails.
        d, r, events = self.transaction('boot-small', self.installed(good[:-1]))
        self.assertEqual(r.returncode, 1)
        self.assertNotIn('attach', events)
        d, r, events = self.transaction('boot-attach', self.installed(good))
        self.assertEqual(r.returncode, 1)
        self.assertFalse((d / 'work/root/rootfs.squashfs').exists())

    def test_a_clean_request_wins_over_the_installed_root(self):
        def prepare(d):
            self.installed(bundle(d))(d)
            (d / 'work/state/fpvos-update-clean').write_text('1\n')
        d, r, events = self.transaction('boot', prepare)
        self.assertEqual(r.returncode, 10, r.stderr)
        self.assertNotIn('open', events)
        self.assertFalse((d / 'work/state/fpvos-update-clean').exists())

    def test_faults_after_the_checks_never_select_the_target(self):
        for fault in ('verify', 'select-stock', 'kernel', 'dtb', 'write', 'readback', 'corrupt'):
            for banks in ('r1sf', 's0ss'):
                target = self.TARGETS[banks]
                with self.subTest(fault=fault, banks=banks):
                    d, r, events = self.transaction(fault, banks=banks)
                    self.assertNotEqual(r.returncode, 0)
                    self.assertNotIn('activate', events)
                    self.assertEqual((d / f'volume{1 - target}').read_bytes(), b'previous volume %d' % (1 - target))
                    if fault in ('verify', 'select-stock', 'kernel', 'dtb'):
                        self.assertNotIn('write', events)
                        self.assertEqual((d / f'volume{target}').read_bytes(), b'previous volume %d' % target)


# The stock table (layout.h): the pairs env..userapp at entries 2..11, bank A
# (suffix 0) even.
SD_PARTS = [('vendor', 0x180000, 0x80000), ('factory', 0x200000, 0x600000),
            ('env0', 0x800000, 0x60000), ('env1', 0x860000, 0x60000),
            ('uboot0', 0x8c0000, 0xc0000), ('uboot1', 0x980000, 0xc0000),
            ('kernel0', 0xa40000, 0x600000), ('kernel1', 0x1040000, 0x600000),
            ('dtb0', 0x1640000, 0x60000), ('dtb1', 0x16a0000, 0x60000),
            ('userapp0', 0x1700000, 0x2d00000), ('userapp1', 0x4400000, 0x2d00000),
            ('usr_data', 0x7100000, 0x600000), ('usr_log', 0x7700000, 0x600000)]
SD_GPT_BYTES = 0x4800
ATTRIBUTE = lambda i: 1024 + 128 * i + 48


def sd_record(bank=0):
    """One stock record as a unit ships: MBR, header, 128 entries, then the
    vendor table up to SD_GPT_BYTES."""
    g = bytearray(SD_GPT_BYTES)
    g[446:462] = bytes([0, 0, 2, 0, 0xee, 0xff, 0xff, 0xff, 1, 0, 0, 0, 0xff, 0xff, 3, 0]); g[510:512] = b'\x55\xaa'
    entries = bytearray(16384)
    for i, (name, start, size) in enumerate(SD_PARTS):
        e = 128 * i
        active = not 2 <= i <= 11 or (i - 2) % 2 == bank
        entries[e:e+32] = bytes([0xa0 + i]) * 16 + bytes([0x10 + i]) * 16
        struct.pack_into('<QQQ', entries, e + 32, start // 512, (start + size) // 512 - 1, int(active) << 47)
        entries[e+56:e+56+2*len(name)] = name.encode('utf-16le')
    # Stock leaves bytes after a name's NUL; a rewrite keeps them.
    entries[2*128 + 56 + 2*len('env0') + 2] = 0x41
    h = bytearray(92)
    h[:8] = b'EFI PART'
    struct.pack_into('<II', h, 8, 0x10000, 92)
    struct.pack_into('<QQQQ', h, 24, 1, 0x3ffff, 0xc00, 0x3ffde)
    h[56:72] = bytes(range(16))
    struct.pack_into('<QIII', h, 72, 2, 128, 128, zlib.crc32(entries))
    struct.pack_into('<I', h, 16, zlib.crc32(h))
    g[512:604] = h
    g[1024:1024+16384] = entries
    g[0x4400:] = (b'vendor table ' * 100)[:0x400]
    return bytes(g)


SLOT, STATE = 0x40000, 0x80000


def header_crc(g):
    struct.pack_into('<I', g, 528, 0); struct.pack_into('<I', g, 528, zlib.crc32(g[512:604]))


def with_size(record, last):
    """A gpt0 record for a disk whose last LBA is LAST."""
    g = bytearray(record); struct.pack_into('<Q', g, 544, last); struct.pack_into('<Q', g, 560, last - 0x21)
    header_crc(g); return bytes(g)


def flash(gpt0=b'', gpt1=b''):
    """Both slots of the table, as boot-state holds them."""
    s = bytearray(b'\xff' * STATE); s[:len(gpt0)] = gpt0; s[SLOT:SLOT+len(gpt1)] = gpt1
    return bytes(s)


def spl(state):
    """(slot, bank) the SPL boots, or None: written from the Draco's own SPL
    (stock V2.0.0B03), not from layout.h. Signature, header CRC, own LBA (1, or
    the last usable + 0x21 in gpt1) and entries CRC; the higher generation wins,
    gpt0 on a tie."""
    found = {}
    for slot in (0, 1):
        g = state[slot*SLOT:slot*SLOT+0x4400]
        h = bytearray(g[512:604]); crc, = struct.unpack_from('<I', h, 16); h[16:20] = bytes(4)
        own, = struct.unpack_from('<Q', h, 24); usable, = struct.unpack_from('<Q', h, 48)
        if h[:8] == b'EFI PART' and zlib.crc32(h) == crc and own == (usable + 0x21 if slot else 1) and \
                zlib.crc32(g[1024:1024+16384]) == struct.unpack_from('<I', h, 88)[0]:
            found[slot] = struct.unpack_from('<I', h, 20)[0]
    if not found: return None
    slot = 1 if 1 in found and (0 not in found or found[0] < found[1]) else 0
    g = state[slot*SLOT:]
    active = [struct.unpack_from('<Q', g, ATTRIBUTE(i))[0] >> 47 for i in range(2, 12)]
    assert active in ([1, 0] * 5, [0, 1] * 5), active
    return slot, active[1]


def stock_update(state, last=None, erase=True):
    """What stock's updater leaves (libar_ota, libar_gpt): the other bank, in
    the other slot, generation + 1, new GUIDs, 0x4400 bytes, and the slot it
    leaves erased (ERASE False: the power went before that)."""
    slot, bank = spl(state); old = state[slot*SLOT:slot*SLOT+0x4400]
    last = last or struct.unpack_from('<Q', old, 560)[0] + 0x21
    to = 1 - slot; g = bytearray(0x4400)
    if to == 0:
        g[450] = 0xee; struct.pack_into('<II', g, 454, 1, last); g[510:512] = b'\x55\xaa'
    entries = bytearray(old[1024:])
    for i in range(14):
        entries[128*i+16:128*i+32] = bytes([0x50 + i]) * 16
        if 2 <= i <= 11: struct.pack_into('<Q', entries, 128*i + 48, int((i - 2) % 2 != bank) << 47)
    h = bytearray(92); h[:8] = b'EFI PART'
    struct.pack_into('<IIII', h, 8, 0x10000, 92, 0, struct.unpack_from('<I', old, 532)[0] + 1)
    struct.pack_into('<QQQQ', h, 24, *((last, 1) if to else (1, last)), 0xc00, last - 0x21)
    h[56:72] = bytes(range(0x30, 0x40))
    struct.pack_into('<QIII', h, 72, last - 0x20 if to else 2, 128, 128, zlib.crc32(entries))
    g[512:604] = h; g[1024:] = entries; header_crc(g)
    out = bytearray(state); out[to*SLOT:(to+1)*SLOT] = bytes(g).ljust(SLOT, b'\xff')
    if erase: out[slot*SLOT:(slot+1)*SLOT] = b'\xff' * SLOT
    return bytes(out)


def stock_reads_gpt0(state):
    """Stock's updater takes a gpt0 record only behind a protective MBR."""
    return state[510:512] == b'\x55\xaa' and state[450] == 0xee and state[454:458] == b'\x01\0\0\0'


def old_fpvos_reads(state):
    """fpvOS up to 2026.12.beta2 reads gpt0 only, and on a Draco wants gpt1 erased."""
    return spl(state[:SLOT] + b'\xff' * SLOT) == spl(state) and state[SLOT:] == b'\xff' * SLOT


class SteadyDigitalFlashTests(unittest.TestCase):
    """flash.c on file-backed MTD (sd_flash_sim.c): the table read from either
    slot, the bank switch, and what a failed or cut one leaves."""
    KERNEL_NAME = b'fpvOS SteadyDigital recovery'
    CONFIG = []             # the board's own flags (test_draco.py: the Draco's)
    FLASH_CONFIG = []       # what the board's flash.c includes besides
    LAST = 0x3ffff          # the disk size in the record this unit was seen with

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(); cls.build = Path(cls.temp.name)
        common = ['cc', '-O2', '-Wall', '-Wextra', '-Werror', '-ffunction-sections', '-fdata-sections',
                  '-I' + str(SRC), '-I' + str(BACKEND), '-DP1_WORK="work"', '-DP1_ROOT="work/root"']
        renames = ['p1_stock', 'p1_mtd', 'p1_running_bank']
        subprocess.run(common + cls.CONFIG + ['-D' + s + '=unused_' + s for s in renames] +
                       ['-c', str(BACKEND / 'storage.c'), '-o', str(cls.build / 'storage.o')], check=True)
        subprocess.run(common + cls.CONFIG + cls.FLASH_CONFIG + [str(Path(__file__).with_name('sd_flash_sim.c')), str(cls.build / 'storage.o'),
                                 '-Wl,--gc-sections'] +
                       ['-Wl,--wrap=' + s for s in ('open', 'ioctl', 'pwrite', 'pread', 'fsync')] +
                       ['-o', str(cls.build / 'flash')], check=True)

    @classmethod
    def tearDownClass(cls): cls.temp.cleanup()

    def record(self, bank=0): return with_size(sd_record(bank), self.LAST)

    def directory(self, state=None):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup); d = Path(temp.name)
        self.put(d, state or flash(self.record()))
        for bank in (0, 1):
            (d / f'kernel{bank}').write_bytes(b'\x55' * 0x600000)
            (d / f'dtb{bank}').write_bytes(b'\x55' * 0x60000)
        return d

    @staticmethod
    def put(d, state):
        """boot-state for fpvOS, gpt0 and gpt1 for stock; a test uses one."""
        (d / 'boot-state').write_bytes(state)
        (d / 'gpt0').write_bytes(state[:SLOT]); (d / 'gpt1').write_bytes(state[SLOT:])

    @staticmethod
    def table(d, stock=False):
        return (d / 'gpt0').read_bytes() + (d / 'gpt1').read_bytes() if stock else (d / 'boot-state').read_bytes()

    def run_flash(self, d, *args, stock=False, cut=0, running=''):
        env = {**os.environ, 'SD_STOCK': '1' if stock else '0', 'SD_CUT': str(cut), 'SD_RUNNING': str(running)}
        return subprocess.run([str(self.build / 'flash'), *map(str, args)], cwd=d, capture_output=True, text=True, env=env)

    def select(self, d, bank, fault=0, stock=False):
        r = self.run_flash(d, 'select', bank, fault, stock=stock)
        return r.returncode, int(r.stdout), r.stderr

    def check_record(self, g, bank):
        """Both CRCs right and every pair's active member in BANK."""
        self.assertEqual(struct.unpack_from('<I', g, 512 + 88)[0], zlib.crc32(g[1024:1024+16384]))
        h = bytearray(g[512:604]); struct.pack_into('<I', h, 16, 0)
        self.assertEqual(struct.unpack_from('<I', g, 512 + 16)[0], zlib.crc32(h))
        for i in range(14):
            active = not 2 <= i <= 11 or (i - 2) % 2 == bank
            self.assertEqual(struct.unpack_from('<Q', g, ATTRIBUTE(i))[0], int(active) << 47, SD_PARTS[i][0])

    def read(self, d, fault=0, stock=False):
        r = self.run_flash(d, 'read', '-', fault, stock=stock)
        return (tuple(map(int, r.stdout.split())) if not r.returncode else None), r.stderr

    def starts(self):
        """The tables a unit may carry, by name."""
        shipped = flash(self.record())
        once = stock_update(shipped); twice = stock_update(once)
        other = 0x3f7ff if self.LAST == 0x3ffff else 0x3ffff
        torn = bytearray(shipped); torn[SLOT:SLOT+0x2400] = once[SLOT:SLOT+0x2400]
        return {
            'gpt0, as shipped': (shipped, (0, 0)),
            'gpt0, bank 1': (flash(self.record(1)), (0, 1)),
            'gpt1, updated once': (once, (1, 1)),
            'gpt0, updated twice': (twice, (0, 0)),
            'both, the power cut before stock erased gpt0': (stock_update(shipped, erase=False), (1, 1)),
            'both, the power cut before stock erased gpt1': (stock_update(once, erase=False), (0, 0)),
            'gpt0, and a cut-off write in gpt1': (bytes(torn), (0, 0)),
            'the other disk size': (flash(with_size(sd_record(), other)), (0, 0)),
            'the disk size changed by the update': (stock_update(shipped, other), (1, 1)),
            'a tie, which gpt0 wins': (shipped[:SLOT] + self.same_generation(once, 0)[SLOT:], (0, 0)),
        }

    @staticmethod
    def same_generation(state, generation):
        g = bytearray(state[SLOT:]); struct.pack_into('<I', g, 532, generation); header_crc(g)
        return state[:SLOT] + bytes(g)

    def test_the_table_is_read_from_either_slot_as_the_spl_reads_it(self):
        for name, (state, expected) in self.starts().items():
            for stock in (False, True):
                with self.subTest(name, stock=stock):
                    self.assertEqual(spl(state), expected)
                    d = self.directory(state)
                    got, err = self.read(d, stock=stock)
                    self.assertEqual(got, expected, err)
                    self.assertEqual(err, '')
                    self.assertEqual(self.table(d, stock), state)

    def test_no_table_is_refused_with_what_each_slot_holds(self):
        torn = flash(self.record()[:0x2400])
        no_entries = bytearray(stock_update(flash(self.record()))); no_entries[SLOT+1024] ^= 1
        odd = bytearray(self.record()); struct.pack_into('<Q', odd, 544, 0x7ffff); header_crc(odd)
        swapped = flash(b'', self.record())     # a gpt0 record in gpt1: the SPL does not boot it
        self.assertIsNone(spl(swapped))
        for state, said in ((flash(), 'GPT: 0 erased; 1 erased'), (torn, 'GPT: 0 bad header or CRC; 1 erased'),
                            (bytes(no_entries), 'GPT: 0 erased; 1 bad header or CRC'),
                            (bytes(STATE), 'GPT: 0 no GPT header; 1 no GPT header'),
                            (flash(odd), 'GPT: 0 unknown disk size; 1 erased'),
                            (swapped, 'GPT: 0 erased; 1 unknown disk size')):
            for stock in (False, True):
                with self.subTest(said, stock=stock):
                    d = self.directory(state)
                    got, err = self.read(d, stock=stock)
                    self.assertIsNone(got)
                    self.assertEqual(err.splitlines()[0], said)
                    self.assertLess(len(said), 60)      # receiver.c's helper_reason
                    self.assertEqual(self.select(d, 1, stock=stock)[:2], (1, 0))
                    self.assertEqual(self.table(d, stock), state)

    def test_another_table_is_refused_even_beside_a_good_one(self):
        # gpt1 is what the SPL boots; gpt0 being the stock table does not help.
        state = bytearray(stock_update(flash(self.record()), erase=False))
        struct.pack_into('<Q', state, SLOT + ATTRIBUTE(3), 0)       # env1 off: no whole bank
        struct.pack_into('<I', state, SLOT + 600, zlib.crc32(state[SLOT+1024:SLOT+1024+16384]))
        g = bytearray(state[SLOT:]); header_crc(g); state[SLOT:] = g
        d = self.directory(bytes(state))
        got, err = self.read(d)
        self.assertIsNone(got)
        self.assertIn('GPT 1: not the stock partitions, or no whole bank', err)
        self.assertEqual(self.select(d, 1)[:2], (1, 0))
        self.assertEqual(self.table(d), bytes(state))

    def test_a_slot_that_cannot_be_read_is_refused(self):
        d = self.directory(); before = self.table(d)
        for fault, said in ((11, 'GPT slot 1: uncorrectable ECC error'), (12, 'GPT slot 0: no usable block')):
            with self.subTest(fault=fault):
                self.assertEqual(self.read(d, fault), (None, said + '\n'))
                self.assertEqual(self.select(d, 1, fault)[:2], (1, 0))
                self.assertEqual(self.table(d), before)

    def check_shipped_form(self, state, bank, last):
        """One record, in gpt0, that the SPL, stock and older fpvOS all read."""
        self.assertEqual(spl(state), (0, bank))
        self.check_record(state, bank)
        self.assertTrue(old_fpvos_reads(state))
        self.assertTrue(stock_reads_gpt0(state))
        self.assertEqual(struct.unpack_from('<QQQQ', state, 536), (1, last, 0xc00, last - 0x21))
        self.assertEqual(struct.unpack_from('<Q', state, 584)[0], 2)

    def test_a_switch_from_any_table_ends_as_a_unit_ships(self):
        for name, (state, (slot, current)) in self.starts().items():
            for stock in (False, True):
                with self.subTest(name, stock=stock):
                    last = struct.unpack_from('<Q', state, slot*SLOT + 560)[0] + 0x21
                    d = self.directory(state)
                    # Already selected: nothing written, wherever the table is.
                    self.assertEqual(self.select(d, current, stock=stock), (0, 0, ''))
                    self.assertEqual(self.table(d, stock), state)
                    rc, writes, err = self.select(d, 1 - current, stock=stock)
                    self.assertEqual((rc, err), (0, ''))
                    self.assertGreater(writes, 0)
                    after = self.table(d, stock)
                    self.check_shipped_form(after, 1 - current, last)
                    # gpt0 by way of gpt1 is two records on, from gpt1 one.
                    before, now = (struct.unpack_from('<I', s, 532)[0] for s in (state[slot*SLOT:], after))
                    self.assertEqual(now, before + (1 if slot else 2))
                    # Entries: only the pairs' attributes. What follows the record carries over.
                    allowed = {ATTRIBUTE(i) + 5 for i in range(2, 12)}
                    old = state[slot*SLOT:(slot+1)*SLOT]
                    self.assertEqual({i for i in range(1024, SLOT) if after[i] != old[i]}, allowed)
                    self.assertEqual(after[568:584], old[568:584])      # the disk's GUID
                    if not slot: self.assertEqual(after[:512], old[:512])
                    # Stock's updater goes on from there.
                    self.assertEqual(spl(stock_update(after)), (1, current))
                    self.assertEqual(self.select(d, current, stock=stock)[0], 0)
                    self.check_shipped_form(self.table(d, stock), current, last)

    def test_what_follows_the_record_in_its_block_is_kept(self):
        state = bytearray(flash(self.record())); state[0x4800:0x5000] = bytes(0x800); state[0x10000] = 0x5a
        d = self.directory(bytes(state))
        self.assertEqual(self.select(d, 1)[0], 0)
        self.assertEqual(self.table(d)[0x4400:], state[0x4400:])

    def test_a_bad_first_block_leaves_the_slots_second(self):
        moved = b'\xff' * 0x20000 + self.record()       # where the SPL and stock then have it
        d = self.directory(flash(moved)); before = self.table(d)
        self.assertEqual(self.read(d, 2), ((0, 0), ''))
        self.assertEqual(self.select(d, 1, 2)[0], 0)
        after = self.table(d)
        self.assertEqual(after[:0x20000], before[:0x20000])
        self.assertEqual(spl(after[0x20000:0x40000].ljust(STATE, b'\xff')), (0, 1))
        self.assertEqual(after[SLOT:], before[SLOT:])

    def cut_everywhere(self, state, target):
        """The power cut in every erase and page write of a switch to TARGET."""
        cut = 0
        while True:
            cut += 1
            d = self.directory(state)
            r = self.run_flash(d, 'select', target, 0, cut=cut)
            if r.returncode != 99:
                self.assertEqual(r.returncode, 0, r.stderr)
                return cut - 1
            boots = spl(self.table(d))
            with self.subTest(cut=cut):
                self.assertIsNotNone(boots, 'no table left')
                # What the SPL boots is what the updater then says, and it goes on.
                self.assertEqual(self.read(d), (boots, ''))
                self.assertEqual(self.select(d, target)[0], 0)
                self.assertEqual(spl(self.table(d))[1], target)
                self.boots.append(boots[1])

    def test_a_power_cut_anywhere_leaves_a_table_that_boots(self):
        for name, (state, (_, current)) in self.starts().items():
            with self.subTest(name):
                self.boots = []
                cuts = self.cut_everywhere(state, 1 - current)
                self.assertGreater(cuts, 9)
                # The old bank first, then the new one, never back.
                self.assertEqual(self.boots, sorted(self.boots, key=lambda bank: bank != current))
                self.assertEqual(set(self.boots), {0, 1})

    def test_a_failed_write_keeps_the_old_selection(self):
        # 1: torn write, 3: a wrong byte read back, 5: the new record reads
        # back with an uncorrectable ECC error. From gpt0 the first write is
        # gpt1's, from gpt1 it is gpt0's: the booted record is not touched.
        shipped = flash(self.record())
        for state in (shipped, stock_update(shipped)):
            for fault in (1, 3, 5):
                with self.subTest(slot=spl(state)[0], fault=fault):
                    d = self.directory(state); target = 1 - spl(state)[1]
                    rc, writes, err = self.select(d, target, fault)
                    self.assertNotEqual(rc, 0)
                    self.assertNotIn('keep the unit powered', err)
                    self.assertEqual(self.table(d), state)
                    self.assertEqual(self.select(d, target)[0], 0)
                    self.assertEqual(spl(self.table(d)), (0, target))

    def test_gpt0_failing_leaves_the_new_selection_in_gpt1(self):
        d = self.directory()
        rc, _, err = self.select(d, 1, 10)
        self.assertEqual(rc, 0, err)
        self.assertEqual(spl(self.table(d)), (1, 1))
        self.assertEqual(self.table(d)[:SLOT], b'\xff' * SLOT)
        self.assertEqual(self.read(d), ((1, 1), ''))

    def test_a_slot_that_cannot_be_erased_is_reported_and_the_booted_one_kept(self):
        # 4: no erase works; 6: every read after a write fails ECC; 8: torn,
        # and the erase after it fails.
        for fault in (4, 6, 8):
            with self.subTest(fault=fault):
                d = self.directory(); before = self.table(d)
                rc, _, err = self.select(d, 1, fault)
                self.assertNotEqual(rc, 0)
                self.assertIn('keep the unit powered', err)
                self.assertEqual(self.table(d)[:SLOT], before[:SLOT])
                self.assertEqual(spl(self.table(d)), (0, 0))

    def kernel_kind(self, data, bank=0, fault=0, at=0):
        d = self.directory()
        if data is not None:
            image = bytearray(b'\xff' * 0x600000); image[at:at+len(data)] = data
            (d / f'kernel{bank}').write_bytes(bytes(image))
        else:
            (d / f'kernel{bank}').write_bytes(b'\xff' * 0x600000)
        r = self.run_flash(d, 'kind', bank, fault)
        self.assertEqual(r.returncode, 0, r.stderr)
        return int(r.stdout)

    def kernel_header(self, name):
        h = bytearray(128); h[:4] = b'OTRA'; struct.pack_into('>I', h, 64, 0x27051956)
        h[96:96+len(name)] = name; return bytes(h)

    def test_the_kernel_partition_says_whose_kernel_it_holds(self):
        ours = self.KERNEL_NAME
        self.assertEqual(self.kernel_kind(self.kernel_header(ours)), 1)
        self.assertEqual(self.kernel_kind(self.kernel_header(ours), bank=1), 1)
        # Another kernel - stock's, or the P1's - and one whose name only starts like ours.
        self.assertEqual(self.kernel_kind(self.kernel_header(b'Linux-4.9.38')), 0)
        self.assertEqual(self.kernel_kind(self.kernel_header(b'fpvOS P1 recovery')), 0)
        self.assertEqual(self.kernel_kind(self.kernel_header(ours + b' 2')), 0)
        # Erased, not an OTRA/uImage kernel, or unreadable: nobody's.
        self.assertEqual(self.kernel_kind(None, bank=1), -1)
        self.assertEqual(self.kernel_kind(b'OTRA' + bytes(124)), -1)
        self.assertEqual(self.kernel_kind(self.kernel_header(ours), fault=9), -1)
        # A bad first block is skipped, as SPL and the writer skip it.
        self.assertEqual(self.kernel_kind(self.kernel_header(ours), fault=2, at=0x20000), 1)

    def test_kernel_and_dtb_writes_go_to_the_bank_and_read_back(self):
        for bank in (0, 1):
            for index, size in ((0, 0x600000), (1, 0x60000)):
                with self.subTest(bank=bank, index=index):
                    d = self.directory(); image = bytes(range(256)) * 1200
                    (d / 'image').write_bytes(image)
                    part = ('kernel', 'dtb')[index]
                    self.assertEqual(self.run_flash(d, 'write', 'image', 0, bank, index).returncode, 0)
                    data = (d / f'{part}{bank}').read_bytes()
                    self.assertEqual(data[:len(image)], image)
                    self.assertEqual(data[len(image):0x60000], b'\xff' * (0x60000 - len(image)))
                    self.assertEqual((d / f'{part}{1 - bank}').read_bytes(), b'\x55' * size)
                    self.assertEqual(self.run_flash(d, 'compare', 'image', 0, bank, index).returncode, 0)
                    for fault in (1, 3, 4):
                        self.assertNotEqual(self.run_flash(d, 'write', 'image', fault, bank, index).returncode, 0)


class SignalTests(unittest.TestCase):
    def test_writes_ignore_the_signals_a_reboot_sends(self):
        """A reboot from SSH (SIGTERM to all) must not stop an install or the
        stock selection between an erase and its write: install and stock
        ignore SIGHUP, SIGINT and SIGTERM first, as the Ascent VRX's does."""
        for backend in ('p1-air', 'skyzone-' + 'steadydigital'):
            with self.subTest(backend):
                source = (BACKEND.parent / backend / 'nand.c').read_text()
                hold = source[source.index('static void hold_signals(void)'):]
                hold = hold[:hold.index('}')]
                for signal in ('SIGHUP', 'SIGINT', 'SIGTERM'):
                    self.assertIn(f'signal({signal},SIG_IGN)', hold)
                main = source[source.index('int main('):]
                install = main[main.index('"install"'):]
                self.assertLess(install.index('hold_signals();'), install.index('transaction('))
                stock = main[main.index('"stock"'):]
                self.assertLess(stock.index('hold_signals();'), stock.index('p1_select_bank('))


if __name__ == '__main__':
    unittest.main()
