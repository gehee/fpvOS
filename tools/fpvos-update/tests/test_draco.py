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
