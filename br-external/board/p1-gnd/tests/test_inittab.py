#!/usr/bin/env python3
"""Boot order of the P1 ground image's inittab."""
from pathlib import Path
import unittest

BOARD = Path(__file__).resolve().parents[1]


def steps(action):
    text = (BOARD/'rootfs-overlay/etc/inittab').read_text()
    return [line.split(':', 3)[3] for line in text.splitlines()
            if line.split(':', 3)[2:3] == [action]]


def config(name):
    for line in (BOARD/name).read_text().splitlines():
        if line.startswith('CONFIG_RTC_DRV_DS1307='):
            return line.split('=', 1)[1]


class BatteryClock(unittest.TestCase):
    # Issue #30: I2C0 is unpowered until artosyn_gpio's hogs raise the rails;
    # a built-in DS1307 driver probes before that on a cold boot, times out
    # and is never retried, so the clock stays at 1970.
    def test_driver_is_a_module_in_the_installed_kernel(self):
        self.assertEqual(config('linux.fragment'), 'm')

    def test_recovery_kernel_keeps_it_built_in(self):
        self.assertEqual(config('linux-recovery.fragment'), 'y')

    def test_loaded_after_the_gpio_rails_and_before_its_users(self):
        sysinit = steps('sysinit')
        rtc = sysinit.index('/sbin/modprobe rtc-ds1307')
        self.assertLess(sysinit.index('/sbin/modprobe artosyn_gpio'), rtc)
        self.assertLess(rtc, sysinit.index('/etc/init.d/S60kestrel-gnd start'))
        # The updater (SET_TIME writes /dev/rtc0) starts after every sysinit step.
        self.assertIn('/usr/sbin/fpvos-update-service', steps('respawn'))


if __name__ == '__main__':
    unittest.main()
