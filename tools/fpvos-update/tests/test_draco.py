# SPDX-License-Identifier: GPL-2.0-or-later
"""Draco bundles must not accept another AR9311 board's images."""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import tempfile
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


class DracoLayoutTests(unittest.TestCase):
    """Synthetic GPTs reproduce the measured geometry without unit data."""
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.d = Path(cls.tmp.name)
        source = cls.d / 'layout.c'
        source.write_text('#include "config.h"\n#include "layout.h"\n'
                          'int valid(unsigned char *p) { return sd_layout(p, 0); }\n'
                          'void select_bank(unsigned char *p, unsigned bank) { sd_set_bank(p, bank); }\n')
        subprocess.run(['cc', '-shared', '-fPIC', '-Wall', '-Wextra', '-Werror',
                        '-I'+str(PKG/'src'), '-I'+str(PKG/'backends/draco'),
                        '-I'+str(PKG/'backends/skyzone-steadydigital'), str(source),
                        '-o', str(cls.d/'layout.so')], check=True)
        cls.lib = ctypes.CDLL(str(cls.d/'layout.so'))
        cls.lib.valid.argtypes = [ctypes.c_void_p]
        cls.lib.select_bank.argtypes = [ctypes.c_void_p, ctypes.c_uint]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def record(self):
        from test_steadydigital import sd_record
        g = bytearray(sd_record()) + bytearray(0x800)
        struct.pack_into('<Q', g, 512+32, 0x3f7ff)
        struct.pack_into('<Q', g, 512+48, 0x3f7de)
        self.header_crc(g)
        return g

    @staticmethod
    def header_crc(g):
        struct.pack_into('<I', g, 528, 0)
        struct.pack_into('<I', g, 528, zlib.crc32(g[512:604]))

    def test_measured_geometry_and_both_selections(self):
        g = ctypes.create_string_buffer(bytes(self.record()))
        self.assertEqual(self.lib.valid(g), 1)
        for bank in (1, 0):
            self.lib.select_bank(g, bank)
            self.assertEqual(self.lib.valid(g), 1)

    def test_wrong_capacity_rejected_even_with_valid_crc(self):
        for backup, last in [(0x3ffff, 0x3ffde), (0x3f7ff, 0x3ffde), (0, 0)]:
            g = self.record()
            struct.pack_into('<Q', g, 544, backup)
            struct.pack_into('<Q', g, 560, last)
            self.header_crc(g)
            self.assertEqual(self.lib.valid(ctypes.create_string_buffer(bytes(g))), 0)

    def test_selection_preserves_vendor_tail_and_extra_page(self):
        before = bytes(self.record())
        g = ctypes.create_string_buffer(before)
        self.lib.select_bank(g, 1)
        self.assertEqual(g.raw[0x4400:0x5000], before[0x4400:0x5000])
        self.lib.select_bank(g, 0)
        self.assertEqual(g.raw[:0x5000], before)

    def test_corruption_rejected(self):
        for offset in (512, 528, 1024, 1024+6*128+32):
            g = self.record(); g[offset] ^= 1
            self.assertEqual(self.lib.valid(ctypes.create_string_buffer(bytes(g))), 0)

class DracoFlashTests(unittest.TestCase):
    """Exercise real shared NAND code with Draco's extra GPT page."""
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.build = Path(cls.tmp.name)
        backend = PKG/'backends/skyzone-steadydigital'
        common = ['cc', '-O2', '-Wall', '-Wextra', '-Werror',
                  '-ffunction-sections', '-fdata-sections',
                  '-I'+str(PKG/'src'), '-I'+str(backend),
                  '-include', str(PKG/'backends/draco/config.h'),
                  '-DP1_WORK="work"', '-DP1_ROOT="work/root"']
        subprocess.run(common + ['-D'+s+'=unused_'+s for s in
                                ('p1_stock', 'p1_mtd', 'p1_gpt_read')] +
                       ['-c', str(backend/'storage.c'), '-o', str(cls.build/'storage.o')], check=True)
        subprocess.run(common + [str(Path(__file__).with_name('sd_flash_sim.c')),
                                str(cls.build/'storage.o'), '-Wl,--gc-sections'] +
                       ['-Wl,--wrap='+s for s in ('open','ioctl','pwrite','pread','fsync')] +
                       ['-o', str(cls.build/'flash')], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def state(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        d = Path(temp.name)
        # The measured zero page after the vendor record must survive erase.
        record = DracoLayoutTests().record()
        before = bytes(record) + b'\xff' * (0x80000-len(record))
        (d/'boot-state').write_bytes(before)
        return d, before

    def select(self, d, bank, fault=0, stock=False):
        return subprocess.run([str(self.build/'flash'), 'select', str(bank), str(fault)],
                              cwd=d, capture_output=True, text=True,
                              env={**os.environ, 'SD_STOCK': str(int(stock))})

    def test_flip_preserves_extra_page_and_stock_selection(self):
        for stock in (False, True):
            with self.subTest(stock=stock):
                d, before = self.state()
                result = self.select(d, 1, stock=stock)
                self.assertEqual(result.returncode, 0, result.stderr)
                after = (d/'boot-state').read_bytes()
                self.assertNotEqual(after, before)
                self.assertEqual(after[0x4400:], before[0x4400:])
                self.assertEqual(self.select(d, 0, stock=stock).returncode, 0)
                self.assertEqual((d/'boot-state').read_bytes(), before)

    def test_failed_write_restores_entire_record(self):
        for fault in (1, 3, 5):
            with self.subTest(fault=fault):
                d, before = self.state()
                result = self.select(d, 1, fault)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout.strip(), '2')
                self.assertEqual((d/'boot-state').read_bytes(), before)

    def test_unexpected_data_after_record_stops_before_erase(self):
        d, before = self.state()
        before = bytearray(before); before[0x5000] = 0
        (d/'boot-state').write_bytes(before)
        result = self.select(d, 1)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), '0')
        self.assertEqual((d/'boot-state').read_bytes(), before)
