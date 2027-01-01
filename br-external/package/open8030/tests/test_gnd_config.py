#!/usr/bin/env python3
"""The grounds' Open8030 configuration: fpvOS's bb_config_fpvos_gnd.json with
a receiver family's hardware file over it (gnd-config.py), for every ground
defconfig, and open8030.mk's step that makes it."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

PACKAGE = Path(__file__).resolve().parents[1]
EXTERNAL = PACKAGE.parents[1]
SHARED = PACKAGE / 'bb_config_fpvos_gnd.json'
GND_CONFIG = PACKAGE / 'gnd-config.py'
# What may differ between receiver families: everything else is fpvOS's, once.
HARDWARE_KEYS = {
    ('baseband', 'power_calibration'),
    ('baseband', 'basic', 'power', 'manu_init'),
    ('baseband', 'basic', 'power', 'pwr_init'),
    ('baseband', 'basic', 'power', 'pwr_offset'),
    ('baseband', 'basic', 'dist_calc', 'offset'),
}


def leaves(value, path=()):
    if isinstance(value, dict) and path not in HARDWARE_KEYS:
        for key, item in value.items():
            yield from leaves(item, path + (key,))
    else:
        yield path


def make(hardware, *flags, shared=SHARED):
    with tempfile.TemporaryDirectory() as tmp:
        hw = hardware if Path(hardware).is_absolute() else PACKAGE / 'hardware' / f'{hardware}.json'
        out = Path(tmp) / 'open8030.json'
        r = subprocess.run([sys.executable, str(GND_CONFIG), str(shared), str(hw), str(out), *flags],
                           capture_output=True, text=True)
        if r.returncode:
            raise AssertionError(r.stderr or r.stdout)
        return json.loads(out.read_text())


def grounds():
    """Every defconfig that builds a ground's Open8030 configuration: its
    family and whether it has automatic width."""
    found = {}
    for defconfig in sorted((EXTERNAL / 'configs').glob('*_defconfig')):
        text = defconfig.read_text()
        main = re.search(r'^BR2_PACKAGE_OPEN8030_HARDWARE="([^"]*)"', text, re.M)
        if not main:
            continue
        found[defconfig.name] = ([main.group(1)], '\nBR2_PACKAGE_OPEN8030_AUTO_WIDTH=y\n' in text)
    return found


class Files(unittest.TestCase):
    def test_every_ground_defconfig_names_a_family(self):
        expected = {
            'p1gnd_defconfig': (['betafpv'], True),
            'p1goggle_defconfig': (['betafpv'], True),
            'ascentf401_defconfig': (['caddx'], False),
            'ascentvrx_defconfig': (['caddx'], True),
            'ascentf401_defconfig': (['caddx'], True),
            'ascentvrxpro_defconfig': (['caddx'], True),
            'draco_defconfig': (['draco'], True),
            'skyzonesteadydigital_flash_defconfig': (['skyzone'], True),
        }
        self.assertEqual(grounds(), expected)
        for families, _ in expected.values():
            for family in families:
                self.assertTrue((PACKAGE / 'hardware' / f'{family}.json').is_file(), family)

    def test_hardware_files_hold_only_hardware(self):
        for path in sorted((PACKAGE / 'hardware').glob('*.json')):
            for leaf in leaves(json.loads(path.read_text())):
                self.assertIn(leaf, HARDWARE_KEYS, f'{path.name}: {".".join(leaf)} is not hardware')

    def test_shared_file_holds_no_hardware(self):
        shared = set(leaves(json.loads(SHARED.read_text())))
        self.assertFalse(shared & HARDWARE_KEYS)

    def test_link_profiles_in_kestrel_gnd_order(self):
        """kestrel-gnd's RADIO > Link Profile 0, 1, 2; the radio starts on 1."""
        slot = json.loads(SHARED.read_text())['baseband']['basic']['dev']['mcs']['slot']
        self.assertEqual([p['name'] for p in slot['open8030']['profiles']], ['lowlatency', 'balanced', 'quality'])
        self.assertEqual(slot['open8030']['profile'], 1)

    def test_mcs_rows_climb(self):
        rows = json.loads(SHARED.read_text())['baseband']['basic']['dev']['mcs']['slot']['mcs_tab']
        self.assertEqual([r['mcs'] for r in rows], sorted({r['mcs'] for r in rows}))
        for row in rows:
            self.assertLess(row['snr_dw'], row['snr_up'], row)

    def test_air_channel_list_is_the_grounds(self):
        """Air and ground name channels by index: P1 air's list is this one."""
        source = (EXTERNAL / 'package/p1-air-radio-config/configure.py').read_text()
        air = [int(n) for n in re.findall(r'\d+', re.search(r'\["freq"\] = \[(.*?)\]', source, re.S).group(1))]
        self.assertEqual(json.loads(SHARED.read_text())['baseband']['basic']['channel']['freq'], air)


class Merge(unittest.TestCase):
    def test_every_ground_configuration(self):
        for name, (families, auto_width) in grounds().items():
            for family in families:
                with self.subTest(defconfig=name, family=family):
                    config = make(family, *(['--auto-width'] if auto_width else []))
                    slot = config['baseband']['basic']['dev']['mcs']['slot']
                    self.assertIs(slot['bw_auto']['enable'], auto_width)
                    self.assertEqual(config['baseband']['basic']['role'], 'dev')
                    self.assertIn('9dbm', config['baseband']['power_calibration']['default']['closeloop'])
                    # Open8030's loader takes at most 16 KiB.
                    self.assertLess(len(json.dumps(config, indent=1)), 16384)

    def test_families_share_everything_else(self):
        def without_hardware(config):
            for path in HARDWARE_KEYS:
                parent = config
                for key in path[:-1]:
                    parent = parent.get(key, {})
                parent.pop(path[-1], None)
            return config
        self.assertEqual(without_hardware(make('betafpv')), without_hardware(make('caddx')))

    def test_skyzone_is_the_betafpv_module(self):
        """The SteadyDigital carries the P1 ground units' radio module."""
        hardware = PACKAGE / 'hardware'
        self.assertEqual((hardware / 'skyzone.json').read_text(), (hardware / 'betafpv.json').read_text())

    def test_a_setting_in_both_files_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            hw = Path(tmp) / 'hw.json'
            hw.write_text(json.dumps({'baseband': {'basic': {'dev': {'mcs': {'slot': {'hold_time': 100}}}}}}))
            with self.assertRaisesRegex(AssertionError, 'baseband.basic.dev.mcs.slot.hold_time'):
                make(str(hw))


MAKEFILE = '''generic-package =
qstrip = $(strip $(subst ",,$(1)))
OPEN8030_PKGDIR = {pkgdir}
HOST_DIR = $(CURDIR)/host
include $(OPEN8030_PKGDIR)/open8030.mk
config:
\t$(call OPEN8030_GND_CONFIG,$(OPEN8030_HARDWARE),$(CURDIR)/open8030.json)
'''


@unittest.skipUnless(shutil.which('make'), 'GNU make')
class Package(unittest.TestCase):
    def run_make(self, *args, **env):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        (root / 'Makefile').write_text(MAKEFILE.format(pkgdir=PACKAGE))
        (root / 'host/bin').mkdir(parents=True)
        (root / 'host/bin/python3').symlink_to(sys.executable)
        environment = {k: v for k, v in os.environ.items() if not k.startswith('OPEN8030_')}
        r = subprocess.run(['make', '-s', '-C', str(root), 'config', *args],
                           capture_output=True, text=True, env={**environment, **env})
        return r, root / 'open8030.json'

    def test_family_and_width(self):
        r, out = self.run_make('BR2_PACKAGE_OPEN8030_HARDWARE="caddx"', 'BR2_PACKAGE_OPEN8030_AUTO_WIDTH=y')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(out.read_text()), make('caddx', '--auto-width'))

    def test_without_width(self):
        r, out = self.run_make('BR2_PACKAGE_OPEN8030_HARDWARE="betafpv"')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(out.read_text()), make('betafpv'))

    def test_unknown_family_stops_the_build(self):
        r, out = self.run_make('BR2_PACKAGE_OPEN8030_HARDWARE="nonesuch"')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('BR2_PACKAGE_OPEN8030_HARDWARE', r.stderr)
        self.assertFalse(out.exists())

    def test_config_dir_supplies_the_shared_file(self):
        with tempfile.TemporaryDirectory() as private:
            shared = json.loads(SHARED.read_text())
            shared['baseband']['basic']['dev']['mcs']['slot']['hold_time'] = 77
            (Path(private) / 'bb_config_fpvos_gnd.json').write_text(json.dumps(shared))
            r, out = self.run_make('BR2_PACKAGE_OPEN8030_HARDWARE="betafpv"', OPEN8030_PRIVATE_DIR=private)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(out.read_text())['baseband']['basic']['dev']['mcs']['slot']['hold_time'], 77)


if __name__ == '__main__':
    unittest.main()
