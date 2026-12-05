#!/usr/bin/env python3
"""The P1 ground root runs from RAM on 256 MiB units: what it leaves out, and
that what its own scripts run is still in it (gehee/fpvOS#33)."""
from pathlib import Path
import os
import re
import subprocess
import tempfile
import unittest

BOARD = Path(__file__).resolve().parents[1]
EXTERNAL = BOARD.parents[1]
DEFCONFIG = (EXTERNAL / 'configs/p1gnd_defconfig').read_text()
SCRIPTS = [EXTERNAL / 'package/kestrel-native/S46kestrel-state-ubifs',
           EXTERNAL / 'package/ar9311-radio/src/S43factory',
           EXTERNAL / 'board/common/ar9311/rootfs-overlay/usr/sbin/fpvos-format-dvr']


class Root(unittest.TestCase):
    def test_post_build_drops_the_exfat_extras_only(self):
        with tempfile.TemporaryDirectory() as d:
            sbin = Path(d) / 'usr/sbin'
            sbin.mkdir(parents=True)
            tools = ['mkfs.exfat', 'fsck.exfat', 'dump.exfat', 'exfat2img', 'exfatlabel', 'tune.exfat']
            for t in tools:
                (sbin / t).write_text('')
            subprocess.run(['sh', str(BOARD / 'post-build.sh')], env=dict(os.environ, TARGET_DIR=d), check=True)
            self.assertEqual(sorted(p.name for p in sbin.iterdir()), ['fsck.exfat', 'mkfs.exfat'])
        self.assertIn('BR2_ROOTFS_POST_BUILD_SCRIPT="$(BR2_EXTERNAL_FPVOS_PATH)/board/p1-gnd/post-build.sh"', DEFCONFIG)

    def test_the_mtd_tools_the_scripts_run_are_kept(self):
        used = set()
        for script in SCRIPTS:
            used |= set(re.findall(r'\b(ubi[a-z]+|flash_[a-z]+|nand[a-z]+|mtd_?[a-z]+|mkfs\.exfat)\b', script.read_text()))
        used -= {'ubifs', 'ubi_ctrl', 'mtd_num'}
        self.assertEqual(used, {'ubiattach', 'ubidetach', 'mkfs.exfat'})
        for tool in ('UBIATTACH', 'UBIDETACH'):
            self.assertNotIn(f'# BR2_PACKAGE_MTD_{tool} is not set', DEFCONFIG)
        self.assertIn('BR2_PACKAGE_MTD=y', DEFCONFIG)
        self.assertIn('BR2_PACKAGE_EXFATPROGS=y', DEFCONFIG)

    def test_bench_tools_stay_out(self):
        for package in ('E2FSPROGS', 'MEMTESTER', 'LIBDRM', 'AR9311_MEDIA_TEST', 'DOSFSTOOLS'):
            self.assertNotIn(f'BR2_PACKAGE_{package}=y', DEFCONFIG)


if __name__ == '__main__':
    unittest.main()
