#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""The VRX Pro's update over USB: an FPVOSUP1 bundle of the card's boot image
(the FIT of p3) and its root filesystem, as "fpvos-update card install" on the
goggle takes it (br-external/package/fpvos-update/backends/ascent-vrx-pro).

  manifest    what the two are: sizes and SHA-256 of each as it lands on the card
  boot.fit    boot-sd3.img, whole
  rootfs.xz   rootfs.ext2 packed as the goggle's xz unpacks it (CRC32)

No device access. The same build gives the same bundle.
"""
import argparse
import hashlib
import lzma
from pathlib import Path
import struct
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import package  # noqa: E402
from boards import get_profile  # noqa: E402

BOARD = 'ascent-vrx-pro'
SECTOR = 512
# The card's two spare slots (card.c): the second half of the image's p3, and
# the gap the image leaves between p2 and p3.
BOOT_SLOT = 65536 * SECTOR
ROOT_SLOT = 569344 * SECTOR


def fit_extent(fit):
    """How far a FIT reaches: its tree and every image the tree places after
    itself (data-size with data-offset or data-position). 0: not a FIT."""
    if len(fit) < 40 or struct.unpack_from('>I', fit)[0] != 0xd00dfeed:
        return 0
    total, structs, strings = struct.unpack_from('>III', fit, 4)
    if not 40 <= total <= len(fit) or structs >= total or strings >= total:
        return 0
    base, extent, p, depth, node = (total + 3) & ~3, total, structs, 0, {}

    def placed(node, extent):
        if 'data-size' not in node:
            return extent
        if 'data-position' in node:
            start = node['data-position']
        elif 'data-offset' in node:
            start = base + node['data-offset']
        else:
            raise ValueError
        return max(extent, start + node['data-size'])
    try:
        while p + 4 <= total:
            token = struct.unpack_from('>I', fit, p)[0]
            p += 4
            if token in (1, 2):
                extent, node = placed(node, extent), {}
            if token == 1:
                p = (fit.index(b'\0', p, total) + 4) & ~3
                depth += 1
            elif token == 2:
                depth -= 1
                if depth < 0:
                    return 0
            elif token == 3:
                length, name = struct.unpack_from('>II', fit, p)
                p += 8
                key = fit[strings + name:fit.index(b'\0', strings + name, total)].decode()
                if length == 4 and key in ('data-size', 'data-offset', 'data-position'):
                    node[key] = struct.unpack_from('>I', fit, p)[0]
                p = (p + length + 3) & ~3
            elif token == 9:
                return extent if not depth else 0
            elif token != 4:
                return 0
    except (ValueError, struct.error):
        return 0
    return 0


def parts(boot, root, version):
    """The three components, from the card's boot image and root filesystem."""
    if not version or len(version) > 60 or not version.isascii() or not version.isprintable() or ' ' in version:
        raise ValueError('a version of 1..60 printable ASCII characters, no spaces')
    if fit_extent(boot) != len(boot):
        raise ValueError('the boot image is not a whole FIT')
    if len(boot) > BOOT_SLOT:
        raise ValueError(f'the boot image is {len(boot)} bytes; a boot slot holds {BOOT_SLOT}')
    if not root or len(root) % SECTOR:
        raise ValueError('the root filesystem is not whole sectors')
    if len(root) > ROOT_SLOT:
        raise ValueError(f'the root filesystem is {len(root)} bytes; the second root slot holds {ROOT_SLOT}')
    if root[1080:1082] != b'\x53\xef':
        raise ValueError('the root filesystem is not ext4')
    manifest = ''.join(f'{key} {value}\n' for key, value in (
        ('fpvos-card-update', 1), ('version', version),
        ('boot-size', len(boot)), ('boot-sha256', hashlib.sha256(boot).hexdigest()),
        ('root-size', len(root)), ('root-sha256', hashlib.sha256(root).hexdigest())))
    # busybox's unxz checks CRC32 only; one stream, one block
    packed = lzma.compress(root, format=lzma.FORMAT_XZ, check=lzma.CHECK_CRC32, preset=6)
    return {'manifest': manifest.encode(), 'boot.fit': boot, 'rootfs.xz': packed}


def build(boot, root, version):
    with tempfile.TemporaryDirectory() as tmp:
        for name, data in parts(boot, root, version).items():
            (Path(tmp) / name).write_bytes(data)
        return package.build(Path(tmp), get_profile(BOARD), version)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--version', required=True, help='the fpvOS version (etc/fpvos-version)')
    parser.add_argument('boot', type=Path, help='boot-sd3.img')
    parser.add_argument('root', type=Path, help='rootfs.ext2')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    try:
        payload = build(args.boot.read_bytes(), args.root.read_bytes(), args.version)
    except ValueError as error:
        sys.exit(f'card_bundle: {error}')
    temporary = args.output.with_name(args.output.name + '.new')
    temporary.write_bytes(payload)
    temporary.replace(args.output)
    print(f'{len(payload)} bytes; SHA256 {hashlib.sha256(payload).hexdigest()}')


if __name__ == '__main__':
    main()
