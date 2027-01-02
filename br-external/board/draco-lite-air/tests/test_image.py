#!/usr/bin/env python3
"""What the Draco Lite Air's image is built from: the shared packages have to
know this board by name, or the image lacks what its own files ask for."""
from pathlib import Path
import re
import unittest

BOARD = Path(__file__).resolve().parents[1]
EXT = BOARD.parents[1]
PACKAGE = EXT/'package'
OVERLAY = BOARD/'source-rootfs-overlay'


class Factory(unittest.TestCase):
    """S43factory comes with ar9311-radio, for the boards it names."""
    def test_the_script_the_inittab_and_the_update_helper_run_is_installed(self):
        inittab = (OVERLAY/'etc/inittab').read_text()
        helper = (PACKAGE/'fpvos-update/backends/draco-lite-air/update-helper').read_text()
        # the helper runs under set -e and calls it unguarded before an update
        # from installed fpvOS: without the script that update ends at 127
        self.assertIn('::sysinit:/etc/init.d/S43factory start', inittab)
        self.assertRegex(helper, r'(?m)^\s+/etc/init\.d/S43factory stop$')
        radio = (PACKAGE/'ar9311-radio/ar9311-radio.mk').read_text()
        block = re.search(r'ifneq \((.*?),\)\ndefine AR9311_RADIO_INSTALL_FACTORY\n(.*?)\nendef', radio, re.S)
        self.assertIsNotNone(block)
        self.assertIn('$(BR2_FPVOS_BOARD_DRACO_LITE_AIR)', block.group(1))
        self.assertIn('$(TARGET_DIR)/etc/init.d/S43factory', block.group(2))

    def test_the_radio_reads_its_power_from_where_the_script_mounts_it(self):
        radio = (OVERLAY/'etc/default/ar9311-radio').read_text()
        self.assertIn('calibration_mount=/factory', radio)
        self.assertIn('calibration_factory=/factory/ar8030_pwr.json', radio)


class Tuning(unittest.TestCase):
    """The ISP loads one name (device tree); the camera found at start decides
    which tuning that name is."""
    def setUp(self):
        tree = (BOARD/'dts/hglrc-draco-lite-air.dts').read_text()
        self.names = set(re.findall(r'artosyn,tuning-firmware = "artosyn/([^"]+)";', tree))
        self.load = (PACKAGE/'kestrel-air/ar9311-camera-load').read_text()

    def test_the_tree_loads_one_name(self):
        self.assertEqual(self.names, {'draco-lite-air-camera-tuning.bin'})

    def test_the_loader_points_that_name_at_the_camera_found(self):
        for name in self.names:
            self.assertIn(f'ln -sfn "$(basename "$TUNING")" /lib/firmware/artosyn/{name}\n', self.load)

    def test_every_air_board_tree_name_is_pointed(self):
        # one loader for all of them: a board added without its line keeps the
        # first camera's tuning for every other camera
        for tree in sorted(EXT.glob('board/*/dts/*.dts')):
            for name in set(re.findall(r'artosyn,tuning-firmware = "artosyn/([^"]+camera-tuning\.bin)";', tree.read_text())):
                self.assertIn(f'/lib/firmware/artosyn/{name}\n', self.load, tree.name)

    def test_each_camera_file_names_a_tuning_the_image_installs(self):
        firmware = (PACKAGE/'draco-lite-air-camera-firmware/draco-lite-air-camera-firmware.mk').read_text()
        files = sorted((OVERLAY/'etc/default').glob('ar9311-camera*'))
        self.assertGreaterEqual(len(files), 3)
        for file in files:
            tuning = re.search(r'(?m)^TUNING=/lib/firmware/artosyn/(\S+)$', file.read_text())
            self.assertIsNotNone(tuning, file.name)
            self.assertIn(f'$(TARGET_DIR)/lib/firmware/artosyn/{tuning.group(1)}\n', firmware, file.name)


class Updater(unittest.TestCase):
    """fpvos-update.mk: a board's block takes its own backend and no other's
    (the last one included wins: its object names and its install step)."""
    def setUp(self):
        self.text = (PACKAGE/'fpvos-update/fpvos-update.mk').read_text()

    def blocks(self):
        return re.findall(r'ifeq \(\$\(BR2_PACKAGE_FPVOS_UPDATE_(\w+)\),y\)\n((?:include .*\n)+)endif', self.text)

    def test_each_block_includes_one_backend(self):
        blocks = self.blocks()
        self.assertGreater(len(blocks), 5)
        for option, includes in blocks:
            self.assertEqual(len(includes.splitlines()), 1, option)

    def test_the_draco_air_units_take_their_own(self):
        own = {option: includes for option, includes in self.blocks()}
        self.assertEqual(own['DRACO_AIR'], 'include $(FPVOS_UPDATE_SITE)/backends/draco-air/backend.mk\n')
        self.assertEqual(own['DRACO_LITE_AIR'], 'include $(FPVOS_UPDATE_SITE)/backends/draco-lite-air/backend.mk\n')

    def test_the_stock_installer_is_packed_for_this_board(self):
        packed = re.search(r'ifneq \(\$\(filter (.*?),\$\(FPVOS_UPDATE_BOARD\)\),\)\ndefine FPVOS_UPDATE_PACK_BOOTSTRAP_CMDS', self.text)
        self.assertIn('draco-lite-air', packed.group(1).split())

    def test_the_option_is_named_for_this_board(self):
        config = (PACKAGE/'fpvos-update/Config.in').read_text()
        title = re.search(r'config BR2_PACKAGE_FPVOS_UPDATE_DRACO_LITE_AIR\n\tbool "(.*?)"', config)
        self.assertEqual(title.group(1), 'HGLRC Draco Lite Air NAND')


if __name__ == '__main__':
    unittest.main()
