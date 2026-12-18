#!/usr/bin/env python3
"""ascent-fan against a stand-in sysfs: it finds 1000000.pwm by name, not by
pwmchip number, and leaves channel 1 at 40 us and 100 %, enabled."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1]/'rootfs-overlay/usr/sbin/ascent-fan'


class Fan(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.sys = Path(self.tmp.name).resolve()/'sys'

    def chip(self, n, device, exported=True):
        dev = self.sys/'devices/platform'/device
        dev.mkdir(parents=True)
        chip = self.sys/'class/pwm'/f'pwmchip{n}'
        chip.mkdir(parents=True)
        (chip/'device').symlink_to(dev)
        (chip/'export').write_text('')
        if exported:
            (chip/'pwm1').mkdir()
            for name, value in (('enable', '1'), ('period', '1000000'), ('duty_cycle', '500000')):
                (chip/'pwm1'/name).write_text(value + '\n')
        return chip

    def run_fan(self):
        return subprocess.run(['sh', str(SCRIPT)], env=dict(os.environ, ASCENT_FAN_SYSFS=str(self.sys)),
                              capture_output=True, text=True)

    def read(self, path):
        return path.read_text().strip()

    def test_full_speed_on_the_named_controller(self):
        # The beeper's controller probes first here, so pwmchip0 is not it.
        other = self.chip(0, '1002000.pwm')
        fan = self.chip(1, '1000000.pwm')
        r = self.run_fan()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.read(fan/'pwm1/period'), '40000')
        self.assertEqual(self.read(fan/'pwm1/duty_cycle'), '40000')
        self.assertEqual(self.read(fan/'pwm1/enable'), '1')
        self.assertEqual(self.read(other/'pwm1/period'), '1000000')

    def test_exports_the_channel_when_it_is_not(self):
        fan = self.chip(0, '1000000.pwm', exported=False)
        r = self.run_fan()
        # A plain file cannot make the channel appear: the export is written,
        # then the missing channel is reported.
        self.assertEqual(self.read(fan/'export'), '1')
        self.assertEqual(r.returncode, 1)
        self.assertIn('cannot export', r.stderr)

    def test_no_controller(self):
        self.chip(0, '1002000.pwm')
        r = self.run_fan()
        self.assertEqual(r.returncode, 1)
        self.assertIn('no 1000000.pwm', r.stderr)


if __name__ == '__main__':
    unittest.main()
