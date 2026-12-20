#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Generate deterministic, compiled-in bootstrap resources (no external archive)."""
import json
from pathlib import Path
import struct
import sys
from board_profile import read_profile


def static_aarch64(data):
    if len(data) < 64 or data[:6] != b'\x7fELF\x02\x01' or struct.unpack_from('<H', data, 18)[0] != 183:
        raise ValueError('bootstrap requires little-endian AArch64 ELF executables')
    offset = struct.unpack_from('<Q', data, 32)[0]
    size, count = struct.unpack_from('<HH', data, 54)
    if size < 56 or not count or offset + size * count > len(data):
        raise ValueError('invalid ELF program headers')
    for i in range(count):
        kind = struct.unpack_from('<I', data, offset + size * i)[0]
        if kind in (2, 3):  # PT_DYNAMIC / PT_INTERP
            raise ValueError('bootstrap executables must be statically linked')


def prepare_script(backend):
    """A backend's bootstrap-ram.sh, as packed (prepare.sh). Boards that share
    one script (a link to another backend's) each give their own values in a
    bootstrap-ram.env: plain NAME=value lines, put right under the script's
    first line."""
    script = (backend / 'bootstrap-ram.sh').read_bytes()
    env = backend / 'bootstrap-ram.env'
    if not env.is_file():
        return script
    values = env.read_bytes()
    first, newline, rest = script.partition(b'\n')
    if not first.startswith(b'#!') or not newline or not values.endswith(b'\n'):
        raise ValueError('bootstrap-ram.sh needs a #! line and bootstrap-ram.env a final newline')
    for line in values.decode('ascii').splitlines():
        name = line.partition('=')[0]
        if not line.startswith('#') and not (name.isidentifier() and name.isupper() and '=' in line):
            raise ValueError(f'bootstrap-ram.env: not NAME=value: {line!r}')
    return first + newline + values + rest


def build(busybox, backend, output, version=None):
    profile = read_profile(backend / "profile.json")
    files = {
        'prepare.sh': (prepare_script(backend), 0o700),
        'root/bin/busybox': (busybox.read_bytes(), 0o700),
        'root/usr/libexec/fpvos-update-backend': ((backend / 'update-helper').read_bytes(), 0o755),
        'root/etc/fpvos-stock-bootstrap': ((profile['hardware'] + '\n').encode('ascii'), 0o600),
    }
    # The build's fpvOS version (scripts/fpvos-version), as every image has it:
    # the bootstrap's updater reports it in FIND_DEVICE (receiver.c), as the
    # installed system and the RAM recovery do; without it, "development".
    if version is not None:
        text = version.read_bytes()
        if not 0 < len(text) <= 64 or not text.endswith(b'\n') or b'\n' in text[:-1]:
            raise ValueError('invalid fpvOS version file')
        files['root/etc/fpvos-version'] = (text, 0o644)
    for destination, source in profile.get('bootstrap_resources', {}).items():
        if destination not in ('root/usr/libexec/p1-loader.ko',
                               'root/usr/share/fpvos-update/boot.sh',
                               'root/usr/share/fpvos-update/clean.sh') or Path(source).name != source:
            raise ValueError('unsupported bootstrap resource')
        files[destination] = ((backend / source).read_bytes(), 0o600)
    static_aarch64(files['root/bin/busybox'][0])
    # Use the packaged BusyBox for every helper command, not stock's libc/tools.
    applets = ('sh', 'awk', 'cat', 'chmod', 'cut', 'id', 'mkdir', 'mktemp', 'readlink',
               'rm', 'sha256sum', 'md5sum', 'sync', 'tr', 'reboot', 'sleep',
               'gzip', 'grep', 'test', 'ip', 'kill', 'stat', 'cmp', 'head', 'tail', 'wc', 'basename', 'dirname', 'cp', 'chroot', 'mount', 'umount', 'mountpoint', 'mknod', 'ln', 'pidof', 'killall', 'seq')
    links = {f'root/bin/{name}': 'busybox' for name in applets}
    links.update({'root/usr/sbin/fpvos-update-receiver': 'fpvos-update',
                  'root/usr/sbin/ar9311-nandctl': 'fpvos-update',
                  'root/usr/libexec/fpvos-update-verify': '../sbin/fpvos-update'})
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(output.suffix + '.tmp')
    try:
        with temporary.open('w') as source:
            source.write('/* Generated bootstrap resources. */\n#include "bootstrap.h"\n')
            entries = []
            for index, (name, (data, mode)) in enumerate(sorted(files.items())):
                if not 0 < len(data) <= 4 * 1024 * 1024:
                    raise ValueError('bootstrap resource outside supported size')
                symbol = f'resource_{index}'
                source.write(f'static const unsigned char {symbol}[] = {{\n')
                for offset in range(0, len(data), 16):
                    source.write(','.join(f'0x{byte:02x}' for byte in data[offset:offset+16]) + ',\n')
                source.write('};\n')
                entries.append(f'{{{json.dumps(name)}, {symbol}, sizeof({symbol}), {mode}}}')
            source.write('const struct fpvos_bootstrap_file fpvos_bootstrap_files[] = {\n' + ',\n'.join(entries) + '\n};\n')
            source.write('const size_t fpvos_bootstrap_file_count = sizeof(fpvos_bootstrap_files)/sizeof(*fpvos_bootstrap_files);\n')
            source.write('const struct fpvos_bootstrap_link fpvos_bootstrap_links[] = {\n')
            for name, destination in sorted(links.items()):
                source.write(f'{{{json.dumps(name)}, {json.dumps(destination)}}},\n')
            source.write('};\nconst size_t fpvos_bootstrap_link_count = sizeof(fpvos_bootstrap_links)/sizeof(*fpvos_bootstrap_links);\n')
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)


if __name__ == '__main__':
    build(*map(Path, sys.argv[1:5]))
