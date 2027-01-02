#!/usr/bin/env python3
"""boot/mk-sd-image.sh refuses a piece that does not fit where it is written,
against the layout the script itself defines, and leaves neither temporary
files nor a half-written image behind when it fails."""
from pathlib import Path
import hashlib
import os
import re
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[4]
SCRIPT = ROOT / 'boot/mk-sd-image.sh'
TEXT = SCRIPT.read_text()
SIZES = {k: int(v) for k, v in re.findall(r'\b(\w+_SIZE|IMG_MB)=(\d+)', TEXT)}
STARTS = {k: int(v) for k, v in re.findall(r'\b(P\d_START)=(\d+)', TEXT)}
GAP = STARTS['P3_START'] - STARTS['P2_START'] - SIZES['P2_SIZE']     # sectors between p2 and p3
P1_OVERHEAD = eval(re.search(r'^P1_OVERHEAD=\$\(\((.*)\)\)$', TEXT, re.M).group(1))

# mtools and sfdisk stood in for, logging; mcopy fails with FAIL_MCOPY set.
# truncate too, for macOS, which has none.
STANDINS = {
    'sfdisk': '#!/bin/sh\ncat > /dev/null\necho "sfdisk $*" >> "$T/calls"\n',
    'mformat': '#!/bin/sh\necho "mformat $*" >> "$T/calls"\n',
    'mmd': '#!/bin/sh\necho "mmd $*" >> "$T/calls"\n',
    'mcopy': '#!/bin/sh\necho "mcopy $*" >> "$T/calls"\n[ -z "$FAIL_MCOPY" ]\n',
    'xz': '#!/bin/sh\necho "xz $*" >> "$T/calls"\n',
    'sha256sum': '#!/usr/bin/env python3\nimport hashlib, sys\n'
                 'print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest() + "  " + sys.argv[1])\n',
    'truncate': '#!/usr/bin/env python3\nimport sys\n'
                'n = sys.argv[2]; m = {"M": 1 << 20}.get(n[-1], 1)\n'
                'open(sys.argv[3], "ab").truncate(int(n.rstrip("M")) * m)\n',
}


class Image(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup); self.d = Path(temp.name)
        for sub in ('bin', 'images', 'tmp'):
            (self.d / sub).mkdir()
        for name, text in STANDINS.items():
            p = self.d / 'bin' / name; p.write_text(text); p.chmod(0o755)
        self.out = self.d / 'sdcard.img'
        for name, size in (('uboot-patched.bin', 4096), ('boot-sd3.img', 8192), ('Image', 65536),
                           ('rk3568-pro-patched.dtb', 1024), ('rootfs.ext2', 1 << 20)):
            self.piece(name, size)

    def piece(self, name, size):
        with open(self.d / 'images' / name, 'wb') as f:      # sparse
            f.truncate(size)
        if name == 'Image':   # the boot chain, rebuilt with it: the FIT boots this kernel
            self.fit_kernel(self.d / 'images' / 'Image')

    def fit_kernel(self, image):
        digest = hashlib.sha256(Path(image).read_bytes()).hexdigest()
        (self.d / 'images' / 'boot-sd3.img.kernel-sha256').write_text(digest + '\n')

    def build(self, **env):
        # UPDATE=: no update over USB made of these empty pieces (test_update_over_usb does)
        e = dict(os.environ, PATH=f'{self.d}/bin:/usr/bin:/bin', T=str(self.d), TMPDIR=str(self.d / 'tmp'),
                 BR_IMAGES=str(self.d / 'images'), OUT=str(self.out), COMPRESS='0', **{'UPDATE': '', **env})
        r = subprocess.run(['bash', str(SCRIPT)], env=e, capture_output=True, text=True)
        self.err = r.stderr
        self.assertEqual(list((self.d / 'tmp').iterdir()), [], 'temporary files left behind')
        return r.returncode

    def assertRefused(self, what):
        self.assertNotEqual(self.build(), 0)
        self.assertIn(f'TOO BIG: {what}', self.err)
        self.assertFalse(self.out.exists())

    def test_pieces_that_fit_make_an_image(self):
        self.assertEqual(self.build(), 0, self.err)
        self.assertEqual(self.out.stat().st_size, SIZES['IMG_MB'] << 20)

    def test_the_loader_is_where_the_goggles_first_stage_looks(self):
        """Caddx's first stage, in the goggle's flash, reads a partition named
        "uboot" if there is one, and sector 0x4000 if there is none."""
        names = re.findall(r'^start=.*name="(\w+)"$', TEXT, re.M)
        self.assertEqual(names, ['bootfat', 'rootfs', 'boot'])
        loader = b'the patched loader'
        (self.d / 'images' / 'uboot-patched.bin').write_bytes(loader)
        self.assertEqual(self.build(), 0, self.err)
        with open(self.out, 'rb') as f:
            f.seek(0x4000 * 512)
            self.assertEqual(f.read(len(loader)), loader)

    def test_a_piece_exactly_its_places_size_fits(self):
        self.piece('boot-sd3.img', SIZES['P3_SIZE'] // 2 * 512)
        self.piece('uboot-patched.bin', SIZES['LOADER_SIZE'] * 512)
        self.piece('rootfs.ext2', GAP * 512)
        self.assertEqual(self.build(), 0, self.err)

    def test_a_fit_booting_another_kernel_is_refused(self):
        # The kernel rebuilt, the boot chain not: the FIT boots the old one.
        with open(self.d / 'images' / 'Image', 'r+b') as f:
            f.write(b'a newer kernel')
        self.assertNotEqual(self.build(), 0)
        self.assertIn('boots another kernel than images/Image', self.err)
        self.assertFalse(self.out.exists())
        self.assertNotIn('sfdisk', (self.d / 'calls').read_text() if (self.d / 'calls').exists() else '')

    def test_rootfs_larger_than_p2(self):
        self.piece('rootfs.ext2', SIZES['P2_SIZE'] * 512 + 1)
        self.assertRefused('rootfs.ext2')

    def test_rootfs_larger_than_the_second_roots_gap(self):
        """An update over USB writes the root into the gap between p2 and p3
        (fpvos-update's card.c): a root that only fits p2 could never be one."""
        self.piece('rootfs.ext2', GAP * 512 + 512)
        self.assertRefused('rootfs.ext2')
        self.assertIn('the second root', self.err)

    def test_fit_larger_than_half_of_p3(self):
        """The other half of p3 is the second boot image's."""
        self.piece('boot-sd3.img', SIZES['P3_SIZE'] // 2 * 512 + 1)
        self.assertRefused('boot-sd3.img')

    def test_update_over_usb(self):
        """The same FIT and root filesystem as an update, under the version's name."""
        # the smallest FIT there is, and a root with ext4's mark
        tree = struct.pack('>IIII', 1, 0, 2, 9)
        fit = struct.pack('>10I', 0xd00dfeed, 76, 56, 72, 40, 17, 16, 0, 4, 16) + bytes(16) + tree + b'x\0\0\0'
        (self.d / 'images' / 'boot-sd3.img').write_bytes(fit)
        root = bytearray(4096)
        root[1080:1082] = b'\x53\xef'
        (self.d / 'images' / 'rootfs.ext2').write_bytes(root)
        (self.d / 'version').write_text('2026.12.test1\n')
        update = self.d / 'images' / 'fpvos-ascent-vrxpro.fwu'
        for name, text in (('readlink', '#!/usr/bin/env python3\nimport os, sys\nprint(os.path.realpath(sys.argv[-1]))\n'),):
            p = self.d / 'bin' / name; p.write_text(text); p.chmod(0o755)
        self.assertEqual(self.build(UPDATE=str(update), VERSION_FILE=str(self.d / 'version')), 0, self.err)
        named = self.d / 'images' / 'fpvos-ascent-vrxpro-2026.12.test1.fwu'
        self.assertTrue(named.is_file())
        self.assertEqual(os.readlink(update), named.name)
        data = named.read_bytes()
        self.assertEqual(data[:8], b'FPVOSUP1')
        self.assertEqual(struct.unpack_from('<I', data, 12)[0], 1448237136)
        self.assertEqual(data[24:37], b'2026.12.test1')
        self.assertIn(fit, data)

    def test_no_update_of_a_boot_image_that_is_no_fit(self):
        self.assertNotEqual(self.build(UPDATE=str(self.d / 'images' / 'x.fwu')), 0)
        self.assertIn('not a whole FIT', self.err)
        self.assertFalse((self.d / 'images' / 'x.fwu').exists())

    def test_loader_larger_than_its_area(self):
        self.piece('uboot-patched.bin', SIZES['LOADER_SIZE'] * 512 + 1)
        self.assertRefused('uboot-patched.bin')

    def test_kernel_and_dtb_larger_than_p1(self):
        self.piece('Image', SIZES['P1_SIZE'] * 512 - P1_OVERHEAD)
        self.assertRefused('Image + rk3568-pro.dtb')

    def test_a_failure_halfway_cleans_up(self):
        self.out.write_text('an image from an earlier build')
        self.assertNotEqual(self.build(FAIL_MCOPY='1'), 0)
        self.assertFalse(self.out.exists())


if __name__ == '__main__':
    unittest.main()
