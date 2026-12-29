# SPDX-License-Identifier: GPL-2.0-or-later
"""Draco bundles must not accept another AR9311 board's images."""
import ctypes
import json
import os
import re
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
        # 0x3ffff/0x3ffde is a geometry Draco's retail units ship, not a fault.
        for backup, last in [(0x3ffff, 0x3f7de), (0x3f7ff, 0x3ffde), (0, 0)]:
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

class WrongUnitTests(unittest.TestCase):
    """The SteadyDigital and the Draco look the same on USB and in the
    bootloader: a recovery loaded for one of them on the other must name whose
    flash it found (layout.h sd_other_unit, p1.h SD_WRONG_UNIT), in the one
    line the receiver passes on as its reason."""
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.d = Path(cls.tmp.name)
        cls.libs = {}
        for board, config in (('draco', '#include "config.h"\n'), ('skyzone-steadydigital', '')):
            source = cls.d / (board + '.c')
            source.write_text(config + '#include <stdio.h>\n#include "p1.h"\n'
                              'int valid(unsigned char *p) { return sd_layout(p, 0); }\n'
                              'const char *other(unsigned char *p) { return sd_other_unit(p); }\n'
                              'int reason(const char *unit, char *out, size_t n) { return snprintf(out, n, SD_WRONG_UNIT, unit); }\n')
            subprocess.run(['cc', '-shared', '-fPIC', '-Wall', '-Wextra', '-Werror',
                            '-I'+str(PKG/'src'), '-I'+str(PKG/'backends'/board),
                            '-I'+str(PKG/'backends/skyzone-steadydigital'), str(source),
                            '-o', str(cls.d/(board+'.so'))], check=True)
            lib = ctypes.CDLL(str(cls.d/(board+'.so')))
            lib.valid.argtypes = [ctypes.c_void_p]
            lib.other.argtypes = [ctypes.c_void_p]
            lib.other.restype = ctypes.c_char_p
            lib.reason.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t]
            cls.libs[board] = lib

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @staticmethod
    def record(board):
        from test_steadydigital import sd_record
        g = bytearray(sd_record()) + bytearray(0x800)   # 0x5000: what either build reads
        if board == 'draco':
            struct.pack_into('<Q', g, 512+32, 0x3f7ff)
            struct.pack_into('<Q', g, 512+48, 0x3f7de)
            DracoLayoutTests.header_crc(g)
        return g

    def other(self, build, g):
        return self.libs[build].other(ctypes.create_string_buffer(bytes(g)))

    def test_each_build_names_the_other_units_flash_and_not_its_own(self):
        # Draco's retail units also ship SteadyDigital's 128 MiB geometry, so
        # on Draco the other unit's header is its own; SteadyDigital names it.
        for build, own, foreign, label, accepted in (
                ('draco', 'draco', 'skyzone-steadydigital', b'SteadyDigital', True),
                ('skyzone-steadydigital', 'skyzone-steadydigital', 'draco', b'Draco', False)):
            with self.subTest(build):
                lib = self.libs[build]
                mine = self.record(own)
                self.assertEqual(lib.valid(ctypes.create_string_buffer(bytes(mine))), 1)
                self.assertIsNone(self.other(build, mine))
                theirs = self.record(foreign)
                self.assertEqual(lib.valid(ctypes.create_string_buffer(bytes(theirs))), 1 if accepted else 0)
                self.assertEqual(self.other(build, theirs), None if accepted else label)
                # whichever bank the other unit boots
                for attr in (0, 1 << 47):
                    flipped = bytearray(theirs)
                    for i in range(128):
                        e = 1024 + 128*i
                        if any(flipped[e:e+128]): struct.pack_into('<Q', flipped, e+48, attr)
                    self.assertEqual(self.other(build, flipped), None if accepted else label)

    def test_only_a_real_header_of_a_known_unit_is_named(self):
        for build in self.libs:
            for foreign in ('draco', 'skyzone-steadydigital'):
                with self.subTest(build=build, flash=foreign):
                    damaged = self.record(foreign); damaged[512+32] ^= 1          # CRC no longer holds
                    self.assertIsNone(self.other(build, damaged))
                    unknown = self.record(foreign)
                    struct.pack_into('<Q', unknown, 512+32, 0x7ffff); struct.pack_into('<Q', unknown, 512+48, 0x7ffde)
                    DracoLayoutTests.header_crc(unknown)
                    self.assertIsNone(self.other(build, unknown))
                    mixed = self.record(foreign)                                  # one unit's backup, another's end
                    struct.pack_into('<Q', mixed, 512+48, 0x3f7de if foreign != 'draco' else 0x3ffde)
                    DracoLayoutTests.header_crc(mixed)
                    self.assertIsNone(self.other(build, mixed))
                    self.assertIsNone(self.other(build, bytearray(0x5000)))        # nothing there
                    self.assertIsNone(self.other(build, bytearray(b'\xff' * 0x5000)))   # erased

    def test_own_table_with_another_fault_is_not_called_another_unit(self):
        for build in self.libs:
            with self.subTest(build):
                g = self.record(build); g[1024+6*128+32] ^= 1    # an entry moved: the entries CRC fails
                self.assertEqual(self.libs[build].valid(ctypes.create_string_buffer(bytes(g))), 0)
                self.assertIsNone(self.other(build, g))

    def test_the_reason_fits_the_receivers_reply_and_reads_as_the_flasher_expects(self):
        expected = {'draco': b"wrong unit: flash is a SteadyDigital's, not a Draco's\n",
                    'skyzone-steadydigital': b"wrong unit: flash is a Draco's, not a SteadyDigital's\n"}
        for build, lib in self.libs.items():
            with self.subTest(build):
                label = b'SteadyDigital' if build == 'draco' else b'Draco'
                out = ctypes.create_string_buffer(128)
                lib.reason(label, out, 128)
                self.assertEqual(out.value, expected[build])
                # receiver.c keeps 59 characters of the helper's first line (helper_reason[60])
                self.assertLessEqual(len(out.value.rstrip(b'\n')), 59)
        reason = (PKG/'src/receiver.c').read_text()
        self.assertIn('static char helper_reason[60];', reason)

    def test_the_gpt_read_says_so_before_this_boards_own_checks(self):
        source = (PKG/'backends/skyzone-steadydigital/storage.c').read_text()
        body = source.split('int p1_gpt_read(', 1)[1].split('\n}\n', 1)[0]
        self.assertLess(body.index('sd_other_unit(gpt)'), body.index('SD_REQUIRE_EMPTY_GPT1'))
        self.assertLess(body.index('sd_other_unit(gpt)'), body.index('sd_layout(gpt,NULL)'))
        self.assertIn('fprintf(stderr,SD_WRONG_UNIT,other); return -1;', body)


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
        subprocess.run(common + ['-include', str(PKG/'backends/draco/gpt-factory.h'),
                                str(Path(__file__).with_name('sd_flash_sim.c')),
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

    def seed(self, d, fault=0):
        return subprocess.run([str(self.build/'flash'), 'seed', '0', str(fault)],
                              cwd=d, capture_output=True, text=True,
                              env={**os.environ, 'SD_STOCK': '1'})

    def test_seed_erases_the_record_artosyn_left_in_gpt1(self):
        d, before = self.state()
        record = bytes(DracoLayoutTests().record())
        (d/'gpt1').write_bytes(record + b'\x00'*(0x40000-len(record)))
        result = self.seed(d)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('erased the leftover gpt1 record', result.stdout)
        self.assertEqual((d/'gpt1').read_bytes(), b'\xff'*0x40000)
        self.assertEqual((d/'boot-state').read_bytes(), before)

    def test_seed_rewrites_a_gpt0_that_does_not_validate(self):
        d, _ = self.state()
        src = (PKG/'backends/draco/gpt-factory.h').read_text()
        factory = bytes(int(x, 16) for x in re.findall(
            r'0[xX]([0-9a-fA-F]{2})',
            src.split('sd_factory_gpt', 1)[1].split('{', 1)[1].split('}', 1)[0]))
        self.assertEqual(len(factory), 0xB00)
        record = factory + b'\x00'*(0x5000-len(factory))
        (d/'boot-state').write_bytes(b'\x00'*0x20000 + b'\xff'*(0x80000-0x20000))
        (d/'gpt1').write_bytes(b'\x00'*0x40000)
        result = self.seed(d)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('seeded the factory GPT over a record that did not validate', result.stdout)
        self.assertEqual((d/'boot-state').read_bytes()[:len(record)], record)
        self.assertEqual((d/'gpt1').read_bytes(), b'\xff'*0x40000)

    def test_seed_is_a_noop_once_the_factory_shape_is_there(self):
        d, before = self.state()
        (d/'gpt1').write_bytes(b'\xff'*0x40000)
        result = self.seed(d)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), '0')
        self.assertEqual((d/'boot-state').read_bytes(), before)
        self.assertEqual((d/'gpt1').read_bytes(), b'\xff'*0x40000)
