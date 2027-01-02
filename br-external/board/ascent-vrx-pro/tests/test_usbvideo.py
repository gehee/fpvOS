#!/usr/bin/env python3
"""fpvos-usb-video: the camera is added beside the network and the updater's
serial port and leaves nothing behind; the gadget is always bound again; a
gadget that is USB Storage's or the bridge's is not touched; and it speaks
kestrel-gnd's protocol. configfs is a plain directory here, with stand-ins for
what the kernel does itself."""
from pathlib import Path
import fcntl
import os
import re
import signal
import subprocess
import tempfile
import time
import unittest

BOARD = Path(__file__).resolve().parents[1]
ROOT = BOARD.parents[2]
SCRIPT = ROOT / 'br-external/package/fpvos-uvc/src/fpvos-usb-video'
DAEMON = ROOT / 'br-external/package/fpvos-uvc/src/fpvos-uvc.c'
PATCHES = ROOT / 'br-external/package/kestrel'

STANDINS = {
    # The kernel fills a new function's directory, and takes it all away again.
    'mkdir': '''#!/bin/sh
case "$1" in */functions/uvc.usb0)
    [ -z "$NO_UVC" ] || exit 1
    /bin/mkdir "$1" || exit 1
    for d in control/processing/default control/terminal/camera/default control/class/fs control/class/ss \\
             streaming/class/fs streaming/class/hs streaming/class/ss; do /bin/mkdir -p "$1/$d"; done
    : > "$1/function_name"; : > "$1/uvc_num_request"; exit ;;
esac
exec /bin/mkdir "$@"
''',
    'rmdir': '''#!/bin/sh
[ -z "$(find "$1" -type l)" ] || { echo "rmdir $1: links" >> "$T/errors"; exit 1; }
exec rm -rf "$1"
''',
    'ip': '#!/bin/sh\necho "ip $*" >> "$T/calls"\ncase "$*" in *show*) echo "3: usb0 inet 192.168.3.1/24 x";; esac\n',
    'fpvos-uvc': '#!/bin/sh\necho "uvc $* bound=$(cat "$T/gadget/vrx/UDC")" >> "$T/calls"\n'
                 '[ -z "$BROKEN" ] || exit 1\nexec sleep 60\n',
}


class UsbVideo(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.d = Path(temp.name)
        for p in ('bin', 'run', 'gadget/vrx/configs/c.1', 'gadget/vrx/functions/ncm.usb0', 'net/usb0'):
            (self.d / p).mkdir(parents=True)
        self.g = self.d / 'gadget/vrx'
        (self.g / 'configs/c.1/ncm.usb0').symlink_to(self.g / 'functions/ncm.usb0')
        (self.g / 'UDC').write_text('fcc00000.dwc3\n')
        for name, text in STANDINS.items():
            p = self.d / 'bin' / name
            p.write_text(text)
            p.chmod(0o755)
        text = SCRIPT.read_text()
        for a, b in (('/sys/kernel/config/usb_gadget', self.d / 'gadget'), ('/sys/class/net', self.d / 'net'),
                     ('/run/', f'{self.d}/run/'), ('/var/log/', f'{self.d}/run/'),
                     ('/etc/default/', f'{self.d}/none/'),
                     ('PATH=/sbin', f'PATH={self.d}/bin:/sbin')):
            self.assertIn(a, text)
            text = text.replace(a, str(b))
        self.script = self.d / 'fpvos-usb-video'
        self.script.write_text(text)
        self.script.chmod(0o755)
        self.env = dict(os.environ, T=str(self.d))
        self.before = self.tree()
        self.addCleanup(self.end)

    def end(self):
        subprocess.run(['pkill', '-TERM', '-f', str(self.script)])
        self.until(lambda: subprocess.run(['pgrep', '-f', str(self.script)], capture_output=True).returncode)

    def tree(self):
        return sorted(str(p.relative_to(self.g)) for p in self.g.rglob('*'))

    def run_it(self, *args, **env):
        return subprocess.run([str(self.script), *args], env=dict(self.env, **env), capture_output=True, text=True)

    def until(self, what, seconds=15):
        end = time.time() + seconds
        while time.time() < end:
            if what():
                return True
            time.sleep(0.05)
        return False

    def status(self):
        p = self.d / 'run/fpvos-usb-video.status'
        return p.read_text().strip() if p.exists() else ''

    def assertStatus(self, want):
        self.assertTrue(self.until(lambda: re.search(want, self.status())), f'{self.status()!r}, not {want!r}')

    def udc(self):
        return (self.g / 'UDC').read_text().strip()

    def calls(self):
        p = self.d / 'calls'
        return p.read_text() if p.exists() else ''

    def test_on_and_off(self):
        self.assertEqual(self.run_it('on', '1920', '1080').returncode, 0)
        self.assertStatus('^on 1920x1080$')
        f = self.g / 'functions/uvc.usb0'
        self.assertEqual((self.g / 'configs/c.1/uvc.usb0').resolve(), f)
        self.assertEqual((f / 'streaming/mjpeg/m/f/wWidth').read_text(), '1920\n')
        self.assertEqual((f / 'streaming/mjpeg/m/f/dwFrameInterval').read_text(), '166666\n333333\n')
        self.assertEqual((f / 'streaming_maxpacket').read_text(), '3072\n')
        self.assertEqual((f / 'uvc_num_request').read_text(), '32\n')
        self.assertEqual(self.udc(), 'fcc00000.dwc3')
        self.assertIn('ip address replace 192.168.3.1/24 dev usb0', self.calls())
        # Said again (kestrel-gnd restarted): USB is not touched.
        n = self.calls().count('\n')
        self.run_it('on', '1920', '1080')
        time.sleep(1.5)
        self.assertEqual(self.calls().count('\n'), n)
        self.run_it('off')
        self.assertStatus('^off$')
        self.assertEqual(self.tree(), self.before)
        self.assertEqual(self.udc(), 'fcc00000.dwc3')
        self.assertFalse((self.d / 'errors').exists())

    def test_no_camera_in_the_kernel(self):
        self.run_it('on', '1920', '1080', NO_UVC='1')
        self.assertStatus('^failed .*no USB camera')
        self.assertEqual(self.tree(), self.before)
        self.assertEqual(self.udc(), 'fcc00000.dwc3')

    def test_a_program_that_keeps_ending_is_given_up(self):
        # The kernel has the updater's port off USB while it is not running.
        self.run_it('on', '1920', '1080', BROKEN='1')
        self.assertStatus('^failed its program keeps ending')
        self.assertEqual(self.tree(), self.before)
        self.assertEqual(self.udc(), 'fcc00000.dwc3')

    def test_waits_for_usb_storage(self):
        with open(self.d / 'run/fpvos-usb-storage.lock', 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.run_it('on', '1280', '720')
            self.assertStatus('^waiting USB Storage')
            self.assertEqual(self.tree(), self.before)
        self.assertStatus('^on 1280x720$')

    def test_waits_for_the_bridge(self):
        link = self.g / 'configs/c.1/ffs.ar8030'
        link.symlink_to(self.g / 'functions/ncm.usb0')
        self.run_it('on', '1280', '720')
        self.assertStatus("^waiting the radio's USB bridge")
        link.unlink()
        self.assertStatus('^on 1280x720$')

    def test_one_left_behind_is_taken_out(self):
        self.run_it('on', '1920', '1080')
        self.assertStatus('^on ')
        pid = subprocess.run(['pgrep', '-f', f'{self.script} worker'], capture_output=True, text=True).stdout.split()
        for p in pid:
            os.kill(int(p), signal.SIGKILL)
        self.run_it('off')
        self.assertStatus('^off$')
        self.assertEqual(self.tree(), self.before)

    def test_usage(self):
        for args in ((), ('on',), ('on', '1920'), ('on', 'a', 'b'), ('on', '1920', '')):
            self.assertEqual(self.run_it(*args).returncode, 2, args)

    def test_protocol_is_kestrels(self):
        patch = ''.join(p.read_text() for p in PATCHES.glob('*usb-video.patch'))
        if not patch:
            self.skipTest('in kestrel-gnd itself by now')
        daemon = DAEMON.read_text()
        magic = re.search(r'#define MAGIC (0x[0-9a-f]+)u', daemon).group(1)
        self.assertRegex(patch, r'kMagic\s*=\s*' + magic)
        socket = re.search(r'^socket=(\S+)', SCRIPT.read_text(), re.M).group(1)
        self.assertIn(f'"{socket}"', patch)
        self.assertIn('"/usr/sbin/fpvos-usb-video"', patch)
        self.assertIn('"/run/fpvos-usb-video.status"', patch)


if __name__ == '__main__':
    unittest.main()
