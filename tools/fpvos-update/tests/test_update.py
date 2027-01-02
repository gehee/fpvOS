# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise receiver framing/state with a PTY, including corrupt/interrupted uploads."""
import hashlib
import json
import importlib.util
import os
from pathlib import Path
import pty
import shutil
import select
import struct
import subprocess
import tempfile
import threading
import time
import tty
import unittest
import sys
import zlib

ROOT = Path(__file__).resolve().parents[3]
PKG = ROOT / 'br-external/package/fpvos-update'
SRC = PKG / 'src'
BACKEND = PKG / 'backends/ascent-vrx'
sys.path.insert(0, str(ROOT / 'tools/fpvos-update'))
from boards import get_profile
BOARD = get_profile('ascent-vrx')

def compile_framework(destination):
    profile = destination / 'profile.c'
    subprocess.run([sys.executable, str(PKG / 'generate-profile.py'), str(BACKEND / 'profile.json'), str(profile)], check=True)
    for name in ('receiver', 'verify'):
        files = [str(SRC / f'{name}.c'), str(profile)]
        if name == 'verify':
            files.append(str(BACKEND / 'images.c'))
        subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-O2', f'-DCLEAN_BOOT_MARKER="{destination / "clean-boot"}"',
                        f'-DUSB_MODE_FILE="{destination / "usb-mode"}"', f'-DLOCATION_FILE="{destination / "location"}"', f'-DCLOCK_FILE="{destination / "clock"}"', f'-DRTC_DEVICE="{destination / "rtc"}"', f'-DSTOCK_ROOT_FILE="{destination / "stock-root"}"', f'-DVERSION_FILE="{destination / "fpvos-version"}"', f'-DSYS_CLASS_DIR="{destination / "sys-class"}"', f'-DUNIT_TREE_FILE="{destination / "compatible"}"', f'-DCONFIG_DIR="{destination / "config"}"', '-DCONFIG_WAIT_MS=800', '-I'+str(SRC), *files, '-o', str(destination/name)], check=True)


def compile_receiver(destination, name, *flags, sources=()):
    """A receiver built as compile_framework's, with test-only FLAGS and SOURCES."""
    subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-O2', f'-DCLEAN_BOOT_MARKER="{destination / "clean-boot"}"',
                    f'-DUSB_MODE_FILE="{destination / "usb-mode"}"', f'-DLOCATION_FILE="{destination / "location"}"', f'-DCLOCK_FILE="{destination / "clock"}"', f'-DRTC_DEVICE="{destination / "rtc"}"', f'-DSTOCK_ROOT_FILE="{destination / "stock-root"}"', f'-DVERSION_FILE="{destination / "fpvos-version"}"', f'-DSYS_CLASS_DIR="{destination / "sys-class"}"', f'-DUNIT_TREE_FILE="{destination / "compatible"}"',
                    f'-DCONFIG_DIR="{destination / "config"}"', '-DCONFIG_WAIT_MS=800',
                    *flags, '-I'+str(SRC), str(SRC / 'receiver.c'), str(destination / 'profile.c'),
                    *map(str, sources), '-o', str(destination / name)], check=True)
    return destination / name


# A board's destination hook (the Lite's kind): a refusal leaves the flags as
# they were.
DESTINATION_HOOK = r'''
#include <string.h>
int fpvos_board_destination(const unsigned char path[128], int *install, int *self_reboot)
{
	if (!memcmp(path, "/tmp/pc/fpvos.fwu", 18)) { *install = 1; *self_reboot = 0; return 1; }
	if (!memcmp(path, "/tmp/pc/fpvos.verify", 21)) { *install = 0; *self_reboot = 0; return 1; }
	return 0;
}
'''


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f'tools/fpvos-update/{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CLIENT, PACKAGE = load('client'), load('package')


def uimage(data, kind, comp, address):
    h = bytearray(64)
    struct.pack_into('>7I4B', h, 0, 0x27051956, 0, 0, len(data), address, address,
                     zlib.crc32(data), 5, 22, kind, comp)
    struct.pack_into('>I', h, 4, zlib.crc32(h))
    return bytes(h) + data


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory()
        cls.bin = Path(cls.build.name)
        compile_framework(cls.bin)

    VARIANTS = dict(idle=(['-DTRANSFER_IDLE_SECONDS=1'], False), gap=(['-DREFRESH_GAP_US=300000'], False),
                    hook=([], True), dvr=(['-DDVR_ANY_FOLDER', '-DKESTREL_SETTINGS="{bin}/kestrel-gnd.yaml"'], False),
                    report=(['-DREPORT_ROOT="{bin}/report-root"', '-DREPORT_DIR="{bin}/report-made"',
                             '-DREPORT_DIAG="{bin}/fake-diag"', '-DREPORT_DMESG="{bin}/fake-dmesg"',
                             '-DREPORT_RUN_SECONDS=1', '-DREPORT_MADE_MAX=4096'], False))

    def variant(self, name):
        """A test build of the receiver (built once, beside the class's own)."""
        path = self.bin / f'receiver-{name}'
        if not path.exists():
            flags, hook = self.VARIANTS[name]
            sources = []
            if hook:
                sources.append(self.bin / 'hook.c')
                sources[0].write_text(DESTINATION_HOOK)
            compile_receiver(self.bin, path.name, *(f.replace('{bin}', str(self.bin)) for f in flags), sources=sources)
        return path

    def restart(self, variant=None):
        """The receiver again on the same port and staging (VARIANT: a test build)."""
        arguments = list(self.process.args)
        self.process.terminate()
        self.process.wait(timeout=3)
        if variant:
            arguments[0] = str(self.variant(variant))
        self.process = subprocess.Popen(arguments)
        self.client.info()

    @classmethod
    def tearDownClass(cls):
        cls.build.cleanup()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)
        self.master, slave = pty.openpty()
        tty.setraw(self.master)
        tty.setraw(slave)
        helper = self.dir / 'helper'
        helper.write_text('#!/bin/sh\nprintf "%s\\n" "$1" >> "' + str(self.dir / 'calls') + '"\n')
        helper.chmod(0o700)
        stage = self.dir / 'stage'
        stage.mkdir(mode=0o700)
        self.process = subprocess.Popen([str(self.bin / 'receiver'), os.ttyname(slave), str(stage), str(helper)])
        self.slave = slave
        self.client = CLIENT.Client(self.master, BOARD, timeout=2)
        self.client.info()

    def tearDown(self):
        self.process.terminate()
        self.process.wait(timeout=3)
        os.close(self.master)
        os.close(self.slave)
        (self.bin / "clean-boot").unlink(missing_ok=True)
        (self.bin / "location").unlink(missing_ok=True)
        (self.bin / "fpvos-version").unlink(missing_ok=True)
        shutil.rmtree(self.bin / "sys-class", ignore_errors=True)
        self.temp.cleanup()

    def start(self, data, destination=CLIENT.VERIFY_DESTINATION, md5=None):
        self.client.clean()
        self.client.ack(0x72)
        self.client.ack(0x73, struct.pack('<64sii128s128s',
                        (md5 or hashlib.md5(data).hexdigest()).encode(), len(data), 1,
                        destination.encode(), b'host'))

    def test_full_transfer_reports_verified_not_installed(self):
        data = os.urandom(2 * 1024 * 1024 + 123)
        path = self.dir / 'test.fwu'
        path.write_bytes(data)
        result = self.client.verify(path)
        self.assertFalse(result['installed'])
        self.assertEqual(result['state'], 2)
        self.assertEqual((self.dir / 'stage/package.fwu').read_bytes(), data)
        self.assertEqual((self.dir / 'calls').read_text(), 'clean\nverify\n')

    def test_missing_md5_helper_is_not_reported_as_data_corruption(self):
        arguments = self.process.args
        self.process.terminate(); self.process.wait(timeout=3)
        self.process = subprocess.Popen(arguments, env={**os.environ, 'PATH':'/no-host-path-inside-chroot'})
        self.client.info()
        self.start(b'valid transfer', destination=CLIENT.DESTINATION)
        self.client.ack(0x74, b'valid transfer')
        with self.assertRaisesRegex(ValueError, 'MD5 helper failed'):
            self.client.ack(0x75)
        self.assertEqual((self.dir/'calls').read_text(), 'clean\n')
        self.assertFalse((self.dir/'stage/package.fwu').exists())

    def test_install_worker_and_failure(self):
        helper = self.dir / 'helper'
        status = self.dir / 'stage/status'
        data = self.dir / 'test.fwu'
        data.write_bytes(b'test worker')
        helper.write_text(f'#!/bin/sh\nif [ "$1" = install ]; then\nsleep .1\necho "100 4 installed" > "{status}"\nfi\n')
        result = self.client.verify(data, install=True)
        self.assertTrue(result['installed'])
        self.assertEqual(result['state'], 4)
        helper.write_text(f'#!/bin/sh\nif [ "$1" = install ]; then\necho "0 -2 restoration failed" > "{status}"\nexit 1\nfi\n')
        with self.assertRaisesRegex(RuntimeError, 'restoration failed'):
            self.client.verify(data, install=True)
        with self.assertRaisesRegex(ValueError, 'blocked'):
            self.client.ack(3, b'reboot' + bytes(26))
        with self.assertRaisesRegex(ValueError, 'restoration failed'):
            self.client.clean()
        self.assertTrue((self.dir / 'stage/package.fwu').exists())
        arguments = self.process.args
        self.process.terminate()
        self.process.wait(timeout=3)
        self.process = subprocess.Popen(arguments)
        with self.assertRaisesRegex(ValueError, 'blocked'):
            self.client.ack(3, b'reboot' + bytes(26))
        self.assertTrue((self.dir / 'stage/package.fwu').exists())

    def test_worker_completes_after_receiver_termination(self):
        helper = self.dir / 'helper'
        status = self.dir / 'stage/status'
        helper.write_text(f'#!/bin/sh\nif [ "$1" = install ]; then\nsleep .3\necho "100 4 installed" > "{status}"\nfi\n')
        self.start(b'payload', destination=CLIENT.DESTINATION)
        self.client.ack(0x74, b'payload')
        self.client.ack(0x75)
        self.process.terminate()
        self.process.wait(timeout=3)
        self.assertEqual(status.read_text().strip(), '100 4 installed')

    def test_receiver_accepts_legacy_transfer_destination(self):
        self.start(b'abcd', destination=BOARD['legacy_destination'] + '.verify')
        self.client.ack(0x74, b'abcd')
        self.client.ack(0x75)
        self.assertEqual((self.dir / 'stage/package.fwu').read_bytes(), b'abcd')

    def test_board_bundle_limit_is_checked_before_staging(self):
        self.client.clean()
        limit = max(BOARD['bundle_limits'])
        for size in (limit+1, 60*1024*1024):
            self.client.ack(0x72)
            with self.assertRaisesRegex(ValueError, 'invalid size'):
                self.client.ack(0x73, struct.pack('<64sii128s128s', b'0'*32,
                                size, 1, CLIENT.DESTINATION.encode(), b'host'))
            self.assertFalse((self.dir / 'stage/package.fwu').exists())
        # Exactly at the limit is accepted without sending/allocating the payload.
        self.client.ack(0x73, struct.pack('<64sii128s128s', b'0'*32,
                        limit, 1, CLIENT.DESTINATION.encode(), b'host'))
        self.assertEqual((self.dir / 'stage/package.fwu').stat().st_size, 0)

    def test_install_delegates_validation_to_transaction_once(self):
        helper = self.dir / 'helper'
        helper.write_text(f'''#!/bin/sh
printf "%s\\n" "$1" >> "{self.dir / 'calls'}"
[ "$1" != verify ] || exit 99
if [ "$1" = install ]; then echo '100 4 installed' > "{self.dir / 'stage/status'}"; fi
''')
        path = self.dir / 'test.fwu'; path.write_bytes(b'worker verification fixture')
        self.assertTrue(self.client.verify(path, install=True)['installed'])
        self.assertEqual((self.dir / 'calls').read_text(), 'clean\ninstall\n')

    def test_stock_return_is_acknowledged_before_reboot(self):
        self.client.ack(3, b'stock'.ljust(32, b'\0'))
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if (self.dir / 'calls').read_text() == 'stock\nreboot\n':
                break
            time.sleep(.02)
        self.assertEqual((self.dir / 'calls').read_text(), 'stock\nreboot\n')

    def test_stock_return_rejects_malformed_active_and_unsupported_requests(self):
        with self.assertRaises(ValueError):
            self.client.ack(3, b'stock\0' + b'x' * 26)
        self.assertFalse((self.dir / 'calls').exists())
        self.start(b'pending upload')
        with self.assertRaises(ValueError):
            self.client.ack(3, b'stock'.ljust(32, b'\0'))
        self.assertNotIn('stock', (self.dir / 'calls').read_text())

    def test_backend_refusing_stock_return_does_not_reboot(self):
        (self.dir / 'helper').write_text('#!/bin/sh\nexit 2\n')
        with self.assertRaises(ValueError):
            self.client.ack(3, b'stock'.ljust(32, b'\0'))
        self.assertNotEqual(self.client.info()['detail'], '')

    def mode(self, name):
        reply = self.client.ack(3, name.encode().ljust(32, b'\0'))
        return reply[4:].split(b'\0')[0].decode()

    def wait_calls(self, expected):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and (
                not (self.dir / 'calls').exists() or (self.dir / 'calls').read_text() != expected):
            time.sleep(.02)
        self.assertEqual((self.dir / 'calls').read_text(), expected)

    def test_bridge_mode_through_helper_and_reported(self):
        # fpvos-usb writes the mode file; here the helper plays it.
        (self.dir / 'helper').write_text(
            f'#!/bin/sh\nprintf "%s\\n" "$1" >> "{self.dir / "calls"}"\n'
            f'[ "$1" != bridge ] || echo bridge > "{self.bin / "usb-mode"}"\n')
        self.addCleanup((self.bin / 'usb-mode').unlink, missing_ok=True)
        self.assertEqual(self.mode('bridge'), 'OK')
        self.assertEqual((self.dir / 'calls').read_text(), 'bridge\n')
        self.assertEqual(self.client.info()['detail'], 'bridge mode')
        # Back to normal, live: the mode file says so, and so does the info.
        (self.bin / 'usb-mode').write_text('normal\n')
        self.assertEqual(self.client.info()['detail'], 'normal mode')

    def test_bridge_mode_failure_is_refused(self):
        (self.dir / 'helper').write_text('#!/bin/sh\nexit 2\n')
        with self.assertRaisesRegex(ValueError, 'bridge mode unsupported'):
            self.mode('bridge')
        self.assertEqual(self.client.info()['detail'], 'normal mode')

    def test_bridge_mode_refusal_gives_fpvos_usb_reason(self):
        # fpvos-usb leaves why next to its mode file: the heat guard, say.
        why = self.bin / 'refused'
        self.addCleanup(why.unlink, missing_ok=True)
        (self.dir / 'helper').write_text(
            f'#!/bin/sh\necho "too hot for bridge mode: 91 C, it starts under 90 C" > "{why}"\nexit 1\n')
        with self.assertRaisesRegex(ValueError, 'too hot for bridge mode: 91 C, it starts under 90 C'):
            self.mode('bridge')
        self.assertEqual(self.client.info()['detail'], 'normal mode')
        # A reason from an earlier try is not this try's.
        (self.dir / 'helper').write_text('#!/bin/sh\nexit 2\n')
        with self.assertRaisesRegex(ValueError, 'bridge mode unsupported'):
            self.mode('bridge')
        self.assertFalse(why.exists())

    def test_normal_from_bridge_reboots_after_reply(self):
        helper = self.dir / 'helper'
        helper.write_text(f'#!/bin/sh\necho "$1" >> "{self.dir / "calls"}"\n[ "$1" != normal ] || exit 10\n')
        self.assertEqual(self.mode('normal'), 'rebooting into normal mode')
        self.wait_calls('normal\nreboot\n')

    def test_location_kept_for_kestrel_gnd(self):
        """SET_LOCATION (200), the Flasher's after a goggle's flash, in normal
        mode: kept in the profile's file as a script reads it, rewritten only
        when it changes; a field with a character a shell would see, too long or
        not NUL-padded, or a country that is not two letters, is refused and
        keeps the file."""
        def location(tz, zone='', country=''):
            return tz.encode().ljust(64, b'\0') + zone.encode().ljust(64, b'\0') + country.encode().ljust(8, b'\0')
        kept = self.bin / 'location'
        self.client.ack(200, location('CET-1CEST,M3.5.0,M10.5.0/3', 'Europe/Paris', 'FR'))
        self.assertEqual(kept.read_text(), "TZ='CET-1CEST,M3.5.0,M10.5.0/3'\nZONE='Europe/Paris'\nCOUNTRY='FR'\n")
        mtime = kept.stat().st_mtime_ns
        time.sleep(0.02)
        self.client.ack(200, location('CET-1CEST,M3.5.0,M10.5.0/3', 'Europe/Paris', 'FR'))
        self.assertEqual(kept.stat().st_mtime_ns, mtime)
        for bad in (location("UTC0'; reboot; '"), location('UTC0', 'Europe/Paris', 'FRA'),
                    location('UTC0', 'Europe/$(x)'), location('UTC'), location('UTC0', country='fr'),
                    location('UTC0')[:-1], b'UTC0'.ljust(64, b'\0') + b'x' * 64 + bytes(8),
                    location('UTC0')[:60] + b'\0\0\0x' + location('UTC0')[64:]):
            with self.assertRaisesRegex(ValueError, 'invalid location'):
                self.client.ack(200, bad)
        self.assertIn("Europe/Paris", kept.read_text())
        out = subprocess.run(['sh', '-c', '. "$1"; echo "$ZONE $COUNTRY"', 'sh', str(kept)],
                             capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(out, 'Europe/Paris FR')
        # Sync time: one more byte, LOCATION_FORCE; the file says the pilot
        # asked, and back without it once a flash sends the location again.
        self.client.ack(200, location('EST5EDT,M3.2.0,M11.1.0', 'America/Toronto', 'CA') + b'\x01')
        self.assertEqual(kept.read_text(),
                         "TZ='EST5EDT,M3.2.0,M11.1.0'\nZONE='America/Toronto'\nCOUNTRY='CA'\nFORCE='1'\n")
        self.client.ack(200, location('EST5EDT,M3.2.0,M11.1.0', 'America/Toronto', 'CA') + b'\x00')
        self.assertEqual(kept.read_text(), "TZ='EST5EDT,M3.2.0,M11.1.0'\nZONE='America/Toronto'\nCOUNTRY='CA'\n")
        for bad in (location('UTC0') + b'\x02', location('UTC0') + b'\x01\x00'):
            with self.assertRaisesRegex(ValueError, 'invalid location'):
                self.client.ack(200, bad)
        out = subprocess.run(['sh', '-c', '. "$1"; echo "$ZONE ${FORCE:-0}"', 'sh', str(kept)],
                             capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(out, 'America/Toronto 0')

    def test_config_carried_to_the_receiver_app(self):
        """GET_CONFIG (203) and SET_CONFIG (204), the Flasher's HUD page: the
        receiver app's published settings read back as they are; a change
        passed on to it in CONFIG_DIR/set and its answer returned; refused
        without the app, with bytes that are not text, or unanswered."""
        config = self.bin / 'config'
        config.mkdir(exist_ok=True)
        for name in ('current', 'set', 'result'):
            (config / name).unlink(missing_ok=True)
        with self.assertRaisesRegex(ValueError, 'receiver app is not running'):
            self.client.ack(204, b'canopy_left_big: speed\n')
        with self.assertRaises(ValueError):
            self.client.ack(203)
        current = 'format: 1\ncanopy_left_big: voltage\nfields.figure: voltage,speed\n'
        (config / 'current').write_text(current)
        body = self.client.exchange(203)
        self.assertEqual(struct.unpack_from('<i', body)[0], 0)
        self.assertEqual(body[4:].decode(), current)

        def app(answer):
            """The receiver app: takes the request, answers it."""
            def run():
                for _ in range(100):
                    if (config / 'set').exists():
                        taken.append((config / 'set').read_text())
                        (config / 'set').unlink()
                        (config / 'result').write_text(answer + '\n')
                        return
                    time.sleep(0.01)
            taken = []
            thread = threading.Thread(target=run)
            thread.start()
            return thread, taken
        thread, taken = app('ok')
        self.client.ack(204, b'canopy_left_big: speed\n')
        thread.join()
        self.assertEqual(taken, ['canopy_left_big: speed\n'])
        self.assertFalse((config / 'result').exists())
        thread, taken = app('error: canopy_left_big does not take cell')
        with self.assertRaisesRegex(ValueError, 'canopy_left_big does not take cell'):
            self.client.ack(204, b'canopy_left_big: cell\n')
        thread.join()
        for bad in (b'canopy_left_big: speed\x00', b'canopy_left_big: \xff', b'a\x1b[2J', b''):
            with self.assertRaisesRegex(ValueError, 'invalid settings'):
                self.client.ack(204, bad)
        with self.assertRaisesRegex(ValueError, 'did not answer'):
            self.client.ack(204, b'canopy_left_big: speed\n')
        self.assertFalse((config / 'set').exists())

    def test_time_set_from_the_flasher(self):
        """SET_TIME (201): the computer's clock in milliseconds; a unit with no
        battery clock says the time holds until power-off; a time before 2024
        or from 2100, or a payload not 8 bytes, is refused and sets nothing."""
        ms = 1795000000123
        reply = self.client.ack(201, struct.pack('<Q', ms))
        self.assertEqual(bytes(reply[4:]).rstrip(b'\0').decode(), 'set until power-off: no battery clock')
        self.assertEqual((self.bin / 'clock').read_text(), '1795000000.123\n')
        (self.bin / 'clock').unlink()
        for bad in (struct.pack('<Q', 1700000000000), struct.pack('<Q', 4102444800000), struct.pack('<I', 1795000000), b''):
            with self.assertRaisesRegex(ValueError, 'invalid time'):
                self.client.ack(201, bad)
        self.assertFalse((self.bin / 'clock').exists())

    def test_time_kept_by_the_boards_helper(self):
        """A board whose battery clock is its helper's (the VRX Pro's
        pcf8563): SET_TIME sets the system clock, then runs the helper's
        "clock", and says whether it kept the time."""
        profile = json.loads((BACKEND / 'profile.json').read_text())
        profile['battery_clock'] = 'helper'
        (self.bin / 'helper-clock.json').write_text(json.dumps(profile))
        subprocess.run([sys.executable, str(PKG / 'generate-profile.py'), str(self.bin / 'helper-clock.json'),
                        str(self.bin / 'profile-clock.c')], check=True)
        self.assertIn('.clock_helper = 1', (self.bin / 'profile-clock.c').read_text())
        receiver = self.bin / 'receiver-clock'
        if not receiver.exists():
            subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-O2', f'-DCLEAN_BOOT_MARKER="{self.bin / "clean-boot"}"',
                            f'-DUSB_MODE_FILE="{self.bin / "usb-mode"}"', f'-DLOCATION_FILE="{self.bin / "location"}"',
                            f'-DCLOCK_FILE="{self.bin / "clock"}"', f'-DRTC_DEVICE="{self.bin / "rtc"}"',
                            f'-DSTOCK_ROOT_FILE="{self.bin / "stock-root"}"', f'-DVERSION_FILE="{self.bin / "fpvos-version"}"', f'-DSYS_CLASS_DIR="{self.bin / "sys-class"}"',
                            '-I' + str(SRC), str(SRC / 'receiver.c'), str(self.bin / 'profile-clock.c'), '-o', str(receiver)], check=True)
        self.restart_with(receiver)
        helper = self.dir / 'helper'
        calls = self.dir / 'calls'
        for code, said in ((0, 'set, and kept by the battery clock'), (1, 'set until power-off: battery clock not written')):
            helper.write_text(f'#!/bin/sh\nprintf "%s\\n" "$1" >> "{calls}"\n[ "$1" != clock ] || exit {code}\n')
            reply = self.client.ack(201, struct.pack('<Q', 1795000000123))
            self.assertEqual(bytes(reply[4:]).rstrip(b'\0').decode(), said)
        self.assertEqual(calls.read_text(), 'clock\nclock\n')
        self.assertEqual((self.bin / 'clock').read_text(), '1795000000.123\n')

    def restart_with(self, binary):
        arguments = list(self.process.args)
        self.process.terminate()
        self.process.wait(timeout=3)
        arguments[0] = str(binary)
        self.process = subprocess.Popen(arguments)
        self.client.info()

    def test_stock_root_reports_the_helpers_fingerprint(self):
        """STOCK_ROOT (202): the helper's stock-root writes the stock system's
        SHA-256, sent whole (64 hex characters after the status); a helper
        without stock-root (exit 2) is 'not available'; its reason otherwise."""
        helper = self.dir / 'helper'
        kept = self.bin / 'stock-root'
        digest = 'ab' * 32
        helper.write_text(f'#!/bin/sh\n[ "$1" = stock-root ] || exit 0\nprintf "%s\\n" {digest} > "{kept}"\n')
        reply = self.client.ack(202, b'')
        self.assertEqual(bytes(reply[:4]), bytes(4))
        self.assertEqual(bytes(reply[4:68]).decode(), digest)
        helper.write_text('#!/bin/sh\nexit 2\n')
        with self.assertRaisesRegex(ValueError, 'not available on this unit'):
            self.client.ack(202, b'')
        helper.write_text('#!/bin/sh\necho "stock bank: not UBI" >&2\nexit 1\n')
        with self.assertRaisesRegex(ValueError, 'stock bank: not UBI'):
            self.client.ack(202, b'')

    def test_normal_in_normal_mode_is_ok(self):
        self.assertEqual(self.mode('normal'), 'OK')
        self.assertEqual((self.dir / 'calls').read_text(), 'normal\n')

    def test_update_is_clean_mode(self):
        self.assertEqual(self.mode('update'), 'OK')
        self.assertEqual((self.dir / 'calls').read_text(), 'clean\n')
        self.assertEqual(self.client.info()['detail'], 'clean RAM mode')
        with self.assertRaisesRegex(ValueError, 'not available in update mode'):
            self.mode('bridge')
        self.assertEqual(self.mode('normal'), 'rebooting into normal mode')
        self.wait_calls('clean\nreboot\n')

    def test_mode_names_must_be_exact(self):
        for bad in (b'bridge\0x', b'bridgex', b'normal\0\0y'):
            with self.assertRaises(ValueError):
                self.client.ack(3, bad.ljust(32, b'\0'))
        self.assertFalse((self.dir / 'calls').exists())

    def test_bridge_mode_survives_receiver_restart(self):
        (self.bin / 'usb-mode').write_text('bridge\n')
        try:
            self.tearDown()
            self.setUp()
            self.assertEqual(self.client.info()['detail'], 'bridge mode')
        finally:
            (self.bin / 'usb-mode').unlink()

    def test_clean_boot_runs_readiness_once(self):
        args = self.process.args
        self.process.terminate(); self.process.wait(timeout=3)
        (self.bin / 'clean-boot').touch()
        self.process = subprocess.Popen(args)
        self.client.info()
        self.client.ack(0x72)  # Ready without another explicit clean request.
        self.assertEqual((self.dir / 'calls').read_text(), 'clean\n')

    def test_clean_boot_failure_remains_queryable_and_retryable(self):
        args = self.process.args
        self.process.terminate(); self.process.wait(timeout=3)
        (self.bin / 'clean-boot').touch()
        helper = self.dir / 'helper'
        helper.write_text(f'#!/bin/sh\necho "$1" >> "{self.dir / "calls"}"\nexit 7\n')
        self.process = subprocess.Popen(args)
        for _ in range(2):
            self.assertIn('clean-mode startup failed', self.client.info()['detail'])
            status = self.client.exchange(0x76)
            self.assertEqual(struct.unpack_from('<Ii', status), (0, -1))
            self.assertIn(b'clean-mode startup failed', status[8:])
            self.assertIsNone(self.process.poll())
        self.assertEqual((self.dir / 'calls').read_text(), 'clean\n')
        for command, payload in ((0x72, b''), (0x73, bytes(328)),
                                 (0x74, b'payload'), (0x75, b'')):
            with self.assertRaisesRegex(ValueError, 'clean mode'):
                self.client.ack(command, payload)
        self.assertFalse((self.dir / 'stage/package.fwu').exists())
        with self.assertRaisesRegex(ValueError, 'clean-mode preparation failed'):
            self.client.clean()
        self.assertIn('clean-mode preparation failed', self.client.info()['detail'])
        self.assertEqual((self.dir / 'calls').read_text(), 'clean\nclean\n')
        # Readiness can be retried after fixing the cause, without restarting
        # the daemon or weakening the guard on incoming packages.
        helper.write_text(f'#!/bin/sh\necho "$1" >> "{self.dir / "calls"}"\n')
        path = self.dir / 'test.fwu'; path.write_bytes(b'retry after clean failure')
        self.assertEqual(self.client.verify(path)['state'], 2)
        self.assertEqual((self.dir / 'calls').read_text(), 'clean\nclean\nclean\nverify\n')

    def test_a_recovery_on_another_units_flash_says_whose_it_is(self):
        """The recovery loaded for one receiver on another (the Flasher was
        told the wrong unit): the flash check's own line is what the unit
        reports from its first answer on, and nothing can be sent to it."""
        reason = "wrong unit: flash is a SteadyDigital's, not a Draco's"
        args = self.process.args
        self.process.terminate(); self.process.wait(timeout=3)
        (self.bin / 'clean-boot').touch()
        helper = self.dir / 'helper'
        # as the backend's preflight writes it: the reason first, its usual line after
        helper.write_text(f'#!/bin/sh\necho "$1" >> "{self.dir / "calls"}"\n'
                          f'echo "{reason}" >&2\necho "Unrecognized Draco partition layout/selection" >&2\nexit 1\n')
        self.process = subprocess.Popen(args)
        info = self.client.info()
        self.assertEqual(info['detail'], reason)
        status = self.client.exchange(0x76)
        self.assertEqual(struct.unpack_from('<Ii', status), (0, -1))
        self.assertEqual(status[8:].split(b'\0', 1)[0].decode(), reason)
        for command, payload in ((0x72, b''), (0x73, bytes(328)), (0x74, b'payload'), (0x75, b'')):
            with self.assertRaisesRegex(ValueError, 'clean mode'):
                self.client.ack(command, payload)
        with self.assertRaisesRegex(ValueError, 'wrong unit: flash is a SteadyDigital'):
            self.client.clean()
        self.assertEqual(self.client.info()['detail'], reason)
        self.assertFalse((self.dir / 'stage/package.fwu').exists())

    def test_failed_restore_status_is_not_overridden_by_clean_boot(self):
        args = self.process.args
        self.process.terminate(); self.process.wait(timeout=3)
        (self.bin / 'clean-boot').touch()
        (self.dir / 'stage/status').write_text('0 -2 restoration failed\n')
        (self.dir / 'stage/package.fwu').write_bytes(b'evidence')
        self.process = subprocess.Popen(args)
        self.client.info()
        with self.assertRaisesRegex(ValueError, 'restoration failed'):
            self.client.clean()
        self.assertFalse((self.dir / 'calls').exists())
        self.assertEqual((self.dir / 'stage/package.fwu').read_bytes(), b'evidence')

    def test_atomic_package_replace_respects_umask(self):
        self.fixture()
        for mask, expected in ((0o022, 0o644), (0o077, 0o600)):
            path = self.dir / 'output.fwu'
            subprocess.run([sys.executable, str(ROOT / 'tools/fpvos-update/package.py'),
                            '--board', 'ascent-vrx', '--replace', str(self.dir/'images'), str(path)],
                           umask=mask, check=True, capture_output=True)
            self.assertEqual(path.stat().st_mode & 0o777, expected)

    def test_requires_clean_mode(self):
        with self.assertRaisesRegex(ValueError, 'clean mode'):
            self.client.ack(0x72)

    def test_destination_cannot_escape(self):
        for destination in ('/etc/passwd', '/tmp/pc/../passwd', '/tmp/pc/fpvos-ar9311.fwu.extra'):
            with self.assertRaisesRegex(ValueError, 'destination'):
                self.start(b'abc', destination)
        self.assertFalse((self.dir / 'stage/package.fwu').exists())

    def test_incomplete_and_overrun(self):
        self.start(b'abcd')
        self.client.ack(0x74, b'ab')
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            self.client.ack(0x75)
        with self.assertRaisesRegex(ValueError, 'overrun'):
            self.client.ack(0x74, b'cde')
        self.client.ack(0x74, b'cd')
        self.client.ack(0x75)

    def test_duplicate_is_not_appended_and_changed_retry_rejected(self):
        self.start(b'abcd')
        seq = self.client.sequence
        self.client.ack(0x74, b'ab')
        self.client.sequence = seq
        self.client.ack(0x74, b'ab')
        self.client.sequence = seq
        with self.assertRaisesRegex(ValueError, 'changed retransmission'):
            self.client.ack(0x74, b'zz')
        self.client.ack(0x74, b'cd')
        self.client.ack(0x75)
        self.assertEqual((self.dir / 'stage/package.fwu').read_bytes(), b'abcd')

    def test_md5_failure_deletes_staging(self):
        self.start(b'abcd', md5='0' * 32)
        self.client.ack(0x74, b'abcd')
        with self.assertRaisesRegex(ValueError, 'MD5'):
            self.client.ack(0x75)
        self.assertFalse((self.dir / 'stage/package.fwu').exists())
        self.assertEqual((self.dir / 'calls').read_text(), 'clean\n')

    def test_bad_crc_does_not_write(self):
        self.start(b'abcd')
        packet = CLIENT.packet(0x74, b'abcd', self.client.sequence)
        packet[-1] ^= 1
        os.write(self.master, packet)
        h = self.client.exact(36, time.monotonic() + 2)
        b = self.client.exact(CLIENT.HEADER.unpack(h)[8], time.monotonic() + 2)
        self.assertEqual(struct.unpack_from('<i', b, 12)[0], -1)
        self.assertEqual((self.dir / 'stage/package.fwu').stat().st_size, 0)
        self.client.ack(0x74, b'abcd')
        self.client.ack(0x75)

    def test_fragmented_header_and_data(self):
        packet = CLIENT.packet(0x3c, sequence=34)
        for byte in packet:
            os.write(self.master, bytes([byte]))
        h = self.client.exact(36, time.monotonic() + 2)
        self.assertEqual(CLIENT.HEADER.unpack(h)[9], 34)
        self.assertEqual(len(self.client.exact(300, time.monotonic() + 2)), 300)

    def test_device_info_reports_the_image_version(self):
        """The image's /etc/fpvos-version (scripts/fpvos-version) is the SDK
        field, read at every request; "development" without one."""
        self.assertEqual(self.client.info()['sdk'], 'development')
        (self.bin / 'fpvos-version').write_text('2026.11.beta1+g304b4c79-dirty\n')
        self.assertEqual(self.client.info()['sdk'], '2026.11.beta1+g304b4c79-dirty')
        (self.bin / 'fpvos-version').write_text('2026.11.beta1\n')
        self.assertEqual(self.client.info()['sdk'], '2026.11.beta1')
        (self.bin / 'fpvos-version').write_text('')
        self.assertEqual(self.client.info()['sdk'], 'development')
        (self.bin / 'fpvos-version').write_text('x' * 80)
        self.assertEqual(self.client.info()['sdk'], 'x' * 31)

    def sensor(self, kind, index, name, millidegrees):
        """A fake sysfs thermal zone (KIND thermal) or hwmon device."""
        if kind == 'thermal':
            node, label, value = self.bin / f'sys-class/thermal/thermal_zone{index}', 'type', 'temp'
        else:
            node, label, value = self.bin / f'sys-class/hwmon/hwmon{index}', 'name', 'temp1_input'
        node.mkdir(parents=True, exist_ok=True)
        (node / label).write_text(name + '\n')
        (node / value).write_text(f'{millidegrees}\n')

    def test_device_info_names_the_unit_from_its_device_tree(self):
        """FIND_DEVICE's bytes 68-99, after the name's NUL: the first
        compatible of the tree the unit booted with, which tells the P1 ground
        units apart (one hardware, one USB serial); empty without a tree, or
        with one that is not a plain name. The name and the length do not
        change, for readers from before."""
        tree = self.bin / 'compatible'
        info = self.client.info()
        self.assertEqual((info['device'], info['unit_tree']), ('fpvOS updater', ''))
        tree.write_bytes(b'betafpv,p1-nano-vrx\0artosyn,proxima-9311\0')
        self.assertEqual(self.client.info()['unit_tree'], 'betafpv,p1-nano-vrx')
        tree.write_bytes(b'betafpv,p1-goggle-pro\0artosyn,proxima-9311\0')
        info = self.client.info()
        self.assertEqual((info['device'], info['unit_tree']), ('fpvOS updater', 'betafpv,p1-goggle-pro'))
        raw = self.client.exchange(0x3c)
        self.assertEqual(len(raw), 300)
        self.assertEqual(raw[36:50], b'fpvOS updater\0')
        for junk in (b'', b'\0', b'x' * 40, b'Betafpv;rm -rf\0', b'no-terminator'):
            tree.write_bytes(junk)
            self.assertEqual(self.client.info()['unit_tree'], '', junk)
        # the RAM recovery's tree: any ground unit, said as it is
        tree.write_bytes(b'betafpv,p1-gnd\0')
        self.assertEqual(self.client.info()['unit_tree'], 'betafpv,p1-gnd')

    def test_device_info_reports_the_soc_temperature(self):
        """FIND_DEVICE's bytes 100-103: the SoC's temperature in whole degrees
        C, rounded, which the Companion shows beside the unit's name; 0 (shown
        as nothing) without a sensor or with a reading no SoC gives."""
        self.assertEqual(self.client.info()['cpu_temp'], 0)
        # The VRX Pro (and any board without ar9311_temp): thermal_zone0,
        # as kestrel-gnd reads it.
        self.sensor('thermal', 0, 'soc-thermal', 41499)
        self.sensor('thermal', 1, 'gpu-thermal', 70000)
        self.assertEqual(self.client.info()['cpu_temp'], 41)
        # The AR9311 boards: fpvOS's hwmon driver, found by name, no zone.
        shutil.rmtree(self.bin / 'sys-class')
        self.sensor('hwmon', 0, 'lt9611', 99000)
        self.sensor('hwmon', 2, 'ar9311_temp', 47820)
        self.assertEqual(self.client.info()['cpu_temp'], 48)
        (self.bin / 'sys-class/hwmon/hwmon2/temp1_input').write_text('-1500\n')
        self.assertEqual(self.client.info()['cpu_temp'], -2)
        for junk in ('', 'abc\n', '150001\n', '-40001\n'):
            (self.bin / 'sys-class/hwmon/hwmon2/temp1_input').write_text(junk)
            self.assertEqual(self.client.info()['cpu_temp'], 0)

    def test_oversized_frame_disconnects_without_allocation(self):
        h = bytearray(CLIENT.packet(0x74))
        struct.pack_into('<I', h, 20, 0x7fffffff)
        os.write(self.master, h)
        self.process.wait(timeout=2)
        self.assertFalse((self.dir / 'stage/package.fwu').exists())

    def test_bytes_that_are_not_a_frame_do_not_cost_the_next_request(self):
        """A Linux host's ModemManager probes a new ACM port with AT commands
        while the flasher has it open: the request that follows is answered,
        by the same receiver."""
        for stray in (b'AT\r', b'AT\r\nAT\r\n~\x00x\x82\x7d', b'OT', b'OTRAOTR'):
            os.write(self.master, stray)
            time.sleep(0.3)
            self.assertFalse(self.client.clean())
            self.assertEqual(self.client.info()['detail'], 'clean RAM mode')
        self.assertIsNone(self.process.poll())

    def test_clean_abandons_an_upload_interrupted_between_chunks(self):
        """The host lost the upload between chunks and starts over: its clean
        (sent before any READY) drops the partial transfer instead of being
        refused as "transfer active" until a power cycle."""
        self.start(b'abcd')
        self.client.ack(0x74, b'ab')
        self.assertFalse(self.client.clean())
        self.assertFalse((self.dir / 'stage/package.fwu').exists())
        with self.assertRaisesRegex(ValueError, 'invalid command or state'):
            self.client.ack(0x74, b'cd')
        path = self.dir / 'test.fwu'; path.write_bytes(b'after an interrupted upload')
        self.assertEqual(self.client.verify(path)['state'], 2)
        self.assertEqual((self.dir / 'calls').read_text(), 'clean\nclean\nclean\nverify\n')

    def test_idle_upload_is_abandoned(self):
        """No chunk for the idle time (1 s in this build, 60 s on a unit): the
        transfer goes, and reboot is no longer refused."""
        self.restart('idle')
        self.start(b'abcd')
        self.client.ack(0x74, b'ab')
        time.sleep(0.5)
        self.client.ack(0x74, b'c')  # data keeps it alive
        time.sleep(0.7)
        self.assertEqual(self.client.info()['detail'], 'receiving')
        time.sleep(1.8)
        self.assertEqual(self.client.info()['detail'], 'clean RAM mode')
        self.assertFalse((self.dir / 'stage/package.fwu').exists())
        with self.assertRaisesRegex(ValueError, 'invalid command or state'):
            self.client.ack(0x74, b'd')
        self.client.ack(3, b'reboot'.ljust(32, b'\0'))
        self.wait_calls('clean\nreboot\n')

    def test_status_written_just_before_the_installer_exits_is_seen(self):
        """The worker reaped first, its status read after: with the two far
        apart (this build), an install that writes "100 4" and exits at once is
        still a success."""
        self.restart('gap')
        status = self.dir / 'stage/status'
        (self.dir / 'helper').write_text(
            f'#!/bin/sh\nif [ "$1" = install ]; then\nsleep .05\necho "100 4 installed" > "{status}"\nfi\n')
        path = self.dir / 'test.fwu'; path.write_bytes(b'quick installer')
        result = self.client.verify(path, install=True)
        self.assertEqual((result['state'], result['progress']), (4, 100))

    def test_installer_killed_while_writing_blocks_reboot(self):
        """Killed by a signal while it reported writing (3): the kernel/DTB may
        be half written and the RAM backups go with a reboot, so the reboot is
        blocked (-2), after a receiver restart too. Killed before it reported
        anything is an ordinary failure."""
        status = self.dir / 'stage/status'
        helper = self.dir / 'helper'
        path = self.dir / 'test.fwu'; path.write_bytes(b'killed installer')
        helper.write_text('#!/bin/sh\n[ "$1" != install ] || kill -KILL $$\n')
        with self.assertRaisesRegex(RuntimeError, r'\(-1\)'):
            self.client.verify(path, install=True)
        self.assertEqual(struct.unpack_from('<Ii', self.client.exchange(0x76))[1], -1)
        helper.write_text(f'#!/bin/sh\nif [ "$1" = install ]; then\n'
                          f'echo "60 3 writing device tree" > "{status}"\nulimit -c 0\nkill -SEGV $$\nfi\n')
        with self.assertRaisesRegex(RuntimeError, r'\(-2\): installer killed while writing'):
            self.client.verify(path, install=True)
        with self.assertRaisesRegex(ValueError, 'blocked'):
            self.client.ack(3, b'reboot'.ljust(32, b'\0'))
        self.restart()
        with self.assertRaisesRegex(ValueError, 'blocked'):
            self.client.ack(3, b'reboot'.ljust(32, b'\0'))
        self.assertEqual(struct.unpack_from('<Ii', self.client.exchange(0x76)), (0, -2))

    def test_completed_install_survives_a_receiver_restart(self):
        """After "100 4" a restart (USB reconnect, respawn) keeps the completed
        install: no startup clean that could fail it into -1."""
        (self.bin / 'clean-boot').touch()
        (self.dir / 'stage/status').write_text('100 4 fpvOS installed; reboot required\n')
        (self.dir / 'helper').write_text(f'#!/bin/sh\necho "$1" >> "{self.dir / "calls"}"\nexit 7\n')
        self.restart()
        body = self.client.exchange(0x76)
        self.assertEqual(struct.unpack_from('<Ii', body), (100, 4))
        self.assertIn(b'fpvOS installed; reboot required', body[8:])
        self.assertEqual(self.client.info()['detail'], 'fpvOS installed; reboot required')
        self.assertFalse((self.dir / 'calls').exists())
        self.client.ack(3, b'reboot'.ljust(32, b'\0'))
        self.wait_calls('reboot\n')

    def test_resent_file_start_must_name_the_same_kind_of_destination(self):
        self.start(b'abcd')
        metadata = lambda destination: struct.pack('<64sii128s128s', hashlib.md5(b'abcd').hexdigest().encode(),
                                                   4, 1, destination.encode(), b'host')
        self.client.ack(0x73, metadata(CLIENT.VERIFY_DESTINATION))
        with self.assertRaisesRegex(ValueError, 'invalid command or state'):
            self.client.ack(0x73, metadata(CLIENT.DESTINATION))
        self.client.ack(0x74, b'abcd')
        self.client.ack(0x75)
        self.assertEqual(struct.unpack_from('<Ii', self.client.exchange(0x76))[1], 2)
        self.assertEqual((self.dir / 'calls').read_text(), 'clean\nverify\n')

    def test_refused_destination_does_not_inherit_an_earlier_install(self):
        """With a board's destination hook, which leaves the flags alone when
        it refuses: an install earlier in the same process does not make a
        refused destination an install."""
        self.restart('hook')
        (self.dir / 'helper').write_text(
            f'#!/bin/sh\nif [ "$1" = install ]; then echo "100 4 installed" > "{self.dir / "stage/status"}"; fi\n')
        path = self.dir / 'test.fwu'; path.write_bytes(b'first install')
        self.assertEqual(self.client.verify(path, install=True)['state'], 4)
        for destination in ('/etc/passwd', '/tmp/pc/other.fwu'):
            with self.assertRaisesRegex(ValueError, 'destination'):
                self.start(b'abcd', destination)
        self.assertFalse((self.dir / 'stage/package.fwu').exists())

    def test_refused_clean_in_normal_mode_keeps_showing_the_usb_mode(self):
        """A backend that refuses clean mode (the VRX Pro's, of a card it
        cannot update):
        the answer says so, and FIND_DEVICE still follows the USB mode."""
        (self.dir / 'helper').write_text(f'#!/bin/sh\necho "$1" >> "{self.dir / "calls"}"\n[ "$1" != clean ] || exit 1\n')
        self.addCleanup((self.bin / 'usb-mode').unlink, missing_ok=True)
        with self.assertRaisesRegex(ValueError, 'clean-mode preparation failed'):
            self.client.clean()
        self.assertEqual(self.client.info()['detail'], 'normal mode')
        self.assertEqual(struct.unpack_from('<Ii', self.client.exchange(0x76)), (0, 0))
        (self.bin / 'usb-mode').write_text('bridge\n')
        self.assertEqual(self.client.info()['detail'], 'bridge mode')

    def test_a_refusal_carries_the_helpers_own_reason(self):
        """The helper's first stderr line is the reply's reason, and its
        whole stderr is kept for fpvos-diag; something it leaves running with
        stderr open does not hold the reply."""
        log = Path('/run/fpvos-update-helper.log')
        (self.dir / 'helper').write_text(
            '#!/bin/sh\n[ "$1" != clean ] || { echo "  GPT 1: no usr_log partition" >&2; echo "P1 preflight failed" >&2; '
            'sleep 20 & exit 1; }\n')
        start = time.monotonic()
        with self.assertRaisesRegex(ValueError, 'GPT 1: no usr_log partition'):
            self.client.clean()
        self.assertLess(time.monotonic() - start, 5)
        self.assertEqual(self.client.info()['detail'], 'normal mode')
        if log.exists() and os.access(log, os.R_OK):
            self.assertIn('P1 preflight failed', log.read_text())
        # without a reason, the generic one
        (self.dir / 'helper').write_text('#!/bin/sh\n[ "$1" != clean ] || exit 1\n')
        with self.assertRaisesRegex(ValueError, 'clean-mode preparation failed'):
            self.client.clean()

    def fixture(self):
        images = self.dir / 'images'
        images.mkdir()
        kernel = uimage(b'fake LZ4 payload', 2, 5, 0x20200000)
        data = kernel + bytes(-(64 + len(kernel)) % 256)
        h = bytearray(64)
        h[:4] = b'OTRA'
        struct.pack_into('<II', h, 12, 0x20200000, len(data))
        struct.pack_into('<I', h, 32, sum(data))
        (images / BOARD['names'][0]).write_bytes(h + data)
        value = b'caddx,ascent-gnd485\0artosyn,proxima-9311\0'
        structure = struct.pack('>IIIII', 1, 0, 3, len(value), 0) + value
        structure += bytes(-len(structure) % 4) + struct.pack('>II', 2, 9)
        strings = b'compatible\0'
        dtb = struct.pack('>10I', 0xd00dfeed, 56 + len(structure) + len(strings),
                          56, 56 + len(structure), 40, 17, 16, 0, len(strings), len(structure))
        (images / BOARD['names'][1]).write_bytes(dtb + bytes(16) + structure + strings)
        (images / BOARD['names'][2]).write_bytes(uimage(b'\x1f\x8bfake gzip', 3, 0, 0))
        return bytearray(PACKAGE.build(images, BOARD))

    def verify_package(self, data):
        source = self.dir / 'bundle'
        source.write_bytes(data)
        with tempfile.TemporaryDirectory(dir=self.dir) as output:
            return subprocess.run([str(self.bin / 'verify'), str(source), output], capture_output=True).returncode

    def test_full_vendor_restore_and_trailing_integrity(self):
        self.fixture()
        kernel = bytearray((self.dir / 'images/kernel.img').read_bytes())
        struct.pack_into('<I', kernel, 12, 0x200a0000)
        struct.pack_into('>II', kernel, 64+16, 0x200a0000, 0x200a0000)
        struct.pack_into('>I', kernel, 64+4, 0)
        struct.pack_into('>I', kernel, 64+4, zlib.crc32(kernel[64:128]))
        struct.pack_into('<I', kernel, 32, sum(kernel[64:]))
        kernel += b'Z' * (0x600000-len(kernel))
        dtb = (self.dir / 'images/ascent-gnd485.dtb').read_bytes()
        dtb += b'Y' * (0x60000-len(dtb))
        (self.dir / 'kernel.before.bin').write_bytes(kernel)
        (self.dir / 'dtb.before.bin').write_bytes(dtb)
        data = bytearray(PACKAGE.build(self.dir, BOARD, vendor_restore=True))
        self.assertEqual(self.verify_package(data), 0)
        data[-1] ^= 1
        self.assertNotEqual(self.verify_package(data), 0)
        (self.dir / 'dtb.before.bin').write_bytes(dtb[:-1])
        with self.assertRaisesRegex(ValueError, 'full-partition'):
            PACKAGE.build(self.dir, BOARD, vendor_restore=True)

    def test_package_integrity_board_and_size(self):
        data = self.fixture()
        self.assertEqual(self.verify_package(data), 0)
        for offset in (0, 12, 16, 96, 132, 508, 600, len(data)-1):
            changed = bytearray(data)
            changed[offset] ^= 1
            self.assertNotEqual(self.verify_package(changed), 0, offset)
        self.assertNotEqual(self.verify_package(data[:-1]), 0)
        self.assertNotEqual(self.verify_package(data + b'extra'), 0)
        changed = bytearray(data)
        struct.pack_into('<I', changed, 12, 486)
        struct.pack_into('<I', changed, 508, 0)
        struct.pack_into('<I', changed, 508, zlib.crc32(changed[:512]))
        self.assertNotEqual(self.verify_package(changed), 0)


    def dvr_card(self):
        """A DVR card for DVR_LIST and DVR_READ: the dvr test build (any folder
        will do, the settings beside it) restarted on a folder of recordings,
        named by dvr_dir in kestrel-gnd's settings as kestrel-gnd reads them."""
        card = self.dir / 'dvr'
        card.mkdir()
        (self.bin / 'kestrel-gnd.yaml').write_text(
            f'# kestrel-gnd\ndvr_dir: /elsewhere\n  dvr_dir :  {card}  \r\nfps: 60\n')
        self.addCleanup((self.bin / 'kestrel-gnd.yaml').unlink)
        self.restart('dvr')
        return card

    def dvr_read(self, name, offset, length, limit=4 + 256 * 1024):
        body = self.client.exchange(0xce, struct.pack('<QI', offset, length) + name + b'\0', limit=limit)
        status = struct.unpack_from('<i', body)[0]
        if status:
            raise ValueError(body[4:].split(b'\0')[0].decode())
        return bytes(body[4:])

    def test_dvr_list_and_read_the_recordings(self):
        """DVR_LIST (205) and DVR_READ (206), the Companion's DVR view: the
        recordings in kestrel-gnd's dvr_dir, newest first, and their bytes;
        nothing else there, nothing outside it, nothing during a transfer."""
        with self.assertRaisesRegex(ValueError, 'no DVR card'):
            self.client.ack(0xcd)   # /media/dvr, not a mounted card here
        card = self.dvr_card()
        self.assertEqual(self.client.exchange(0xcd), b'\0\0\0\0')
        video = os.urandom(300 * 1024 + 7)
        files = {'fpvOS_20261214_101500.mp4': (video, 1765707300),
                 'fpvOS_20261214_101500.mp4.telemetry.jsonl': (b'{"t":0}\n', 1765707300),
                 'fpvOS_20261214_120000.mp4': (b'later', 1765713600),
                 'x' * 124 + '.mp4': (b'', 1000),
                 '.fpvOS_hidden.mp4': (b'h', 2000), 'notes.txt': (b'n', 2000),
                 'x' * 125 + '.mp4': (b'', 2000), 'bad\nname.mp4': (b'', 2000)}
        for name, (data, mtime) in files.items():
            (card / name).write_bytes(data)
            os.utime(card / name, (mtime, mtime))
        (card / 'folder.mp4').mkdir()
        (card / 'link.mp4').symlink_to(card / 'fpvOS_20261214_120000.mp4')
        (card / 'outside.mp4').symlink_to(self.dir / 'helper')
        os.mkfifo(card / 'pipe.mp4')
        body = self.client.exchange(0xcd)
        self.assertEqual(struct.unpack_from('<i', body)[0], 0)
        self.assertEqual(body[4:].decode(),
                         'fpvOS_20261214_120000.mp4\t5\t1765713600\n'
                         f'fpvOS_20261214_101500.mp4.telemetry.jsonl\t8\t1765707300\n'
                         f'fpvOS_20261214_101500.mp4\t{len(video)}\t1765707300\n'
                         f'{"x" * 124}.mp4\t0\t1000\n')

        name = b'fpvOS_20261214_101500.mp4'
        self.assertEqual(self.dvr_read(name, 0, 256 * 1024), video[:256 * 1024])
        self.assertEqual(self.dvr_read(name, 256 * 1024, 256 * 1024), video[256 * 1024:])
        self.assertEqual(self.dvr_read(name, 1000, 10), video[1000:1010])
        self.assertEqual(self.dvr_read(name, len(video), 10), b'')
        self.assertEqual(self.dvr_read(name, 1 << 40, 10), b'')
        self.assertEqual(self.dvr_read(name + b'.telemetry.jsonl', 0, 100), b'{"t":0}\n')
        for length in (0, 256 * 1024 + 1):
            with self.assertRaisesRegex(ValueError, 'invalid read'):
                self.dvr_read(name, 0, length)
        for bad in (b'../dvr/' + name, b'dvr/' + name, b'..', b'.fpvOS_hidden.mp4', b'notes.txt',
                    b'missing.mp4', b'link.mp4', b'outside.mp4', b'folder.mp4', b'pipe.mp4',
                    b'x' * 125 + b'.mp4', b'bad\nname.mp4', b'a\0b.mp4', b''):
            with self.assertRaisesRegex(ValueError, 'no such recording|invalid read'):
                self.dvr_read(bad, 0, 10)
        for bad in (struct.pack('<QI', 0, 10) + name, struct.pack('<QI', 0, 10) + b'\0', b'\0' * 12):
            with self.assertRaisesRegex(ValueError, 'invalid read'):
                self.client.ack(0xce, bad)
        with self.assertRaises(ValueError):   # DVR_LIST takes no payload
            self.client.ack(0xcd, b'x')

        self.start(b'a transfer')
        with self.assertRaisesRegex(ValueError, 'transfer active'):
            self.client.ack(0xcd)
        with self.assertRaisesRegex(ValueError, 'transfer active'):
            self.client.ack(0xce, struct.pack('<QI', 0, 10) + name + b'\0')

    def test_dvr_list_stops_at_60_kib(self):
        """A card of more recordings than 60 KiB of lines: the newest that fit,
        then "more" and how many were left out."""
        card = self.dvr_card()
        for i in range(440):
            path = card / f'{i:03d}{"r" * 121}.mp4'
            path.write_bytes(b'')
            os.utime(path, (1765707300 + i, 1765707300 + i))
        body = self.client.exchange(0xcd, limit=64 * 1024)
        lines = body[4:].decode().split('\n')
        self.assertEqual(lines[-1], '')
        self.assertEqual(lines[-2], 'more\t8')
        listed = lines[:-2]
        self.assertEqual(len(listed), 432)    # 142-byte lines in 61440 bytes
        self.assertLessEqual(sum(len(line) + 1 for line in listed), 60 * 1024)
        self.assertEqual([line.split('\t')[0][:3] for line in listed], [f'{i:03d}' for i in range(439, 7, -1)])

    def report_unit(self, diag='#!/bin/sh\necho "===== fpvos-diag ====="\necho "model: a test unit"\necho "a warning" >&2\n',
                    dmesg='#!/bin/sh\necho "[    0.000000] Booting Linux"\n'):
        """A unit for REPORT_LIST and REPORT_READ: the report test build (its
        logs under a root of its own, what it makes in a folder beside it,
        fpvos-diag and dmesg two scripts) restarted on it."""
        root = self.bin / 'report-root'
        for folder in ('run/kestrel-gnd', 'run/kestrel-air', 'var/log', 'tmp'):
            (root / folder).mkdir(parents=True)
        self.addCleanup(shutil.rmtree, root, True)
        self.addCleanup(shutil.rmtree, self.bin / 'report-made', True)
        for name, text in (('fake-diag', diag), ('fake-dmesg', dmesg)):
            (self.bin / name).unlink(missing_ok=True)
            if text is not None:
                (self.bin / name).write_text(text)
                (self.bin / name).chmod(0o700)
            self.addCleanup((self.bin / name).unlink, True)
        self.restart('report')
        return root

    def report_list(self):
        body = self.client.exchange(0xcf)
        self.assertEqual(struct.unpack_from('<i', body)[0], 0)
        return [tuple(line.split('\t')) for line in body[4:].decode().splitlines()]

    def report_read(self, name, offset, length):
        body = self.client.exchange(0xd0, struct.pack('<QI', offset, length) + name + b'\0', limit=4 + 60 * 1024)
        status = struct.unpack_from('<i', body)[0]
        if status:
            raise ValueError(body[4:].split(b'\0')[0].decode())
        return bytes(body[4:])

    def test_report_list_and_read_the_units_logs(self):
        """REPORT_LIST (207) and REPORT_READ (208), the Companion's Save logs:
        the logs the unit keeps in RAM, fpvos-diag's report and the kernel's
        log; those names only, nothing by path, nothing during a transfer."""
        root = self.report_unit()
        with self.assertRaisesRegex(ValueError, 'no such report file'):
            self.report_read(b'diag.txt', 0, 10)      # made by REPORT_LIST, not before
        app = b''.join(b'%06d kestrel: a line of the receiver\'s log\n' % i for i in range(3000))
        self.assertGreater(len(app), 2 * 60 * 1024)
        (root / 'run/kestrel-gnd/current.log').write_bytes(app)
        (root / 'var/log/kestrel-gnd.log').write_bytes(b'the VRX Pro\'s, where there is no supervisor\'s\n')
        (root / 'var/log/kestrel-gnd.log.prev').write_bytes(b'the run before\n')
        (root / 'tmp/air.log').write_bytes(b'air: fpvOS\n')
        (root / 'run/kestrel-air/previous.log').write_bytes(b'')
        (root / 'var/log/ar8030-boot.log').symlink_to(self.dir / 'helper')     # not a log of ours
        os.mkfifo(root / 'var/log/ar8030-chip.log')
        (root / 'var/log/kestrel-gnd.log.first').mkdir()
        (root / 'var/log/secret.log').write_bytes(b'not in the table')
        diag = b'===== fpvos-diag =====\nmodel: a test unit\na warning\n'
        dmesg = b'[    0.000000] Booting Linux\n'
        self.assertEqual(self.report_list(), [
            ('kestrel-gnd.log', str(len(app))), ('kestrel-gnd.previous.log', '15'),
            ('kestrel-air.log', '11'), ('kestrel-air.previous.log', '0'),
            ('diag.txt', str(len(diag))), ('dmesg.txt', str(len(dmesg)))])
        read = b''
        while len(read) < len(app):
            piece = self.report_read(b'kestrel-gnd.log', len(read), 60 * 1024)
            self.assertTrue(piece)
            read += piece
        self.assertEqual(read, app)
        self.assertEqual(self.report_read(b'kestrel-gnd.log', 1000, 10), app[1000:1010])
        self.assertEqual(self.report_read(b'kestrel-gnd.log', len(app), 10), b'')
        self.assertEqual(self.report_read(b'kestrel-gnd.log', 1 << 40, 10), b'')
        self.assertEqual(self.report_read(b'kestrel-gnd.previous.log', 0, 100), b'the run before\n')
        self.assertEqual(self.report_read(b'kestrel-air.log', 0, 100), b'air: fpvOS\n')
        self.assertEqual(sorted(self.report_read(b'diag.txt', 0, 4096).splitlines()), sorted(diag.splitlines()))
        self.assertEqual(self.report_read(b'dmesg.txt', 0, 4096), dmesg)
        # A log goes on growing, and one that started over is read as it is now.
        with open(root / 'tmp/air.log', 'ab') as f:
            f.write(b'air: linked\n')
        self.assertEqual(self.report_read(b'kestrel-air.log', 11, 100), b'air: linked\n')
        (root / 'run/kestrel-gnd/current.log').write_bytes(b'started over\n')
        self.assertEqual(self.report_read(b'kestrel-gnd.log', 0, 100), b'started over\n')
        self.assertEqual(self.report_read(b'kestrel-gnd.log', 100, 100), b'')
        (root / 'run/kestrel-gnd/current.log').unlink()      # the VRX Pro's way: no supervisor's log
        self.assertEqual(self.report_read(b'kestrel-gnd.log', 0, 100), b'the VRX Pro\'s, where there is no supervisor\'s\n')
        # The report is made anew at each list.
        (self.bin / 'fake-dmesg').write_text('#!/bin/sh\necho later\n')
        self.assertIn(('dmesg.txt', '6'), self.report_list())
        self.assertEqual(self.report_read(b'dmesg.txt', 0, 100), b'later\n')

        for length in (0, 60 * 1024 + 1):
            with self.assertRaisesRegex(ValueError, 'invalid read'):
                self.report_read(b'kestrel-air.log', 0, length)
        for bad in (b'radio-boot.log', b'radio-chip.log', b'kestrel-gnd.first.log', b'updater-helper.log',
                    b'secret.log', b'current.log', b'air.log', b'/tmp/air.log', b'tmp/air.log',
                    b'../report-root/tmp/air.log', b'..', b'.', b'diag.txt/', b'./diag.txt', b'../fake-diag',
                    b'kestrel-air.log.1', b'KESTREL-AIR.LOG', b'x' * 65, b'kestrel-air.log\0x', b''):
            with self.assertRaisesRegex(ValueError, 'no such report file|invalid read'):
                self.report_read(bad, 0, 10)
        for bad in (struct.pack('<QI', 0, 10) + b'diag.txt', struct.pack('<QI', 0, 10) + b'\0', b'\0' * 12):
            with self.assertRaisesRegex(ValueError, 'invalid read'):
                self.client.ack(0xd0, bad)
        with self.assertRaises(ValueError):   # REPORT_LIST takes no payload
            self.client.ack(0xcf, b'x')
        self.assertFalse((self.dir / 'calls').exists())      # the board's helper is not part of it

        self.start(b'a transfer')
        with self.assertRaisesRegex(ValueError, 'transfer active'):
            self.client.ack(0xcf)
        with self.assertRaisesRegex(ValueError, 'transfer active'):
            self.client.ack(0xd0, struct.pack('<QI', 0, 10) + b'diag.txt\0')

    def test_report_is_bounded_in_size_and_time(self):
        """A fpvos-diag that says too much, and a dmesg that hangs: what each
        said, up to the limit and for the time it is given, a line saying
        which, and nothing of theirs left running."""
        left = [self.dir / 'diag-still-running', self.dir / 'dmesg-still-running']
        self.report_unit(diag='#!/bin/sh\necho "===== fpvos-diag ====="\n'
                         f'(sleep 3; touch "{left[0]}") &\n'
                         'head -c 100000 /dev/zero | tr "\\0" x\nsleep 30\n',
                         dmesg=f'#!/bin/sh\necho "[    0.000000] Booting Linux"\n(sleep 3; touch "{left[1]}") &\nsleep 30\n')
        self.client.timeout = 10
        started = time.monotonic()
        listed = dict(self.report_list())
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(set(listed), {'diag.txt', 'dmesg.txt'})
        diag = self.report_read(b'diag.txt', 0, 60 * 1024)
        self.assertEqual(len(diag), int(listed['diag.txt']))
        self.assertTrue(diag.startswith(b'===== fpvos-diag =====\nxxxx'))
        self.assertRegex(diag[-80:].decode(), r'x\n\(.+/fake-diag: (cut at 4096 bytes|ended after 1 s)\)\n$')
        self.assertLessEqual(len(diag), 4096 + 200)
        self.assertRegex(self.report_read(b'dmesg.txt', 0, 4096).decode(),
                         r'^\[    0\.000000\] Booting Linux\n\n\(.+/fake-dmesg: ended after 1 s\)\n$')
        time.sleep(3.5)
        self.assertFalse(left[0].exists() or left[1].exists())
        self.assertEqual(self.client.info()['detail'], 'normal mode')

    def test_report_without_the_units_programs(self):
        """No fpvos-diag and no dmesg on the unit (a stock root under fpvOS's
        air app): a line saying so in each, and the logs all the same."""
        root = self.report_unit(diag=None, dmesg=None)
        (root / 'tmp/air.log').write_bytes(b'air: fpvOS\n')
        listed = dict(self.report_list())
        self.assertEqual(set(listed), {'kestrel-air.log', 'diag.txt', 'dmesg.txt'})
        for name in (b'diag.txt', b'dmesg.txt'):
            self.assertRegex(self.report_read(name, 0, 4096).decode(),
                             r'^.+/fake-(diag|dmesg): not on this unit \(.+\)\n$')


if __name__ == '__main__':
    unittest.main()
