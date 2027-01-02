# SPDX-License-Identifier: GPL-2.0-or-later
"""The VRX Pro's update of the SD card it runs from (backends/ascent-vrx-pro)
against a card in a file: the card's real geometry, a model of what U-Boot and
the kernel do with its partition tables, and power lost at every write.

The card is made up: no image, table or setting here comes from a goggle."""
import hashlib
import lzma
import os
from pathlib import Path
import pty
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import tty
import unittest
import zlib

from test_update import CLIENT, PACKAGE, PKG, ROOT, SRC
from boards import get_profile
import card_bundle

BACKEND = PKG / 'backends/ascent-vrx-pro'
BOARD = get_profile('ascent-vrx-pro')
SECTOR = 512
MB = 1 << 20
# boot/mk-sd-image.sh's layout, and the slots card.c makes of it
LOADER = 16384
P1 = (32768, 131072)
ROOT_A = (163840, 1267712)
ROOT_B = (1431552, 569344)
BOOT_FULL = (2000896, 131072)
BOOT_X = (2000896, 65536)
BOOT_Y = (2066432, 65536)
P4_START = 2131968
CARD_SECTORS = P4_START + 16384 + 2048
LAST = CARD_SECTORS - 1
LINUX = '0FC63DAF-8483-4772-8E79-3D69D8477DE4'
ROOT_SLOT = dict(A=ROOT_A, B=ROOT_B)
BOOT_SLOT = dict(X=BOOT_X, Y=BOOT_Y)
ARGS = 'earlycon=uart8250,mmio32,0xfe660000 console=ttyFIQ0 root=/dev/mmcblk1p2 rootfstype=ext4 rootwait rw'


def noise(seed, size):
    """SIZE bytes that do not pack, the same for the same SEED."""
    out = bytearray()
    block = hashlib.sha256(seed.encode()).digest()
    while len(out) < size:
        block = hashlib.sha256(block).digest()
        out += block
    return bytes(out[:size])


# ---- a FIT, as boot/mkbootchain.py lays one out ------------------------------

def fit(images):
    """{name: data}: a tree with each image's size, 512-aligned offset (from
    the end of the tree) and SHA-256, then the data."""
    strings, offsets = bytearray(), {}

    def name_at(name):
        if name not in offsets:
            offsets[name] = len(strings)
            strings.extend(name.encode() + b'\0')
        return offsets[name]

    def prop(name, value):
        return struct.pack('>III', 3, len(value), name_at(name)) + value + bytes(-len(value) % 4)

    def begin(name):
        text = name.encode() + b'\0'
        return struct.pack('>I', 1) + text + bytes(-len(text) % 4)
    end = struct.pack('>I', 2)
    body, offset, blobs = begin('') + prop('description', b'a test FIT\0') + begin('images'), 0, []
    for name, data in images.items():
        body += (begin(name) + prop('data-size', struct.pack('>I', len(data))) +
                 prop('data-offset', struct.pack('>I', offset)) + prop('type', b'kernel\0') +
                 begin('hash') + prop('value', hashlib.sha256(data).digest()) + prop('algo', b'sha256\0') + end + end)
        blobs.append((offset, data))
        offset += len(data) + -len(data) % 512
    body += end + begin('configurations') + end + end + struct.pack('>I', 9)
    total = 56 + len(body) + len(strings)
    total += -total % 512
    tree = struct.pack('>10I', 0xd00dfeed, total, 56, 56 + len(body), 40, 17, 16, 0, len(strings), len(body))
    tree = (tree + bytes(16) + body + strings).ljust(total, b'\0')
    out = bytearray(tree)
    for offset, data in blobs:
        out += bytes(total + offset - len(out)) + data
    return bytes(out)


def fit_images(read):
    """A FIT's images as U-Boot loads them, each checked against its hash:
    {name: data}, or None when it is no whole FIT. READ(offset, size)."""
    head = read(0, 40)
    if len(head) < 40 or struct.unpack_from('>I', head)[0] != 0xd00dfeed:
        return None
    total, structs, strings = struct.unpack_from('>III', head, 4)
    if not 40 <= total <= 4 * MB:
        return None
    tree, p, path, nodes = read(0, total), structs, [], {}
    while True:
        token = struct.unpack_from('>I', tree, p)[0]
        p += 4
        if token == 1:
            end = tree.index(b'\0', p)
            path.append(tree[p:end].decode())
            p = (end + 4) & ~3
        elif token == 2:
            path.pop()
        elif token == 3:
            length, name = struct.unpack_from('>II', tree, p)
            key = tree[strings + name:tree.index(b'\0', strings + name)].decode()
            nodes.setdefault('/'.join(path), {})[key] = tree[p + 8:p + 8 + length]
            p = (p + 8 + length + 3) & ~3
        elif token == 9:
            break
        elif token != 4:
            return None
    out = {}
    for node, props in nodes.items():
        if 'data-size' not in props:
            continue
        size, offset = struct.unpack('>I', props['data-size'])[0], struct.unpack('>I', props['data-offset'])[0]
        data = read(total + offset, size)
        if hashlib.sha256(data).digest() != nodes[node + '/hash']['value']:
            return None
        out[node.rsplit('/', 1)[1]] = data
    return out or None


# ---- a GPT --------------------------------------------------------------------

def guid(seed):
    return hashlib.md5(seed.encode()).digest()


def gpt(parts, sectors=CARD_SECTORS, alternate=None):
    """{sector: bytes} of a card's two tables. PARTS: (first, sectors, name)
    by entry, None for an empty one. ALTERNATE: where the main one says the
    backup is (a card image written to a larger card, before its first start)."""
    last = sectors - 1
    entries = bytearray(128 * 128)
    for i, part in enumerate(parts):
        if part:
            first, count, name = part
            struct.pack_into('<16s16sQQQ72s', entries, i * 128, guid('linux'), guid(f'part{i}'), first,
                             first + count - 1, 0, name.encode('utf-16le'))

    def header(at, other, entries_at):
        h = bytearray(512)
        struct.pack_into('<8sIIIIQQQQ16sQIII', h, 0, b'EFI PART', 0x10000, 92, 0, 0, at, other, 2048, last - 33,
                         guid('card'), entries_at, 128, 128, zlib.crc32(entries))
        struct.pack_into('<I', h, 16, zlib.crc32(h[:92]))
        return bytes(h)
    alternate = last if alternate is None else alternate
    return {1: header(1, alternate, 2), 2: bytes(entries), alternate - 32: bytes(entries),
            alternate: header(alternate, 1, alternate - 32)}


def read_table(f, at):
    """The table whose header is at sector AT, as U-Boot and Linux check one:
    {entry number: (first, sectors, name)}, or None when it is not whole."""
    f.seek(at * SECTOR)
    h = f.read(SECTOR)
    if len(h) < SECTOR or h[:8] != b'EFI PART':
        return None
    size, crc = struct.unpack_from('<II', h, 12)
    blank = bytearray(h[:size])
    blank[16:20] = bytes(4)
    if not 92 <= size <= SECTOR or zlib.crc32(blank) != crc or struct.unpack_from('<Q', h, 24)[0] != at:
        return None
    entries_at, count, each, entries_crc = struct.unpack_from('<QIII', h, 72)
    f.seek(entries_at * SECTOR)
    entries = f.read(count * each)
    if zlib.crc32(entries) != entries_crc:
        return None
    parts = {}
    for i in range(count):
        entry = entries[i * each:(i + 1) * each]
        if any(entry[:16]):
            first, end = struct.unpack_from('<QQ', entry, 32)
            parts[i + 1] = (first, end + 1 - first, entry[56:].decode('utf-16le').rstrip('\0'))
    return parts


# ---- a system, a card, and what starts from it ----------------------------------

class System:
    """One fpvOS version: its boot image, its root filesystem, its update."""

    def __init__(self, version, gpt_argument=True, root_mb=3):
        self.version = version
        self.args = ARGS + (' gpt' if gpt_argument else '')
        self.fit = fit({'fdt': b'tree of ' + version.encode(),
                        'kernel': b'kernel of ' + version.encode() + noise('kernel' + version, 2 * MB + 4321),
                        'resource': b'bootargs = "' + self.args.encode() + b'";'})
        root = bytearray(noise('root' + version, root_mb * MB))
        root[1080:1082] = b'\x53\xef'
        root[2048:2048 + 32] = ('fpvOS root ' + version).encode().ljust(32, b'\0')
        self.root = bytes(root)

    def bundle(self):
        return card_bundle.build(self.fit, self.root, self.version)


OLD, NEW, NEWER = System('2026.12.old', gpt_argument=False), System('2026.12.new'), System('2026.12.newer')
SYSTEMS = (OLD, NEW, NEWER)

KEEP_HOOK = r'''#!/usr/bin/env python3
"""The settings step of a card in a file: a note at the end of the new root's
slot, with where the main table's entry 2 was when it ran."""
import os, struct, sys
device, at, size = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
with open(device, 'r+b') as f:
    f.seek(2 * 512 + 128 + 32)
    first = struct.unpack('<Q', f.read(8))[0]
    f.seek(at + size - 4096)
    f.write(b'settings kept; root was at %d\n' % first)
sys.exit(1 if os.path.exists(device + '.keep-fails') else 0)
'''


class Card:
    """A card in a sparse file, with the files that stand for the running
    kernel's view of it."""

    def __init__(self, directory, system=OLD, root='A', boot='X', boot_full=True):
        self.dir = Path(directory)
        self.path = self.dir / 'mmcblk1'
        self.sys = self.dir / 'sys'
        self.cmdline = self.dir / 'cmdline'
        boot_at = BOOT_FULL if boot == 'X' and boot_full else BOOT_SLOT[boot]
        self.parts = [(P1[0], P1[1], 'bootfat'), (*ROOT_SLOT[root], 'rootfs'), (*boot_at, 'boot'),
                      (P4_START, 16384, 'dvr')]
        with open(self.path, 'wb') as f:
            f.truncate(CARD_SECTORS * SECTOR)
        self.put(0, b'\0' * 510 + b'\x55\xaa')
        self.put(LOADER, b'the patched loader ' * 64)
        self.put(P1[0], b'the fallback boot partition ' * 64)
        self.put(P4_START, b'recordings and AR mods ' * 512)
        self.put(ROOT_SLOT[root][0], system.root)
        self.put(boot_at[0], system.fit)
        self.table(self.parts)
        self.started()

    def put(self, sector, data):
        with open(self.path, 'r+b') as f:
            f.seek(sector * SECTOR)
            f.write(data)

    def get(self, sector, size):
        with open(self.path, 'rb') as f:
            f.seek(sector * SECTOR)
            return f.read(size)

    def table(self, parts, **how):
        for sector, data in gpt(parts, **how).items():
            self.put(sector, data)

    def tables(self):
        with open(self.path, 'rb') as f:
            return read_table(f, 1), read_table(f, LAST)

    def start(self):
        """What U-Boot and then the kernel do with this card: (boot image's
        system, root's system, the table the kernel took, its command line).
        Raises AssertionError where the goggle would not start."""
        main, backup = self.tables()
        table = main or backup                       # U-Boot: "Using Backup GPT"
        assert table, 'U-Boot: no whole partition table'
        boots = [p for p in table.values() if p[2] == 'boot']
        assert len(boots) == 1, 'U-Boot: no one partition named boot'
        images = fit_images(lambda offset, size: self.get(boots[0][0], offset + size)[offset:]
                            if offset + size <= boots[0][1] * SECTOR else b'')
        assert images, 'U-Boot: no whole boot image in the boot partition'
        booted = [s for s in SYSTEMS if images == fit_images(lambda o, n: s.fit[o:o + n])]
        assert len(booted) == 1, 'U-Boot: an unknown boot image'
        args = images['resource'].decode().split('"')[1]
        # Linux reads the backup table only when told to ("gpt")
        table = main or (backup if ' gpt' in args else None)
        assert table, 'kernel: the main table is not whole and no "gpt" on its command line'
        assert 'root=/dev/mmcblk1p2' in args and 2 in table, 'kernel: no root'
        first, sectors, _ = table[2]
        roots = [s for s in SYSTEMS if len(s.root) <= sectors * SECTOR and self.get(first, len(s.root)) == s.root]
        assert len(roots) == 1, 'kernel: no whole root filesystem in partition 2'
        return booted[0], roots[0], table, args

    def started(self):
        """The goggle starts: the kernel's partitions and command line from now on."""
        booted, root, table, args = self.start()
        assert booted is root, f'the {booted.version} kernel on the {root.version} root'
        shutil.rmtree(self.sys, ignore_errors=True)
        for number, (first, sectors, _) in table.items():
            node = self.sys / f'mmcblk1p{number}'
            node.mkdir(parents=True)
            (node / 'start').write_text(f'{first}\n')
            (node / 'size').write_text(f'{sectors}\n')
        self.cmdline.write_text(args + ' storagemedia=sd androidboot.mode=normal\n')
        return booted

    def kept(self, root_slot):
        """The settings step's note in a root slot: where the main table's
        entry 2 was when it ran, or None."""
        first, sectors = ROOT_SLOT[root_slot]
        note = self.get(first + sectors - 8, 64)
        return int(note.split(b'at ')[1].split(b'\n')[0]) if note.startswith(b'settings kept') else None

    def data(self):
        """{offset: bytes} of everything on the card that is not a hole."""
        out, fd = {}, os.open(self.path, os.O_RDONLY)
        try:
            size, at = os.fstat(fd).st_size, 0
            while at < size:
                try:
                    start = os.lseek(fd, at, os.SEEK_DATA)
                except OSError:
                    break
                at = os.lseek(fd, start, os.SEEK_HOLE)
                out[start] = os.pread(fd, at - start, start)
        finally:
            os.close(fd)
        return out


def changed(before, after):
    """The sectors that differ between two Card.data()."""
    def sectors(data):
        out = {}
        for offset, blob in data.items():
            start = offset - offset % SECTOR
            blob = bytes(offset - start) + blob
            for i in range(0, len(blob), SECTOR):
                piece = blob[i:i + SECTOR]
                if any(piece):
                    out[(start + i) // SECTOR] = piece.ljust(SECTOR, b'\0')
        return out
    a, b = sectors(before), sectors(after)
    return sorted(n for n in a.keys() | b.keys() if a.get(n) != b.get(n))


def allowed(root_slot, boot_slot):
    """The sectors an update into these slots may write: the slots and the
    two tables, nothing else."""
    spans = [ROOT_SLOT[root_slot], BOOT_SLOT[boot_slot], (1, 33), (LAST - 32, 33)]
    return lambda sector: any(first <= sector < first + count for first, count in spans)


class CardCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory()
        cls.bin = Path(cls.build.name)
        subprocess.run([sys.executable, str(PKG / 'generate-profile.py'), str(BACKEND / 'profile.json'),
                        str(cls.bin / 'profile.c')], check=True)
        flags = ['cc', '-Wall', '-Wextra', '-Werror', '-O2', '-DCARD_TEST', '-I' + str(SRC),
                 f'-DCLEAN_BOOT_MARKER="{cls.bin / "clean-boot"}"', f'-DUSB_MODE_FILE="{cls.bin / "usb-mode"}"',
                 f'-DVERSION_FILE="{cls.bin / "fpvos-version"}"', f'-DSYS_CLASS_DIR="{cls.bin / "sys-class"}"',
                 f'-DUNIT_TREE_FILE="{cls.bin / "compatible"}"', f'-DCONFIG_DIR="{cls.bin / "config"}"']
        # as fpvos-update.mk links the goggle's: the receiver, the verifier and the board's two files
        subprocess.run([*flags, '-Dmain=fpvos_receiver_main', '-c', str(SRC / 'receiver.c'), '-o',
                        str(cls.bin / 'receiver.o')], check=True)
        subprocess.run([*flags, '-Dmain=fpvos_verify_main', '-c', str(SRC / 'verify.c'), '-o',
                        str(cls.bin / 'verify.o')], check=True)
        subprocess.run([*flags, str(SRC / 'main.c'), str(cls.bin / 'receiver.o'), str(cls.bin / 'verify.o'),
                        str(cls.bin / 'profile.c'), str(BACKEND / 'card.c'), str(BACKEND / 'stubs.c'),
                        '-o', str(cls.bin / 'fpvos-update')], check=True)
        cls.exe = cls.bin / 'fpvos-update'
        cls.packages = {}
        for system in (NEW, NEWER):
            path = cls.bin / f'{system.version}.fwu'
            path.write_bytes(system.bundle())
            cls.packages[system.version] = path

    @classmethod
    def tearDownClass(cls):
        cls.build.cleanup()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.hook = self.dir / 'keep-hook'
        self.hook.write_text(KEEP_HOOK)
        self.hook.chmod(0o755)
        self.stage = self.dir / 'stage'
        self.stage.mkdir(mode=0o700)

    def environ(self, card, **more):
        return dict(os.environ, FPVOS_CARD_DEVICE=str(card.path), FPVOS_CARD_SYS=str(card.sys),
                    FPVOS_CARD_CMDLINE=str(card.cmdline), FPVOS_CARD_KEEP=str(self.hook), **more)

    def run_card(self, card, *arguments, **more):
        return subprocess.run([str(self.exe), 'card', *arguments], env=self.environ(card, **more),
                              capture_output=True, text=True)

    def package(self, system):
        """SYSTEM's update where the receiver stages one."""
        path = self.stage / 'package.fwu'
        shutil.copyfile(self.packages[system.version], path)
        return path

    def install(self, card, system, **more):
        (self.stage / 'status').unlink(missing_ok=True)
        return self.run_card(card, 'install', str(self.package(system)), **more)

    def status(self):
        percent, state, text = (self.stage / 'status').read_text().rstrip('\n').split(' ', 2)
        return int(percent), int(state), text


class Install(CardCase):
    def test_a_fresh_card_is_one_it_can_update(self):
        card = Card(self.dir)
        self.assertEqual(self.run_card(card, 'preflight').returncode, 0)
        slots = self.run_card(card, 'slots')
        self.assertEqual(slots.stdout, 'root A\nboot X\nmain-table good\nbackup-table good\n')

    def test_an_update_goes_to_the_spare_slots_and_the_table_follows(self):
        card = Card(self.dir)
        before = card.data()
        r = self.install(card, NEW)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.status(), (100, 4, 'installed: restart to run it'))
        main, backup = card.tables()
        self.assertEqual(main, backup)
        self.assertEqual(main[2], (*ROOT_B, 'rootfs'))
        self.assertEqual(main[3], (*BOOT_Y, 'boot'))
        self.assertEqual((main[1], main[4]), (card.parts[0], card.parts[3]))
        # nothing but the two spare slots and the two tables was written
        moved = changed(before, card.data())
        self.assertTrue(moved)
        self.assertEqual([s for s in moved if not allowed('B', 'Y')(s)], [])
        # the old system is whole where it was: nothing of slot A or X changed
        self.assertEqual(card.get(ROOT_A[0], len(OLD.root)), OLD.root)
        self.assertEqual(card.get(BOOT_X[0], len(OLD.fit)), OLD.fit)
        # the settings were copied before the table moved
        self.assertEqual(card.kept('B'), ROOT_A[0])
        self.assertIs(card.started(), NEW)
        self.assertEqual(self.run_card(card, 'slots').stdout, 'root B\nboot Y\nmain-table good\nbackup-table good\n')

    def test_the_next_update_goes_back_to_the_first_slots(self):
        card = Card(self.dir)
        self.assertEqual(self.install(card, NEW).returncode, 0)
        card.started()
        before = card.data()
        r = self.install(card, NEWER)
        self.assertEqual(r.returncode, 0, r.stderr)
        main, backup = card.tables()
        self.assertEqual(main, backup)
        self.assertEqual((main[2], main[3]), ((*ROOT_A, 'rootfs'), (*BOOT_X, 'boot')))
        self.assertEqual([s for s in changed(before, card.data()) if not allowed('A', 'X')(s)], [])
        self.assertEqual(card.get(ROOT_B[0], len(NEW.root)), NEW.root)
        self.assertEqual(card.kept('A'), ROOT_B[0])
        self.assertIs(card.started(), NEWER)

    def test_the_same_version_installs_again(self):
        card = Card(self.dir, NEW, boot_full=False)
        self.assertEqual(self.install(card, NEW).returncode, 0)
        self.assertIs(card.started(), NEW)
        self.assertEqual(card.tables()[0][2], (*ROOT_B, 'rootfs'))

    def test_no_second_install_before_the_restart(self):
        card = Card(self.dir)
        self.assertEqual(self.install(card, NEW).returncode, 0)
        before = card.data()
        r = self.install(card, NEWER)           # the kernel still holds the old table
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.status(), (0, -1, 'an update is already installed: restart the goggles first'))
        self.assertEqual(changed(before, card.data()), [])
        self.assertEqual(self.run_card(card, 'preflight').stderr.splitlines()[0],
                         'an update is already installed: restart the goggles first')

    def test_settings_that_cannot_be_copied_stop_the_update_before_the_table(self):
        card = Card(self.dir)
        Path(str(card.path) + '.keep-fails').touch()
        tables = card.tables()
        r = self.install(card, NEW)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.status(), (0, -1, 'the settings could not be copied to the new system'))
        self.assertEqual(card.tables(), tables)
        self.assertIs(card.started(), OLD)

    def test_a_backup_table_that_is_not_the_main_ones_twin_is_written_whole(self):
        card = Card(self.dir)
        card.put(LAST - 32 + 1, b'\xff' * SECTOR)         # an entry sector of the backup, spoiled
        self.assertEqual(self.run_card(card, 'slots').stdout.splitlines()[3], 'backup-table stale')
        self.assertEqual(self.install(card, NEW).returncode, 0)
        main, backup = card.tables()
        self.assertEqual(main, backup)
        self.assertIs(card.started(), NEW)

    def test_progress_only_goes_up_and_ends_installed(self):
        card = Card(self.dir)
        r = self.install(card, NEW)
        steps = [line[6:] for line in r.stderr.splitlines() if line.startswith('card: ')]
        for text in ('checking the update', 'writing the boot image', 'writing the system',
                     'checking what the card holds', 'copying the settings', 'switching to the new system',
                     'installed: restart to run it'):
            self.assertIn(text, steps)
        self.assertEqual(steps.index('installed: restart to run it'), len(steps) - 1)


class PowerCut(CardCase):
    """Power lost at each write to the card, one by one: the card must start,
    a kernel with its own root, and take the update again afterwards."""

    def writes(self, run):
        """How many writes to the card a whole install made (a test build says)."""
        return int(re.search(r'^card: (\d+) writes$', run.stderr, re.M).group(1))

    def sweep(self, make, target, old, root_slot, boot_slot):
        card = make(self.dir)
        r = self.install(card, target)
        self.assertEqual(r.returncode, 0, r.stderr)
        writes = self.writes(r)
        self.assertGreater(writes, 6)
        seen = []
        for cut in range(1, writes + 1):
            with self.subTest(cut=cut), tempfile.TemporaryDirectory(dir=self.dir) as tmp:
                card = make(tmp)
                before = card.data()
                r = self.install(card, target, FPVOS_CARD_CUT=str(cut))
                self.assertEqual(r.returncode, 99, r.stderr)
                booted, root, table, args = card.start()
                self.assertIs(booted, root, f'the {booted.version} kernel on the {root.version} root')
                self.assertIn(booted, (old, target))
                seen.append(booted)
                self.assertEqual([s for s in changed(before, card.data()) if not allowed(root_slot, boot_slot)(s)], [])
                if booted is target:
                    # only ever with the settings in it
                    self.assertIsNotNone(card.kept(root_slot))
                # and the update goes through on the next try
                card.started()
                again = self.install(card, NEWER if booted is target else target)
                self.assertEqual(again.returncode, 0, again.stderr)
                main, backup = card.tables()
                self.assertIsNotNone(main)
                self.assertEqual(main, backup)
                self.assertIs(card.started(), NEWER if booted is target else target)
        # the sweep covered both sides of the switch, and the old system
        # never came back after the new one had started
        self.assertIn(old, seen)
        self.assertIn(target, seen)
        self.assertEqual(seen, sorted(seen, key=lambda s: s is target))
        return seen

    def test_the_first_update_of_a_card_from_an_image(self):
        seen = self.sweep(lambda d: Card(d), NEW, OLD, 'B', 'Y')
        # the main table's two writes: between them only the backup is whole,
        # and the card starts the new system from it
        self.assertEqual(seen[-2:], [OLD, NEW])

    def test_a_later_update_back_into_the_first_slots(self):
        self.sweep(lambda d: Card(d, NEW, root='B', boot='Y'), NEWER, NEW, 'A', 'X')

    def test_a_half_switched_card_is_put_right_by_the_next_update(self):
        card = Card(self.dir)
        writes = self.writes(self.install(card, NEW))
        card = Card(self.dir)
        self.assertEqual(self.install(card, NEW, FPVOS_CARD_CUT=str(writes)).returncode, 99)
        main, backup = card.tables()
        self.assertIsNone(main)
        self.assertIsNotNone(backup)
        self.assertIs(card.started(), NEW)
        self.assertEqual(self.run_card(card, 'slots').stdout, 'root B\nboot Y\nmain-table torn\nbackup-table good\n')
        r = self.install(card, NEWER)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('the main partition table is put back', r.stderr)
        main, backup = card.tables()
        self.assertEqual(main, backup)
        self.assertIs(card.started(), NEWER)


class Refusals(CardCase):
    """A card laid out any other way, or an update that is not what it says:
    refused with a plain reason, the card as it was."""

    def refused(self, card, reason, command=('preflight',)):
        before = card.data()
        r = self.run_card(card, *command)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(r.stderr.splitlines()[0] if command[0] != 'install' else self.status()[2], reason)
        self.assertLess(len(reason), 60)          # the receiver's reply carries 59 characters
        self.assertEqual(changed(before, card.data()), [])

    def test_a_root_partition_somewhere_else(self):
        card = Card(self.dir)
        parts = list(card.parts)
        parts[1] = (ROOT_A[0], ROOT_A[1] - 2048, 'rootfs')
        card.table(parts)
        card.started()
        self.refused(card, "the card's system partition is not where fpvOS put it")

    def test_a_boot_partition_somewhere_else(self):
        card = Card(self.dir)
        parts = list(card.parts)
        parts[2] = (BOOT_FULL[0], 100000, 'boot')
        card.table(parts)
        card.started()
        self.refused(card, "the card's boot partition is not where fpvOS put it")

    def test_another_cards_names(self):
        card = Card(self.dir)
        parts = list(card.parts)
        parts[1] = (*ROOT_A, 'system')
        card.table(parts)
        self.refused(card, 'not an fpvOS card as this update knows it')

    def test_a_partition_in_the_second_roots_place(self):
        card = Card(self.dir)
        card.table(card.parts + [(ROOT_B[0] + 2048, 4096, 'mine')])
        card.started()
        self.refused(card, 'partition 5 is where the update would go')

    def test_recordings_made_right_after_the_first_root(self):
        """An early card whose recordings partition took the gap."""
        card = Card(self.dir)
        parts = list(card.parts)
        parts[3] = (ROOT_B[0], ROOT_B[1], 'dvr')
        card.table(parts)
        card.started()
        self.refused(card, 'partition 4 is where the update would go')

    def test_a_card_that_never_started(self):
        """Its backup table is still where the image ended, not at the card's end."""
        card = Card(self.dir)
        card.table(card.parts, alternate=P4_START + 8192)
        self.refused(card, 'start the goggles once with this card, then update')

    def test_no_whole_table_at_all(self):
        card = Card(self.dir)
        card.put(1, bytes(SECTOR))
        card.put(LAST, bytes(SECTOR))
        self.refused(card, "the card's partition table is damaged")

    def test_fpvos_running_from_somewhere_else(self):
        for args in ('root=/dev/mmcblk0p2 rw', 'root=/dev/mmcblk1p22 rw', 'xroot=/dev/mmcblk1p2', ''):
            with self.subTest(args=args):
                card = Card(self.dir)
                card.cmdline.write_text(args + '\n')
                self.refused(card, "fpvOS is not running from this card's second partition")

    def test_a_running_boot_image_that_reaches_into_the_second_slot(self):
        big = System('2026.12.big', gpt_argument=False)
        big.fit = fit({'kernel': b'k', 'resource': b'bootargs = "' + ARGS.encode() + b'";'})
        tree = bytearray(big.fit)
        # its last image placed past the first 32 MB
        at = tree.index(struct.pack('>I', len(b'bootargs = "' + ARGS.encode() + b'";')))
        struct.pack_into('>I', tree, at + 12 + 4, 40 * MB)
        card = Card(self.dir)
        card.put(BOOT_FULL[0], bytes(tree))
        self.refused(card, "the card's boot image is not one this update can keep")

    def test_a_card_too_small(self):
        card = Card(self.dir)
        with open(card.path, 'r+b') as f:
            f.truncate(P4_START * SECTOR)
        self.refused(card, 'the card is too small')

    def bundle(self, **parts):
        made = card_bundle.parts(NEW.fit, NEW.root, NEW.version)
        made.update(parts)
        with tempfile.TemporaryDirectory(dir=self.dir) as tmp:
            for name, data in made.items():
                (Path(tmp) / name).write_bytes(data)
            data = bytearray(PACKAGE.build(Path(tmp), BOARD, NEW.version))
        return data

    def refused_update(self, data, reason, boots=OLD):
        card = Card(self.dir)
        path = self.stage / 'package.fwu'
        path.write_bytes(data)
        tables = card.tables()
        r = self.run_card(card, 'install', str(path))
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(self.status(), (0, -1, reason))
        self.assertEqual(card.tables(), tables)
        self.assertIs(card.started(), boots)
        return card

    def test_an_update_for_another_board(self):
        data = self.bundle()
        struct.pack_into('<I', data, 12, 485)
        struct.pack_into('<I', data, 508, 0)
        struct.pack_into('<I', data, 508, zlib.crc32(data[:512]))
        self.refused_update(data, 'not an update for this unit')

    def test_a_damaged_part(self):
        for name, at in (('manifest', 512 + 5), ('boot.fit', 512 + 4096), ('rootfs.xz', -100)):
            with self.subTest(name):
                data = self.bundle()
                data[at] ^= 1
                self.refused_update(data, f'the update file is damaged ({name})')

    def test_a_manifest_of_another_system(self):
        other = card_bundle.parts(NEWER.fit, NEWER.root, NEWER.version)['manifest']
        self.refused_update(self.bundle(manifest=other), "the update's manifest does not match its parts")
        self.refused_update(self.bundle(manifest=b'fpvos-card-update 2\n'),
                            "the update's manifest is not one this fpvOS reads")

    def test_a_boot_image_that_is_not_a_whole_fit(self):
        for boot in (NEW.fit[:-1], NEW.fit + b'\0' * 512, b'\0' * 4096):
            with self.subTest(len(boot)):
                manifest = card_bundle.parts(NEW.fit, NEW.root, NEW.version)['manifest'].decode().splitlines()
                manifest[2] = f'boot-size {len(boot)}'
                manifest[3] = f'boot-sha256 {hashlib.sha256(boot).hexdigest()}'
                data = self.bundle(**{'manifest': ('\n'.join(manifest) + '\n').encode(), 'boot.fit': boot})
                self.refused_update(data, "the update's boot image is not a whole FIT")

    def test_a_boot_image_whose_tree_names_a_property_outside_itself(self):
        """Found by the audit: a property's name offset that wraps 32 bits
        when added to the strings' own passed the bound, and the check read
        4 GiB past the tree: it died there, or took what it found for the
        name. Every hash of this update agrees."""
        total, structs, strings = struct.unpack_from('>III', NEW.fit, 4)
        at = structs + 8                          # the root node's first property
        self.assertEqual(struct.unpack_from('>I', NEW.fit, at)[0], 3)
        card = Card(self.dir)
        before = card.data()
        for name in ((1 << 32) - strings, (1 << 32) - strings + 1, 0xffffffff, total - strings):
            with self.subTest(name):
                boot = bytearray(NEW.fit)
                struct.pack_into('>I', boot, at + 8, name)
                manifest = card_bundle.parts(NEW.fit, NEW.root, NEW.version)['manifest'].decode().splitlines()
                manifest[3] = f'boot-sha256 {hashlib.sha256(boot).hexdigest()}'
                data = self.bundle(**{'manifest': ('\n'.join(manifest) + '\n').encode(), 'boot.fit': bytes(boot)})
                (self.dir / 'wrapped.fwu').write_bytes(data)
                r = self.run_card(card, 'verify', str(self.dir / 'wrapped.fwu'))
                self.assertEqual((r.returncode, r.stderr.splitlines()[:1]),
                                 (1, ["the update's boot image is not a whole FIT"]))
        self.assertEqual(changed(before, card.data()), [])

    def test_a_system_too_large_for_the_second_root(self):
        manifest = card_bundle.parts(NEW.fit, NEW.root, NEW.version)['manifest'].decode()
        manifest = manifest.replace(f'root-size {len(NEW.root)}', f'root-size {(ROOT_B[1] + 1) * SECTOR}')
        self.refused_update(self.bundle(manifest=manifest.encode()),
                            "the update's system is too large for the card's second slot")

    def test_a_system_not_packed_as_xz(self):
        self.refused_update(self.bundle(**{'rootfs.xz': NEW.root[:65536]}),
                            "the update's system is not packed as this fpvOS unpacks it")

    def test_a_packed_system_cut_short(self):
        """Its parts' hashes agree, so it gets as far as unpacking: into the
        spare slot only."""
        packed = card_bundle.parts(NEW.fit, NEW.root, NEW.version)['rootfs.xz']
        card = self.refused_update(self.bundle(**{'rootfs.xz': packed[:len(packed) // 2]}),
                                   "the update's system did not unpack")
        self.assertEqual(card.get(ROOT_A[0], len(OLD.root)), OLD.root)

    def test_a_system_that_is_not_what_the_manifest_says(self):
        other = bytearray(NEW.root)
        other[70000] ^= 1
        packed = lzma.compress(bytes(other), format=lzma.FORMAT_XZ, check=lzma.CHECK_CRC32)
        self.refused_update(self.bundle(**{'rootfs.xz': packed}), "the update's system is not what its manifest says")
        longer = lzma.compress(NEW.root + bytes(SECTOR), format=lzma.FORMAT_XZ, check=lzma.CHECK_CRC32)
        self.refused_update(self.bundle(**{'rootfs.xz': longer}),
                            "the update's system is not the size its manifest says")

    def test_verify_reads_and_writes_nothing(self):
        card = Card(self.dir)
        before = card.data()
        r = self.run_card(card, 'verify', str(self.packages[NEW.version]))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(NEW.version, r.stdout)
        data = self.bundle()
        data[-100] ^= 1
        (self.dir / 'bad.fwu').write_bytes(data)
        r = self.run_card(card, 'verify', str(self.dir / 'bad.fwu'))
        self.assertEqual((r.returncode, r.stderr.splitlines()[0]), (1, 'the update file is damaged (rootfs.xz)'))
        self.assertEqual(changed(before, card.data()), [])


class OverUsb(CardCase):
    """The whole of the goggle's side as the Companion meets it: the receiver
    on a serial port, the board's own helper, the card."""

    def setUp(self):
        super().setUp()
        self.card = Card(self.dir)
        self.init = self.dir / 'init.d'
        self.init.mkdir()
        for name in ('S70kestrel', 'S75analogascention'):
            script = self.init / name
            script.write_text(f'#!/bin/sh\necho "{name} $1" >> "{self.dir / "init-calls"}"\n')
            script.chmod(0o755)
        self.helper = self.dir / 'helper'
        environment = self.environ(self.card, FPVOS_UPDATE_CARD=str(self.exe), FPVOS_UPDATE_RUN=str(self.stage),
                                   FPVOS_UPDATE_INIT=str(self.init))
        exports = ''.join(f"export {key}='{value}'\n" for key, value in environment.items() if key.startswith('FPVOS_'))
        self.helper.write_text('#!/bin/sh\n' + exports + f'exec sh "{BACKEND / "update-helper"}" "$@"\n')
        self.helper.chmod(0o755)
        self.master, self.slave = pty.openpty()
        tty.setraw(self.master)
        tty.setraw(self.slave)
        self.process = subprocess.Popen([str(self.exe), 'receive', os.ttyname(self.slave), str(self.stage),
                                         str(self.helper)], env=self.environ(self.card))
        self.client = CLIENT.Client(self.master, BOARD, timeout=20)
        self.client.info()

    def tearDown(self):
        self.process.terminate()
        self.process.wait(timeout=5)
        os.close(self.master)
        os.close(self.slave)

    def banks(self):
        body = self.client.exchange(0xd3)
        self.assertEqual(struct.unpack_from('<i', body)[0], 0, body)
        return body[4:].decode()

    def test_it_says_it_updates_and_from_which_slots(self):
        self.assertEqual(self.banks(), 'keeps-stock 1\ncard-update 1\nroot A\nboot X\n')

    def test_an_update_from_first_request_to_the_restart(self):
        result = self.client.verify(self.packages[NEW.version], install=True)
        self.assertEqual((result['state'], result['progress'], result['detail']),
                         (4, 100, 'installed: restart to run it'))
        # the receiver app was stopped before the card was written
        self.assertEqual((self.dir / 'init-calls').read_text(), 'S75analogascention stop\nS70kestrel stop\n')
        self.assertIs(self.card.started(), NEW)
        self.assertEqual(self.card.kept('B'), ROOT_A[0])
        self.assertEqual(self.banks(), 'keeps-stock 1\ncard-update 1\nroot B\nboot Y\n')
        # what the new system reports as installed is this file
        self.assertEqual(result['sha256'], hashlib.sha256(self.packages[NEW.version].read_bytes()).hexdigest())

    def test_checked_only_writes_nothing(self):
        before = self.card.data()
        result = self.client.verify(self.packages[NEW.version])
        self.assertEqual(result['state'], 2)
        self.assertEqual(changed(before, self.card.data()), [])

    def test_a_card_it_cannot_update_says_why_and_answers_no_slots(self):
        parts = list(self.card.parts)
        parts[3] = (ROOT_B[0], ROOT_B[1], 'dvr')
        self.card.table(parts)
        self.card.started()
        with self.assertRaisesRegex(ValueError, 'partition 4 is where the update would go'):
            self.client.clean()
        self.assertFalse((self.dir / 'init-calls').exists())      # the receiver app keeps running
        self.assertEqual(self.client.info()['detail'], 'normal mode')
        body = self.client.exchange(0xd3)
        self.assertNotEqual(struct.unpack_from('<i', body)[0], 0)

    def test_a_damaged_update_fails_with_its_reason_and_the_card_starts_as_before(self):
        # a boot image whose hash the header carries, but not the manifest
        made = card_bundle.parts(NEW.fit, NEW.root, NEW.version)
        made['boot.fit'] = b'\0' * 4096
        with tempfile.TemporaryDirectory(dir=self.dir) as tmp:
            for name, part in made.items():
                (Path(tmp) / name).write_bytes(part)
            data = PACKAGE.build(Path(tmp), BOARD, NEW.version)
        (self.dir / 'bad.fwu').write_bytes(data)
        with self.assertRaisesRegex(RuntimeError, "manifest does not match its parts"):
            self.client.verify(self.dir / 'bad.fwu', install=True)
        self.assertIs(self.card.started(), OLD)

    def test_a_failed_update_brings_the_picture_back(self):
        """Found on the goggles: the app was stopped for the update, the
        update failed, and the screen stayed dark until a restart."""
        made = card_bundle.parts(NEW.fit, NEW.root, NEW.version)
        made['boot.fit'] = b'\0' * 4096
        with tempfile.TemporaryDirectory(dir=self.dir) as tmp:
            for name, part in made.items():
                (Path(tmp) / name).write_bytes(part)
            (self.dir / 'bad.fwu').write_bytes(PACKAGE.build(Path(tmp), BOARD, NEW.version))
        with self.assertRaises(RuntimeError):
            self.client.verify(self.dir / 'bad.fwu', install=True)
        self.assertEqual((self.dir / 'init-calls').read_text(),
                         'S75analogascention stop\nS70kestrel stop\nS70kestrel start\nS75analogascention start\n')
        self.assertFalse((self.stage / 'clean').exists())
        # the next try starts over and goes through
        result = self.client.verify(self.packages[NEW.version], install=True)
        self.assertEqual(result['state'], 4)
        self.assertIs(self.card.started(), NEW)
        self.assertEqual((self.dir / 'init-calls').read_text().splitlines()[-2:],
                         ['S75analogascention stop', 'S70kestrel stop'])


class Keep(unittest.TestCase):
    """fpvos-update-keep: what an update carries into the new system."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.old, self.new = Path(temp.name) / 'old', Path(temp.name) / 'new'
        for root in (self.old, self.new):
            (root / 'etc/kestrel').mkdir(parents=True)
            shutil.copyfile(BACKEND / 'keep.list', root / 'etc/fpvos-update-keep')
        self.put(self.old, 'etc/kestrel/kestrel-gnd.yaml', 'channel: 5\n')
        self.put(self.old, 'etc/kestrel/time.conf', 'ZONE=1\n')
        self.put(self.old, 'etc/kestrel/ar_areas/field.json', '{"gates": 3}\n')
        self.put(self.old, 'etc/kestrel/background.png', 'the old picture')
        self.put(self.old, 'factory/user_cfg.json', '{"pair": "made-up"}\n')
        self.put(self.old, 'var/lib/kestrel/peer', 'made-up peer\n')
        self.put(self.old, 'etc/fpvos/wifi-ap', 'SSID=made-up\n')
        self.put(self.old, 'etc/dropbear/dropbear_ed25519_host_key', 'made-up host key', 0o600)
        self.put(self.old, 'root/.ssh/authorized_keys', 'ssh-ed25519 made-up\n', 0o600)
        self.put(self.old, 'etc/passwd', 'old passwd\n')
        self.put(self.new, 'etc/kestrel/kestrel-gnd.yaml', 'channel: 1\n')
        self.put(self.new, 'etc/kestrel/new-default.conf', 'new\n')
        self.put(self.new, 'etc/kestrel/background.png', 'the new picture')
        self.put(self.new, 'etc/passwd', 'new passwd\n')
        self.put(self.new, 'etc/fpvos-version', '2026.12.new\n')

    def put(self, root, path, text, mode=0o644):
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
        file.chmod(mode)

    def keep(self):
        return subprocess.run(['sh', str(BACKEND / 'keep-settings'), str(self.old), str(self.new)],
                              capture_output=True, text=True)

    def test_settings_pairing_wifi_and_keys_go_across(self):
        r = self.keep()
        self.assertEqual(r.returncode, 0, r.stderr)
        for path in ('etc/kestrel/kestrel-gnd.yaml', 'etc/kestrel/time.conf', 'etc/kestrel/ar_areas/field.json',
                     'factory/user_cfg.json', 'var/lib/kestrel/peer', 'etc/fpvos/wifi-ap',
                     'etc/dropbear/dropbear_ed25519_host_key', 'root/.ssh/authorized_keys'):
            with self.subTest(path):
                self.assertEqual((self.new / path).read_bytes(), (self.old / path).read_bytes())
        self.assertEqual((self.new / 'root/.ssh/authorized_keys').stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.new / 'etc/dropbear/dropbear_ed25519_host_key').stat().st_mode & 0o777, 0o600)

    def test_a_folder_the_fresh_image_has_as_a_link(self):
        """The image's /etc/dropbear is a link into /var/run until dropbear's
        first start makes it a folder: the pilot's folder takes its place
        (found on the goggles, where the first update stopped here)."""
        (self.new / 'etc/dropbear').symlink_to('/var/run/dropbear')
        r = self.keep()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((self.new / 'etc/dropbear').is_symlink())
        self.assertEqual((self.new / 'etc/dropbear/dropbear_ed25519_host_key').read_text(), 'made-up host key')
        self.assertEqual((self.new / 'etc/kestrel/time.conf').read_text(), 'ZONE=1\n')

    def test_a_link_the_running_system_still_has_stays_a_link(self):
        shutil.rmtree(self.old / 'etc/dropbear')
        for root in (self.old, self.new):
            (root / 'etc/dropbear').symlink_to('/var/run/dropbear')
        r = self.keep()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(os.readlink(self.new / 'etc/dropbear'), '/var/run/dropbear')

    def test_the_new_system_keeps_what_is_its_own(self):
        self.keep()
        self.assertEqual((self.new / 'etc/kestrel/new-default.conf').read_text(), 'new\n')
        self.assertEqual((self.new / 'etc/kestrel/background.png').read_text(), 'the new picture')
        self.assertEqual((self.new / 'etc/passwd').read_text(), 'new passwd\n')
        self.assertEqual((self.new / 'etc/fpvos-version').read_text(), '2026.12.new\n')
        self.assertEqual([p.name for p in self.new.iterdir() if p.name.startswith('.fpvos-keep')], [])

    def test_a_picture_the_new_system_dropped_is_not_brought_back(self):
        (self.new / 'etc/kestrel/background.png').unlink()
        self.keep()
        self.assertFalse((self.new / 'etc/kestrel/background.png').exists())

    def test_a_video_of_the_pilots_own_goes_across(self):
        """The image has no background video of its own any more, and the
        guide has the pilot put one at this path. The list still named it as
        a file the new system's copy wins for: each update dropped it."""
        self.put(self.old, 'etc/kestrel/background.mp4', 'a made-up video')
        r = self.keep()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.new / 'etc/kestrel/background.mp4').read_text(), 'a made-up video')
        self.assertEqual((self.new / 'etc/kestrel/background.png').read_text(), 'the new picture')

    def test_the_new_systems_list_adds_to_the_old_ones(self):
        self.put(self.old, 'etc/later-thing/state', 'kept\n')
        with open(self.new / 'etc/fpvos-update-keep', 'a') as f:
            f.write('/etc/later-thing\n')
        self.assertEqual(self.keep().returncode, 0)
        self.assertEqual((self.new / 'etc/later-thing/state').read_text(), 'kept\n')

    def test_what_the_old_system_never_had_is_no_error(self):
        shutil.rmtree(self.old / 'root')
        shutil.rmtree(self.old / 'etc/fpvos')
        self.assertEqual(self.keep().returncode, 0)

    def test_links_stay_links(self):
        os.symlink('kestrel-gnd.yaml', self.old / 'etc/kestrel/current')
        self.keep()
        self.assertEqual(os.readlink(self.new / 'etc/kestrel/current'), 'kestrel-gnd.yaml')

    def test_a_list_cannot_reach_outside(self):
        for line in ('/etc/../outside', '/etc//kestrel', '/etc/kestrel;x', '/etc/kes trel'):
            with self.subTest(line):
                (self.new / 'etc/fpvos-update-keep').write_text(line + '\n')
                r = self.keep()
                self.assertNotEqual(r.returncode, 0)
                self.assertIn('bad path', r.stderr)

    def test_no_list_or_no_system_is_a_failure(self):
        (self.old / 'etc/fpvos-update-keep').unlink()
        (self.new / 'etc/fpvos-update-keep').unlink()
        self.assertNotEqual(self.keep().returncode, 0)
        shutil.rmtree(self.new)
        self.new.mkdir()
        self.assertNotEqual(self.keep().returncode, 0)

    def test_the_list_names_what_the_goggle_keeps_its_settings_in(self):
        """Every place kestrel-gnd and fpvOS keep a pilot's choices on the VRX
        Pro's root; recordings and AR mods are on the recordings partition."""
        listed = [line for line in (BACKEND / 'keep.list').read_text().splitlines()
                  if line and not line.startswith('#')]
        for path in ('/etc/kestrel', '/factory/user_cfg.json', '/var/lib/kestrel', '/etc/fpvos', '/etc/dropbear',
                     '/root/.ssh'):
            self.assertIn(path, listed)
        self.assertNotIn('/media/dvr', listed)


class Bundle(unittest.TestCase):
    def test_the_three_parts_and_what_the_manifest_says(self):
        data = card_bundle.build(NEW.fit, NEW.root, NEW.version)
        self.assertEqual(data[:8], b'FPVOSUP1')
        board, size, count = struct.unpack_from('<III', data, 12)
        self.assertEqual((board, size, count), (1448237136, len(data), 3))
        self.assertEqual(data[24:24 + len(NEW.version)].decode(), NEW.version)
        names = [data[96 + 104 * i:96 + 104 * i + 32].rstrip(b'\0').decode() for i in range(3)]
        self.assertEqual(names, ['manifest', 'boot.fit', 'rootfs.xz'])
        sizes = [struct.unpack_from('<I', data, 96 + 104 * i + 32)[0] for i in range(3)]
        manifest = data[512:512 + sizes[0]].decode()
        self.assertEqual(manifest, f'fpvos-card-update 1\nversion {NEW.version}\n'
                         f'boot-size {len(NEW.fit)}\nboot-sha256 {hashlib.sha256(NEW.fit).hexdigest()}\n'
                         f'root-size {len(NEW.root)}\nroot-sha256 {hashlib.sha256(NEW.root).hexdigest()}\n')
        self.assertEqual(data[512 + sizes[0]:512 + sizes[0] + sizes[1]], NEW.fit)
        packed = data[512 + sizes[0] + sizes[1]:]
        self.assertEqual(lzma.decompress(packed), NEW.root)
        # CRC32, the one check busybox's unxz makes
        self.assertEqual(packed[6:8], b'\x00\x01')

    def test_the_same_build_gives_the_same_file(self):
        self.assertEqual(card_bundle.build(NEW.fit, NEW.root, NEW.version),
                         card_bundle.build(NEW.fit, NEW.root, NEW.version))

    def test_what_would_not_fit_or_start_is_refused_at_build_time(self):
        for boot, root, reason in ((NEW.fit[:-1], NEW.root, 'not a whole FIT'),
                                   (b'\0' * 4096, NEW.root, 'not a whole FIT'),
                                   (NEW.fit, NEW.root + b'x', 'not whole sectors'),
                                   (NEW.fit, bytes(len(NEW.root)), 'not ext4'),
                                   (NEW.fit, b'', 'not whole sectors')):
            with self.subTest(reason), self.assertRaisesRegex(ValueError, reason):
                card_bundle.parts(boot, root, NEW.version)
        with self.assertRaisesRegex(ValueError, 'a version'):
            card_bundle.parts(NEW.fit, NEW.root, 'two words')

    def test_the_limits_are_the_cards_slots_and_the_profiles(self):
        """What card.c holds a slot to be, the packer and the image script
        hold too; the profile lets through what fits them."""
        source = (BACKEND / 'card.c').read_text()

        def constant(name):
            return int(re.search(rf'#define {name} (\d+)ULL', source).group(1))
        self.assertEqual((constant('ROOT_A_START'), constant('ROOT_A_SIZE')), ROOT_A)
        self.assertEqual((constant('ROOT_B_START'), constant('ROOT_B_SIZE')), ROOT_B)
        self.assertEqual((constant('BOOT_START'), constant('BOOT_FULL'), constant('BOOT_HALF')),
                         (BOOT_FULL[0], BOOT_FULL[1], BOOT_X[1]))
        self.assertEqual(card_bundle.BOOT_SLOT, BOOT_X[1] * SECTOR)
        self.assertEqual(card_bundle.ROOT_SLOT, ROOT_B[1] * SECTOR)
        script = (ROOT / 'boot/mk-sd-image.sh').read_text()
        layout = {k: int(v) for k, v in re.findall(r'\b(P[123]_START|P[123]_SIZE)=(\d+)', script)}
        self.assertEqual((layout['P2_START'], layout['P2_SIZE']), ROOT_A)
        self.assertEqual(layout['P2_START'] + layout['P2_SIZE'], ROOT_B[0])
        self.assertEqual(layout['P3_START'] - ROOT_B[0], ROOT_B[1])
        self.assertEqual((layout['P3_START'], layout['P3_SIZE']), BOOT_FULL)
        self.assertEqual(BOARD['limits'][1], card_bundle.BOOT_SLOT)
        self.assertLessEqual(BOARD['limits'][2], card_bundle.ROOT_SLOT)
        self.assertLessEqual(sum(BOARD['limits']) + 512, BOARD['bundle_limits'][0])

    def test_new_boot_images_tell_the_kernel_to_take_the_backup_table(self):
        source = (ROOT / 'boot/mkbootchain.py').read_text()
        args = ''.join(re.findall(r'"([^"]*)"', source[source.index('BOOTARGS = ('):source.index('def die')]))
        self.assertIn('root=/dev/mmcblk1p2', args.split())
        self.assertIn('gpt', args.split())


if __name__ == '__main__':
    unittest.main()
