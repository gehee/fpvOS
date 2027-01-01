# SPDX-License-Identifier: GPL-2.0-or-later
"""Draco bundles must not accept another AR9311 board's images."""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import tempfile
import re
import struct
import zlib
import unittest

ROOT = Path(__file__).resolve().parents[3]
PKG = ROOT / 'br-external/package/fpvos-update'


class DracoHelperTests(unittest.TestCase):
    def test_normal_usb_does_not_need_fpvos_usb(self):
        result = subprocess.run(['sh', str(PKG/'backends/draco/update-helper'), 'normal'],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_unsupported_bridge_is_reported(self):
        result = subprocess.run(['sh', str(PKG/'backends/draco/update-helper'), 'bridge'],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn('no bridge mode on this board', result.stderr)


class DracoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.directory = Path(cls.tmp.name)
        subprocess.run(['python3', str(PKG/'generate-profile.py'),
                        str(PKG/'backends/draco/profile.json'),
                        str(cls.directory/'profile.c')], check=True)
        fdt = os.environ.get('LIBFDT_SOURCE')
        fdt_args = (['-I'+fdt, '-Wno-unused-parameter'] + [str(p) for p in Path(fdt).glob('*.c')]
                    if fdt else ['-lfdt'])
        subprocess.run(['cc', '-shared', '-fPIC', '-Wall', '-Wextra', '-Werror',
                        '-I'+str(PKG/'src'), str(PKG/'backends/draco/images.c'),
                        str(cls.directory/'profile.c'), *fdt_args,
                        '-o', str(cls.directory/'images.so')], check=True)
        cls.lib = ctypes.CDLL(str(cls.directory/'images.so'))
        cls.valid = cls.lib.fpvos_board_image_valid
        cls.valid.argtypes = [ctypes.c_uint, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def dtb(self, compatible):
        return subprocess.run(['dtc', '-I', 'dts', '-O', 'dtb'],
                              input=('/dts-v1/; / { compatible = "'+compatible+'"; };').encode(),
                              stdout=subprocess.PIPE, check=True).stdout

    def test_only_draco_device_tree_accepted(self):
        for compatible, expected in [('hglrc,draco-vrx',1),
                                     ('betafpv,p1-nano-vrx',0),
                                     ('skyzone,steadydigital',0),
                                     ('artosyn,proxima-9311',0)]:
            with self.subTest(compatible=compatible):
                data = self.dtb(compatible)
                self.assertEqual(self.valid(1,data,len(data),0),expected)

    def test_truncated_and_trailing_device_tree_rejected(self):
        data = self.dtb('hglrc,draco-vrx')
        for invalid in [data[:-1],data+b'padding']:
            self.assertEqual(self.valid(1,invalid,len(invalid),0),0)

    def test_vendor_restore_and_unknown_images_rejected(self):
        data = self.dtb('hglrc,draco-vrx')
        self.assertEqual(self.valid(1,data,len(data),1),0)
        self.assertEqual(self.valid(3,data,len(data),0),0)

    def test_board_id_is_unique(self):
        profile=json.loads((PKG/'backends/draco/profile.json').read_text())
        for path in (PKG/'backends').glob('*/profile.json'):
            if path.parent.name != 'draco':
                self.assertNotEqual(profile['board_id'],json.loads(path.read_text())['board_id'])


    def kernel(self, name):
        payload = b'\x04\x22\x4d\x18\x60' + bytes(123)
        header = bytearray(64)
        struct.pack_into('>7I4B', header, 0, 0x27051956, 0, 0, len(payload),
                         0x20200000, 0x20200000, zlib.crc32(payload), 5, 22, 2, 5)
        header[32:32+len(name)] = name
        struct.pack_into('>I',header,4,zlib.crc32(header))
        body = header + payload
        outer = bytearray(64)
        outer[:4] = b'OTRA'
        struct.pack_into('<II',outer,12,0x20200000,len(body))
        struct.pack_into('<I',outer,32,sum(body))
        return bytes(outer+body)

    def test_kernel_identity_and_checksum(self):
        good = self.kernel(b'fpvOS Draco recovery')
        self.assertEqual(self.valid(0,good,len(good),0),1)
        for name in [b'fpvOS SteadyDigital recovery',b'fpvOS P1 ground recovery']:
            data = self.kernel(name)
            self.assertEqual(self.valid(0,data,len(data),0),0)
        broken = good[:-1] + b'X'
        self.assertEqual(self.valid(0,broken,len(broken),0),0)


from test_steadydigital import (SLOT, SteadyDigitalFlashTests, flash, old_fpvos_reads, spl,  # noqa: E402
                                stock_reads_gpt0, stock_update)


class DracoFlashTests(SteadyDigitalFlashTests):
    """Every GPT, kernel and DTB case of the shared NAND code, built as the
    Draco's: its disk size as measured on one unit, and its kernel's name."""
    KERNEL_NAME = b'fpvOS Draco recovery'
    CONFIG = ['-include', str(PKG/'backends/draco/config.h')]
    FLASH_CONFIG = ['-include', str(PKG/'backends/draco/gpt-factory.h')]
    LAST = 0x3f7ff

    def test_the_measured_table_with_its_zero_page_switches_and_keeps_it(self):
        state = flash(self.record() + bytes(0x800))
        d = self.directory(state)
        self.assertEqual(self.select(d, 1)[0], 0)
        self.check_shipped_form(self.table(d), 1, 0x3f7ff)
        self.assertEqual(self.table(d)[0x4400:], state[0x4400:])

    # No table in either slot (a unit flashed with stock): what the two hold.
    BLANK = {'both erased': flash(), 'gpt1 zeros, as artosyn_upgrade leaves it': flash(b'', bytes(SLOT)),
             'both zeros': bytes(2*SLOT)}

    @staticmethod
    def factory():
        text = (PKG/'backends/draco/gpt-factory.h').read_text().split('sd_factory_gpt[]', 1)[1]
        data = bytes(int(x, 16) for x in re.findall(r'0x([0-9a-f]{2})', text))
        return data + bytes(0x5000 - len(data))

    def test_the_factory_record_is_one_the_spl_and_stock_boot(self):
        state = flash(self.factory())
        self.assertEqual(spl(state), (0, 0))
        self.assertTrue(stock_reads_gpt0(state))
        self.assertEqual(self.read(self.directory(state)), ((0, 0), ''))

    def test_without_a_table_the_bank_is_the_one_stock_runs_from(self):
        for name, state in self.BLANK.items():
            for running in (0, 1):
                with self.subTest(name, running=running):
                    d = self.directory(state)
                    r = self.run_flash(d, 'read', '-', 0, stock=True, running=running)
                    self.assertEqual((r.returncode, r.stdout.split(), r.stderr), (0, ['2', str(running)], ''))
                    self.assertEqual(self.table(d, True), state)        # a preflight writes nothing

    def test_an_install_without_a_table_starts_from_the_factory_one_on_stocks_bank(self):
        for name, state in self.BLANK.items():
            for running in (0, 1):
                with self.subTest(name, running=running):
                    d = self.directory(state)
                    # What an install selects before it writes the other bank.
                    r = self.run_flash(d, 'select', running, 0, stock=True, running=running)
                    self.assertEqual((r.returncode, r.stderr), (0, ''))
                    after = self.table(d, True); factory = self.factory()
                    self.check_shipped_form(after, running, 0x3f7ff)
                    if not running: self.assertEqual(after[:0x5000], factory)       # bank A: byte for byte
                    changed = {i for i in range(0x5000) if after[i] != factory[i]}
                    pairs = {1024 + 128*i + 53 for i in range(2, 12)}
                    self.assertLessEqual(changed, pairs | set(range(528, 532)) | set(range(600, 604)))
                    # The rest of the record's block is erased, and all of gpt1.
                    self.assertEqual(after[0x5000:0x20000], b'\xff' * (0x20000 - 0x5000))
                    self.assertEqual(after[SLOT:], b'\xff' * SLOT)
                    self.assertEqual(spl(stock_update(after)), (1, 1 - running))
                    # And after: the installed bank. The table counts now, not what runs.
                    r = self.run_flash(d, 'select', 1 - running, 0, stock=True, running=running)
                    self.assertEqual((r.returncode, r.stderr), (0, ''))
                    self.check_shipped_form(self.table(d, True), 1 - running, 0x3f7ff)
                    r = self.run_flash(d, 'read', '-', 0, stock=True, running=running)
                    self.assertEqual(r.stdout.split(), ['0', str(1 - running)])

    def test_a_table_in_gpt1_is_used_and_not_replaced(self):
        # The burn tool's: gpt0 erased, the table in gpt1. What runs is not asked.
        for bank in (0, 1):
            state = stock_update(flash(self.record(1 - bank)))
            self.assertEqual(spl(state), (1, bank))
            d = self.directory(state)
            r = self.run_flash(d, 'select', bank, 0, stock=True, running=1 - bank)
            self.assertEqual((r.returncode, r.stdout.strip()), (0, '0'))
            self.assertEqual(self.table(d, True), state)

    def test_only_blank_slots_under_a_known_stock_get_the_factory_table(self):
        torn = flash(self.record()[:0x2400]); one = bytearray(flash()); one[SLOT + 0x4000] = 0
        for name, state, stock, running in (('a damaged record', torn, True, 1), ('a stray byte in gpt1', bytes(one), True, 1),
                                            ('the bank stock runs from unknown', flash(), True, ''),
                                            ('fpvOS running', flash(), False, 1)):
            with self.subTest(name):
                d = self.directory(state)
                r = self.run_flash(d, 'select', 0, 0, stock=stock, running=running)
                self.assertEqual((r.returncode, r.stdout.strip()), (1, '0'))
                self.assertIn('GPT: ', r.stderr)
                self.assertEqual(self.table(d, stock), state)

    def test_a_failed_factory_write_leaves_no_table(self):
        for fault in (1, 3, 5):
            with self.subTest(fault=fault):
                d = self.directory(self.BLANK['gpt1 zeros, as artosyn_upgrade leaves it'])
                before = self.table(d, True)
                r = self.run_flash(d, 'select', 1, fault, stock=True, running=1)
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual(self.table(d, True), before)
                r = self.run_flash(d, 'select', 1, 0, stock=True, running=1)
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_power_cut_in_the_factory_write_selects_stocks_bank_or_nothing(self):
        cut, boots = 0, []
        while True:
            cut += 1; d = self.directory(self.BLANK['both erased'])
            if self.run_flash(d, 'select', 1, 0, stock=True, running=1, cut=cut).returncode != 99: break
            boots.append(spl(self.table(d, True)))
        self.assertGreater(len(boots), 9)
        self.assertEqual(set(boots), {None, (0, 1)})
        self.assertEqual(boots, sorted(boots, key=lambda b: b is not None))


class DracoStockTests(unittest.TestCase):
    """Which stock the installer runs on, and the bank it says it runs from."""
    SIX = ['HGL_AirPro_V1.0.0B02', 'HGL_GndPro_V2.0.0B02', 'HGLRC_PRO_V2.0.0B03',
           'HGLRC_VRXPro_V2.0.0B04', 'HGLRC_VRXPro_V2.0.0B05', 'HGLRC_VRXPro_V2.0.0B07']

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(); cls.build = Path(cls.temp.name)
        (cls.build/'sim.c').write_text(r"""
#define _GNU_SOURCE
#include "p1.h"
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <sys/utsname.h>
int __real_open(const char *,int,...);
int __wrap_open(const char *path,int flags,...) {
    const char *name=!strcmp(path,"/proc/device-tree/model") ? "model" : !strcmp(path,"/proc/cmdline") ? "cmdline" :
                     !strcmp(path,"/usr/usrdata/sdk_version.json") ? "version" : "absent";
    return __real_open(name,flags,0);
}
int __wrap_uname(struct utsname *u) { memset(u,0,sizeof(*u)); strcpy(u->release,"4.9.38"); return 0; }
int main(void) { unsigned bank=9; int stock=p1_stock(), rc=p1_running_bank(&bank); printf("%d %d %u\n",stock,rc,bank); return 0; }
""")
        backend = PKG/'backends/skyzone-steadydigital'
        subprocess.run(['cc', '-O2', '-Wall', '-Wextra', '-Werror', '-ffunction-sections', '-fdata-sections',
                        '-I'+str(PKG/'src'), '-I'+str(backend), '-include', str(PKG/'backends/draco/config.h'),
                        str(cls.build/'sim.c'), str(backend/'storage.c'), '-Wl,--gc-sections',
                        '-Wl,--wrap=open', '-Wl,--wrap=uname', '-o', str(cls.build/'stock')], check=True)
        text = (backend/'storage.c').read_text()
        parts = re.search(r'stock_map\[?\]?\s*=\s*((?:\s*"[^"]*")+)', text)
        cls.map = ''.join(re.findall(r'"([^"]*)"', parts.group(1)))

    @classmethod
    def tearDownClass(cls): cls.temp.cleanup()

    def ask(self, version, ubi):
        with tempfile.TemporaryDirectory() as temp:
            d = Path(temp)
            (d/'model').write_bytes(b'Artosyn, Proxima Development Board\0')
            (d/'cmdline').write_text(f'console=ttyS0 {self.map} {ubi} root=/dev/ubiblock0_0 ro\n')
            (d/'version').write_text('{"software_version": "%s"}\n' % version)
            r = subprocess.run([str(self.build/'stock')], cwd=d, capture_output=True, text=True, check=True)
            return tuple(map(int, r.stdout.split()))

    def test_the_six_official_builds_on_either_bank(self):
        for version in self.SIX:
            for bank in (0, 1):
                with self.subTest(version, bank=bank):
                    self.assertEqual(self.ask(version, f'ubi.mtd={17+bank},2048'), (1, 0, bank))

    def test_other_stock_is_refused(self):
        for version in ('SD10P_V2.0.0B03', 'HGLRC_VRXPro_V2.0.0B06', 'HGLRC_AirPro_V2.0.0B07', 'A1_GND'):
            with self.subTest(version):
                self.assertEqual(self.ask(version, 'ubi.mtd=17,2048')[:2], (-1, -1))

    def test_a_command_line_that_names_no_one_bank_tells_nothing(self):
        for ubi in ('', 'ubi.mtd=17,2048 ubi.mtd=18,2048'):
            with self.subTest(ubi):
                self.assertEqual(self.ask(self.SIX[0], ubi)[1], -1)


class UnitTests(unittest.TestCase):
    """The disk size in the table does not say which receiver it is: a real
    Draco carried the size the SteadyDigital was measured with, and stock's
    updater writes whatever its own flash library reports."""
    def test_no_build_names_another_unit_from_the_table(self):
        for name in ('layout.h', 'p1.h', 'flash.c', 'storage.c', 'nand.c'):
            self.assertNotIn('wrong unit', (PKG/'backends/skyzone-steadydigital'/name).read_text().lower())


# The base class runs in test_steadydigital.py.
del SteadyDigitalFlashTests
