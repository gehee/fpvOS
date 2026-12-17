# SPDX-License-Identifier: GPL-2.0-or-later
"""P1 recovery selection and activation ordering, with file-backed UBI faults."""
import hashlib
import os
import runpy
import shutil
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from test_update import ROOT, SRC

sys.path.insert(0, str(ROOT / 'tools/fpvos-update'))
import package  # noqa: E402

BACKEND = ROOT / 'br-external/package/fpvos-update/backends/p1-air'
# What the simulated install uploads: a bundle-sized file (its first 512 bytes
# are read as the header whose CRC the install record keeps).
UPLOAD = b'valid verified snapshot'.ljust(600, b'.')
# The simulator's board (p1_transaction_sim.c): the real names, board id 0.
BOARD = {'board_id': 0, 'names': ['kernel.img', 'betafpv-p1-air.dtb', 'rootfs.squashfs'],
         'limits': [6291456, 61440, 0x800000], 'counts': [3, 0], 'bundle_limits': [0x1000000, 512]}


def squashfs(size=8192):
    """A squashfs 4.0 superblock (gzip, 128 KiB blocks) over SIZE bytes."""
    root = bytearray(size)
    root[:4] = b'hsqs'
    struct.pack_into('<IIHHHHHH', root, 12, 131072, 0, 1, 17, 0, 1, 4, 0)
    struct.pack_into('<Q', root, 40, size - 100)
    return bytes(root)


def bundle(dtb=b'D' * 300, root=None):
    with tempfile.TemporaryDirectory() as t:
        images = Path(t)
        (images / 'kernel.img').write_bytes(bytes(range(256)) * 40)
        (images / 'betafpv-p1-air.dtb').write_bytes(dtb)
        (images / 'rootfs.squashfs').write_bytes(root or squashfs())
        return package.build(images, BOARD)


def installed_record(data, crc_delta=0):
    crc = (struct.unpack_from('<I', data, 508)[0] + crc_delta) & 0xffffffff
    return f'{hashlib.sha256(data).hexdigest()} {crc:08x}\n'
PARTS = [('vendor',0x180000,0x80000,1),('factory',0x200000,0x600000,1),
         ('env0',0x800000,0x60000,0),('env1',0x860000,0x60000,1),
         ('uboot0',0x8c0000,0xc0000,0),('uboot1',0x980000,0xc0000,1),
         ('kernel0',0xa40000,0x600000,0),('kernel1',0x1040000,0x600000,1),
         ('dtb0',0x1640000,0x60000,0),('dtb1',0x16a0000,0x60000,1),
         ('userapp0',0x1700000,0x2d00000,0),('userapp1',0x4400000,0x2d00000,1),
         ('usr_data',0x7100000,0x600000,1),('usr_log',0x7700000,0x600000,1)]


def record(slot=1,generation=1,parts=PARTS,last=0x3f7ff):
    """A GPT record; last 0x3ffff is a P1 Nano VRX's stock (the whole 128 MiB)."""
    entries=bytearray(16384)
    for i,(name,start,size,active) in enumerate(parts):
        struct.pack_into('<QQQ',entries,i*128+32,start//512,(start+size)//512-1,active<<47)
        entries[i*128+56:i*128+56+len(name)*2]=name.encode('utf-16le')
    h=bytearray(512);h[:8]=b'EFI PART'
    struct.pack_into('<IIII',h,8,0x10000,92,0,generation)
    struct.pack_into('<QQQQ',h,24,last if slot else 1,1 if slot else last,0xc00,last-0x21)
    struct.pack_into('<QIII',h,72,last-0x20 if slot else 2,128,128,zlib.crc32(entries))
    struct.pack_into('<I',h,16,zlib.crc32(h[:92]))
    return bytes(512)+h+entries


# Scenarios (p1_transaction_sim.c): what runs ('s' stock, 'r' fpvOS), the
# booted bank, then what each bank holds: 'f' fpvOS, 's' stock, 'b' stock with
# its volume unusable, 'u' fpvOS's kernel with its volume unusable, 'd' fpvOS's
# kernel with a damaged bundle, 'e' erased.
# Scenario -> the bank an install writes.
TARGETS = {'s0ss':1,'s1ss':0,          # a first install from stock: the bank not booted
           's0sf':1,'s1fs':0,          # fpvOS installed, stock booted
           's0bs':1,'s1sb':0,          # stock's own root mounted from its volume
           's0bf':1,'s1fb':0,'s0se':1,
           'r0fs':0,'r1sf':1,          # an update: the booted fpvOS in place
           'r0ff':1,'r1ff':0,          # fpvOS on both: keep the booted one
           'r0fb':0,'r1bf':1,          # an update beside an unusable bank
           'r0ds':0,'r1sd':1,          # a repair: the booted fpvOS's bundle damaged
           'r0ss':1,'r1ss':0,          # RAM recovery over a booted stock
           'r0sf':1,'r1fs':0,'r0sd':1,'r0se':1}
# (fault, scenario) -> what the refusal says.
REFUSALS = {('ok','s0sb'):b'cannot be used',('ok','s1bs'):b'cannot be used',('ok','s0bb'):b'cannot be used',
            ('ok','r0us'):b'boot into update mode',('ok','r1su'):b'boot into update mode',
            ('ok','r0es'):b'cannot be told',('ok','r0bs'):b'cannot be told',('ok','r1ee'):b'cannot be told'}
# Scenario -> the bank "stock" selects (None: refused).
STOCK_BANKS = {'r0fs':1,'r1sf':0,'r0us':1,'r1su':0,'r0ds':1,   # from fpvOS, booted or in its recovery
               'r0ss':0,'r1ss':1,'r0sf':0,                     # RAM recovery over a booted stock
               's0bs':0,'s1sb':1,'s0bf':0,                     # stock itself
               'r0ff':None,'r0fe':None,'r0fb':None,'r0fd':None,'r0uu':None,'r0fu':None,'r0es':1}


def every_scenario():
    for runtime in 'sr':
        for active in '01':
            for a in 'fsbude':
                for b in 'fsbude':
                    yield runtime+active+a+b


def booted_stock(banks):
    return banks[0]=='s' or banks[2+int(banks[1])]=='s'


def stock_banks(banks):
    """The banks that hold stock: its kernel, and its root readable or running."""
    active=int(banks[1])
    held={b for b in (0,1) if banks[2+b]=='s'}
    if banks[0]=='s': held.add(active)
    return held


def written_to(events,bank):
    return [e for e in events if e.endswith(f'@{bank}') and not e.startswith(('bundle-present','kernel-kind','select-stock'))]


class P1Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory();cls.build=Path(cls.temp.name)
        common=['cc','-O2','-Wall','-Wextra','-Werror','-ffunction-sections','-fdata-sections','-I'+str(SRC),'-DP1_WORK="work"','-DP1_ROOT="work/root"']+getattr(cls,'config_flags',[])
        renames=['p1_preflight','p1_stock','p1_state_mount','p1_state_unmount','p1_bundle_read','p1_bundle_write','p1_bundle_present','p1_active_bank','p1_mtd','p1_gpt_read',
                 'p1_bundle_open','p1_root_attach','p1_root_release']
        subprocess.run(common+['-D'+s+'=unused_'+s for s in renames]+['-c',str(BACKEND/'storage.c'),'-o',str(cls.build/'storage.o')],check=True)
        subprocess.run(common+[str(Path(__file__).with_name('p1_transaction_sim.c')),str(cls.build/'storage.o'),str(SRC/'bootstrap-common.c'),'-Wl,--gc-sections','-Wl,--wrap=execlp','-Wl,--wrap=lstat','-o',str(cls.build/'transaction')],check=True)
        subprocess.run(common+[str(Path(__file__).with_name('p1_flash_sim.c')),str(cls.build/'storage.o'),'-Wl,--gc-sections','-Wl,--wrap=open','-Wl,--wrap=ioctl','-Wl,--wrap=pwrite','-Wl,--wrap=pread','-Wl,--wrap=fsync','-o',str(cls.build/'flash')],check=True)
        subprocess.run(common+[str(Path(__file__).with_name('p1_volume_sim.c')),'-Wl,--gc-sections','-Wl,--wrap=open','-Wl,--wrap=__open_2','-Wl,--wrap=opendir','-Wl,--wrap=access','-Wl,--wrap=ioctl','-o',str(cls.build/'volume')],check=True)
        subprocess.run(common+[str(Path(__file__).with_name('p1_release_sim.c')),'-Wl,--gc-sections','-Wl,--wrap=open','-Wl,--wrap=__open_2','-Wl,--wrap=opendir','-Wl,--wrap=fopen','-Wl,--wrap=ioctl','-Wl,--wrap=usleep','-o',str(cls.build/'release')],check=True)
        subprocess.run(common+['-c',str(BACKEND/'storage.c'),'-o',str(cls.build/'storage-stock.o')],check=True)
        subprocess.run(common+[str(Path(__file__).with_name('p1_stock_sim.c')),str(cls.build/'storage-stock.o'),'-Wl,--gc-sections','-Wl,--wrap=open','-Wl,--wrap=__open_2','-Wl,--wrap=uname','-o',str(cls.build/'stock')],check=True)
        (cls.build/'layout.c').write_text('#include <stdio.h>\n#include "'+str(BACKEND/'layout.h')+'"\nint main(void) { unsigned char g[2][AR9311_GPT_BYTES]; if (fread(g,1,sizeof(g),stdin)!=sizeof(g)) return 2; return !p1_layout_valid(g); }\n')
        subprocess.run(common+[str(cls.build/'layout.c'),'-o',str(cls.build/'layout')],check=True)
        (cls.build/'why.c').write_text('#include <stdio.h>\n#include "'+str(BACKEND/'layout.h')+'"\nint main(void) { unsigned char g[2][AR9311_GPT_BYTES]; char why[160]; unsigned r=9,b=9; if (fread(g,1,sizeof(g),stdin)!=sizeof(g)) return 2; if (p1_layout_why(g,&r,&b,why,sizeof(why))) printf("ok %u %u\\n",r,b); else puts(why); return 0; }\n')
        subprocess.run(common+[str(cls.build/'why.c'),'-o',str(cls.build/'why')],check=True)

    @classmethod
    def tearDownClass(cls): cls.temp.cleanup()

    # The stock firmware the stock bootstrap may run on: (product, version) as
    # sdk_version.json says them. The P1 Air's: every stock release surveyed,
    # all with the same clean-mode script and NAND map.
    stock_accepted = tuple(('P1_SKY', v) for v in ('1.0.44.rel', '2.0.5.rel', '2.0.6.rel', '2.1.2.rel'))
    stock_refused = (('P1_SKY', '2.0.8.rel'), ('P1_SKY', '2.1.2.rel.1'), ('P1_SKY', '12.1.2.rel'), ('P1_SKY_AIO', '2.1.2.rel'),
                     ('P1_GND_COMMON', '2.1.4.rel'))
    # The P1 AIO's NOR map (stock 2.1.2, 2026-11-29): P1_SKY 2.1.2 too, never taken for an Air
    AIO_MAP = ('mtdparts=artosyn_qspi:64k@0(romcode),256k(spl0),256k(spl1),64k(gpt),384K(vendor),512K(factory),512K(usr_data),'
               '256K(env0),256K(env1),640K(uboot0),640K(uboot1),3712K(kernel0),3712K(kernel1),256K(dtb0),256K(dtb1),'
               '8384K(userapp0),8384K(userapp1)')
    STOCK_MAP = ('mtdparts=spi32766.1:256k@0(spl0),256k(spl1),256k(spl2),256k(spl3),256k(gpt0),256k(gpt1),512K(vendor),'
                 '6M(factory),384K(env0),384K(env1),768K(uboot0),768K(uboot1),6M(kernel0),6M(kernel1),384K(dtb0),384K(dtb1),'
                 '45M(userapp0),45M(userapp1),6M(usr_data),6M(usr_log)')

    def stock(self, product, version, bank=18, model='Artosyn, Proxima Development Board', release='4.9.38',
              mtdparts=None, file='usr/usrdata/sdk_version.json'):
        """What p1_stock() says on a unit like a stock P1 (the P1 HD VRX's 2.1.4
        command line, captured 2026-12-16)."""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d/'proc/device-tree').mkdir(parents=True)
            (d/'proc/device-tree/model').write_text(model+'\0')
            (d/'proc/cmdline').write_text(
                f'console=ttyS0,1152000 loglevel=1,quiet mem=148m ubi.mtd={bank},2048 ubi.block=0,0 root=/dev/ubiblock0_0 '
                'rootfstype=squashfs rootwait ro flagfile=/usrdata/sirius-clean-system-flag isolcpus=1  '
                f'{mtdparts or self.STOCK_MAP} part_info=15019\n')
            (d/file).parent.mkdir(parents=True)
            (d/file).write_text('{\n\t"hardware_version":     "v2.0",\n\t"software_version":     "%s",\n'
                                '\t"sequence_number":      "0.0.0.0",\n\t"product_version":      "%s"\n}\n' % (version, product))
            out = subprocess.run([str(self.build/'stock')], cwd=d, env={'TEST_RELEASE': release}, capture_output=True, check=True)
            return int(out.stdout)

    def test_stock_bootstrap_runs_only_on_the_stock_it_was_tested_on(self):
        for product, version in self.stock_accepted:
            with self.subTest(product=product, version=version):
                for bank in (17, 18):
                    self.assertEqual(self.stock(product, version, bank), 1)
                # The copy the bootstrap's RAM root reads (stock's /usr is not there).
                self.assertEqual(self.stock(product, version, file='etc/fpvos-stock-version'), 1)
                self.assertEqual(self.stock(product, version, bank=16), -1)
                self.assertEqual(self.stock(product, version, release='6.18.36'), -1)
                self.assertEqual(self.stock(product, version, model='BETAFPV P1 Nano VRX (AR9311)', release='4.9.38'), -1)
                self.assertEqual(self.stock(product, version, mtdparts=self.STOCK_MAP.replace('45M(userapp1)', '44M(userapp1)')), -1)
                self.assertEqual(self.stock(product, version, mtdparts=self.AIO_MAP), -1)
        for product, version in self.stock_refused:
            with self.subTest(refused=(product, version)):
                self.assertEqual(self.stock(product, version), -1)

    def layout(self,a,b):
        return subprocess.run([str(self.build/'layout')],input=a+b).returncode==0

    def test_stock_bank_one_and_redundant_generation(self):
        erased=b'\xff'*0x4400
        self.assertTrue(self.layout(erased,record()))
        self.assertTrue(self.layout(record(0,2),record()))
        self.assertTrue(self.layout(record(0),record()))
        self.assertFalse(self.layout(erased,erased))

    def test_a_whole_128_mib_disk_as_a_nano_vrx_stock_writes_it(self):
        erased=b'\xff'*0x4400
        self.assertTrue(self.layout(erased,record(last=0x3ffff)))
        self.assertTrue(self.layout(record(0,last=0x3ffff),record(last=0x3ffff)))
        # the two records describing different disks, or another size
        self.assertFalse(self.layout(record(0),record(last=0x3ffff)))
        self.assertFalse(self.layout(record(0,last=0x3ffff),record()))
        for last in (0x3f7fe,0x3fffe,0x40000,0x3efff):
            with self.subTest(last=hex(last)):
                self.assertFalse(self.layout(erased,record(last=last)))
        # a bank switch keeps the size: the new record at 0 says 0x3ffff too
        d=self.flash_directory(last=0x3ffff);before=(d/'boot-state').read_bytes()
        self.assertEqual(self.flash(d,'select',0),0)
        after=(d/'boot-state').read_bytes()
        self.assertEqual(after[0x40000:],before[0x40000:])
        self.assertEqual(struct.unpack_from('<QQQQ',after,512+24),(1,0x3ffff,0xc00,0x3ffde))
        self.assertEqual(struct.unpack_from('<Q',after,512+72)[0],2)
        self.assertTrue(self.layout(after[:0x4400],after[0x40000:0x44400]))
        self.assertEqual(self.flash(d,'select',1),0)
        end=(d/'boot-state').read_bytes()
        self.assertEqual(struct.unpack_from('<QQQQ',end,0x40000+512+24),(0x3ffff,1,0xc00,0x3ffde))
        self.assertEqual(struct.unpack_from('<Q',end,0x40000+512+72)[0],0x3ffdf)
        self.assertTrue(self.layout(end[:0x4400],end[0x40000:0x44400]))

    def why(self,a,b):
        return subprocess.run([str(self.build/'why')],input=a+b,capture_output=True,check=True).stdout.decode().strip()

    def test_a_refused_layout_says_why_in_a_reply_sized_line(self):
        erased=b'\xff'*0x4400
        self.assertEqual(self.why(erased,record(last=0x3ffff)),'ok 1 1')
        self.assertEqual(self.why(erased,erased),'GPT: 0 erased; 1 erased')
        self.assertEqual(self.why(erased,record(last=0x40000)),'GPT: 0 erased; 1 disk ends 0x40000')
        self.assertEqual(self.why(record(0),record(last=0x3ffff)),'GPT: records end 0x3f7ff and 0x3ffff')
        parts=list(PARTS);parts[11]=('userapp1',0x4400200,0x2d00000,1)
        self.assertEqual(self.why(erased,record(parts=parts)),'GPT 1: userapp1 0x4400200-0x7100200, not 0x4400000+0x2d00000')
        self.assertEqual(self.why(erased,record(parts=PARTS[:-1])),'GPT 1: no usr_log partition')
        parts=list(PARTS);parts[3]=('stock-x',0x860000,0x60000,1)
        self.assertEqual(self.why(erased,record(parts=parts)),'GPT 1: unexpected partition stock-x')
        parts=list(PARTS);parts[7]=('kernel1',0x1040000,0x600000,0)
        self.assertEqual(self.why(erased,record(parts=parts)),'GPT 1: kernel/dtb/userapp banks 0/2/2')
        damaged=bytearray(record());damaged[528]^=1
        self.assertTrue(self.why(erased,damaged).startswith('GPT: 0 erased; 1 bad header/CRC'))

    def test_wrong_bank_geometry_names_and_torn_metadata_rejected(self):
        for index in range(len(PARTS)):
            for field in (0,1,2,3):
                parts=list(PARTS);item=list(parts[index])
                item[field]=('unknown' if field==0 else item[field]+512 if field in (1,2) else 1-item[field])
                parts[index]=tuple(item)
                with self.subTest(part=index,field=field):
                    self.assertFalse(self.layout(b'\xff'*0x4400,record(parts=parts)))
        damaged=bytearray(record());damaged[528]^=1
        self.assertTrue(self.layout(record(0),damaged))
        parts=list(PARTS);parts[-1]=parts[-2]
        self.assertFalse(self.layout(record(0),record(parts=parts)))

    def test_either_boot_pair_is_preserved(self):
        for bank in (0,1):
            with self.subTest(bank=bank):
                parts=list(PARTS)
                for i in range(2,6):
                    parts[i]=(*parts[i][:3],int(i%2==bank))
                self.assertTrue(self.layout(b'\xff'*0x4400,record(parts=parts)))
                d=self.flash_directory()
                before=bytearray((d/'boot-state').read_bytes())
                before[0x40000:0x44400]=record(parts=parts)
                (d/'boot-state').write_bytes(before)
                for target in (0,1):
                    self.assertEqual(self.flash(d,'select',target),0)
                    after=(d/'boot-state').read_bytes()
                    offset=0 if target==0 else 0x40000
                    self.assertEqual(after[offset+1024+2*128:offset+1024+6*128],
                                     before[0x40000+1024+2*128:0x40000+1024+6*128])
        # Selecting different environment and U-Boot banks is not a valid pair.
        parts=list(PARTS)
        for i in (2,3): parts[i]=(*parts[i][:3],1-parts[i][3])
        self.assertFalse(self.layout(b'\xff'*0x4400,record(parts=parts)))

    def volume(self,kind,data='usrdata',app='userapp'):
        with tempfile.TemporaryDirectory() as t:
            d=Path(t)
            for n,(mtd,offset,size,name,ebs) in enumerate((('usr_data',0x7100000,0x600000,data,40),(*getattr(self,'app_partition',('userapp0',0x1700000)),0x2d00000,app,353))):
                for path,text in {f'sys/class/mtd/mtd{n}/name':mtd,f'sys/class/mtd/mtd{n}/offset':str(offset),
                                  f'sys/class/ubi/ubi{n}/mtd_num':str(n),f'sys/class/ubi/ubi{n}/ro_mode':'0',
                                  f'sys/class/ubi/ubi{n}_0/name':name,f'sys/class/ubi/ubi{n}_0/type':'dynamic',
                                  f'sys/class/ubi/ubi{n}_0/reserved_ebs':str(ebs),
                                  f'sys/class/ubi/ubi{n}_0/usable_eb_size':'126976',f'dev/ubi{n}_0':''}.items():
                    (d/path).parent.mkdir(parents=True,exist_ok=True);(d/path).write_text(text+'\n' if text else '')
                with open(d/f'dev/mtd{n}','wb') as f: f.truncate(size)
            # 'app' asks for the bank of the bundle partition laid out above.
            if kind=='app': kind='app'+getattr(self,'app_partition',('userapp0',))[0][-1]
            r=subprocess.run([str(self.build/'volume'),kind],cwd=d,capture_output=True,text=True)
            return r.stdout.strip() if r.returncode==0 else None

    def test_stock_volume_names(self):
        # As on a stock 1.0.44 unit: MTD usr_data holds volume usrdata, userapp0 holds userapp.
        self.assertEqual(self.volume('data'),'/dev/ubi0_0')
        self.assertEqual(self.volume('app'),'/dev/ubi1_0')
        self.assertEqual(self.volume('data',data='usr_data'),'/dev/ubi0_0')
        self.assertIsNone(self.volume('data',data='unrelated'))
        self.assertIsNone(self.volume('app',app='userapp0'))

    def flash_directory(self,last=0x3f7ff):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);d=Path(temp.name)
        data=bytearray(b'\xff'*0x80000);data[0x40000:0x44400]=record(last=last)
        (d/'boot-state').write_bytes(data)
        (d/'kernel0').write_bytes(b'\x55'*0x600000)
        (d/'dtb0').write_bytes(b'\x55'*0x60000)
        return d

    def flash(self,d,operation,arg,fault=0,output=False,bank=None):
        extra=[] if bank is None else [str(bank)]
        r=subprocess.run([str(self.build/'flash'),operation,str(arg),str(fault)]+extra,cwd=d,capture_output=True,text=True)
        return (r.returncode,r.stderr) if output else r.returncode

    def test_direct_selection_and_return_preserve_other_metadata(self):
        d=self.flash_directory();before=(d/'boot-state').read_bytes()
        self.assertEqual(self.flash(d,'select',0),0)
        after=(d/'boot-state').read_bytes()
        self.assertEqual(after[0x40000:],before[0x40000:])
        self.assertTrue(self.layout(after[:0x4400],after[0x40000:0x44400]))
        for i in range(14):
            old=before[0x40400+i*128:0x40400+(i+1)*128]
            new=after[1024+i*128:1024+(i+1)*128]
            if 6<=i<=11:
                self.assertEqual(new[:48]+new[56:],old[:48]+old[56:])
                self.assertEqual(struct.unpack_from('<Q',new,48)[0],(1-(i%2))<<47)
            else: self.assertEqual(new,old)
        self.assertEqual(self.flash(d,'select',1),0)
        end=(d/'boot-state').read_bytes()
        self.assertEqual(end[:0x40000],after[:0x40000])
        self.assertEqual(end[0x40400:0x44400],before[0x40400:0x44400])

    def test_torn_gpt_keeps_previous_record_and_can_retry(self):
        # 1: torn write, 3: wrong byte read back, 4: erase fails,
        # 5: the new record reads back with an uncorrectable ECC error.
        for fault in (1,3,4,5):
            with self.subTest(fault=fault):
                d=self.flash_directory();before=(d/'boot-state').read_bytes()
                self.assertNotEqual(self.flash(d,'select',0,fault),0)
                after=(d/'boot-state').read_bytes()
                self.assertEqual(after[0x40000:],before[0x40000:])
                # A failed write is erased again: SPL then only sees a bad CRC.
                self.assertEqual(after[:0x4800],b'\xff'*0x4800)
                self.assertTrue(self.layout(after[:0x4400],after[0x40000:0x44400]))
                self.assertEqual(self.flash(d,'select',0),0)

    def test_gpt_left_unreadable_is_reported(self):
        d=self.flash_directory();before=(d/'boot-state').read_bytes()
        rc,err=self.flash(d,'select',0,6,output=True)
        self.assertNotEqual(rc,0)
        self.assertIn('keep the unit powered',err)
        self.assertEqual((d/'boot-state').read_bytes()[0x40000:],before[0x40000:])

    def test_nand_bad_block_skipping_readback_and_errors(self):
        d=self.flash_directory();image=bytes(range(256))*1200;(d/'image').write_bytes(image)
        self.assertEqual(self.flash(d,'write','image',2),0)
        data=(d/'kernel0').read_bytes()
        self.assertEqual(data[:0x20000],image[:0x20000])
        self.assertEqual(data[0x20000:0x40000],b'\x55'*0x20000)
        self.assertEqual(data[0x40000:0x40000+len(image)-0x20000],image[0x20000:])
        self.assertEqual(self.flash(d,'compare','image',2),0)
        for fault in (1,3,4,7):
            self.assertNotEqual(self.flash(d,'write','image',fault),0)

    def kernel_kind(self,data,bank=0,fault=0,name=None):
        d=self.flash_directory()
        (d/'kernel1').write_bytes(b'\xff'*0x600000)
        if data is not None:
            image=bytearray(b'\xff'*0x600000);image[:len(data)]=data
            (d/f'kernel{bank}').write_bytes(bytes(image))
        r=subprocess.run([str(self.build/'flash'),'kind',str(bank),str(fault)],cwd=d,capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr)
        return int(r.stdout)

    def kernel_header(self,name):
        h=bytearray(128);h[:4]=b'OTRA';struct.pack_into('>I',h,64,0x27051956)
        h[96:96+len(name)]=name;return bytes(h)

    def test_the_kernel_partition_says_whose_kernel_it_holds(self):
        ours=getattr(self,'kernel_name',b'fpvOS P1 recovery')
        self.assertEqual(self.kernel_kind(self.kernel_header(ours)),1)
        self.assertEqual(self.kernel_kind(self.kernel_header(ours),bank=1),1)
        # Another kernel - stock's - and one whose name only starts like ours.
        self.assertEqual(self.kernel_kind(self.kernel_header(b'Linux-4.9.38')),0)
        self.assertEqual(self.kernel_kind(self.kernel_header(ours+b' 2')),0)
        # Erased, not an OTRA/uImage kernel, or unreadable: nobody's.
        self.assertEqual(self.kernel_kind(None,bank=1),-1)
        self.assertEqual(self.kernel_kind(b'OTRA'+bytes(124)),-1)
        self.assertEqual(self.kernel_kind(self.kernel_header(ours),fault=9),-1)
        # A bad first block is skipped, as SPL and the writer skip it.
        d=self.flash_directory();image=bytearray(b'\xff'*0x600000)
        image[0x20000:0x20080]=self.kernel_header(ours);(d/'kernel0').write_bytes(bytes(image))
        r=subprocess.run([str(self.build/'flash'),'kind','0','8'],cwd=d,capture_output=True,text=True)
        self.assertEqual(r.stdout.strip(),'1')

    def test_kernel_write_targets_the_chosen_bank(self):
        for bank in (0,1):
            with self.subTest(bank=bank):
                d=self.flash_directory()
                for name in ('kernel1','dtb1'): (d/name).write_bytes(b'\x55'*(0x600000 if name.startswith('kernel') else 0x60000))
                image=bytes(range(256))*1200;(d/'image').write_bytes(image)
                self.assertEqual(self.flash(d,'write','image',0,bank=bank),0)
                self.assertEqual((d/f'kernel{bank}').read_bytes()[:len(image)],image)
                self.assertEqual((d/f'kernel{1-bank}').read_bytes(),b'\x55'*0x600000)
                self.assertEqual(self.flash(d,'compare','image',0,bank=bank),0)

    def transaction(self,mode,banks='r0fs',prepare=None):
        """An install (or a boot, for a MODE "boot..."). BANKS: what runs,
        the booted bank, then what bank 0 and bank 1 hold
        (p1_transaction_sim.c). PREPARE(d) sets the directory up further."""
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);d=Path(temp.name)
        (d/'work/state/fpvos-boot').mkdir(parents=True,mode=0o700)
        (d/'work/state/fpvos-boot/owner').write_text('fpvOS P1 boot agent 1\n')
        (d/'work/state/fpvos-boot/fpvos-update').write_bytes(b'old agent')
        (d/'work/state/sirius-clean-system-flag').write_text('web:/usrdata/fpvos-boot/boot.sh\n' if mode!='foreign' else 'usb:vendor\n')
        for bank in (0,1): (d/f'volume{bank}').write_bytes(b'previous volume %d' % bank)
        (d/'upload').write_bytes(UPLOAD)
        if prepare: prepare(d)
        # Production requires root-owned files; simulate that one metadata bit
        # for this filesystem harness using a separately compiled shim below.
        r=subprocess.run([str(self.build/'transaction'),mode,banks],cwd=d,capture_output=True)
        events=(d/'events').read_text().splitlines() if (d/'events').exists() else []
        return d,r,events

    def test_verified_readback_precedes_boot_activation(self):
        d,r,events=self.transaction('ok')
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertLess(events.index('select-stock'),events.index('kernel'))
        self.assertLess(events.index('kernel'),events.index('dtb'))
        self.assertLess(events.index('dtb'),events.index('write'))
        self.assertLess(events.index('write'),events.index('readback'))
        self.assertLess(events.index('readback'),events.index('activate'))
        self.assertEqual((d/'volume0').read_bytes(),UPLOAD)
        self.assertFalse((d/'work/state/fpvos-boot/disabled').exists())

    def test_bank_and_volume_are_checked_before_anything_changes(self):
        d,r,events=self.transaction('ok')
        order=['verify','active-bank','bundle-present','bundle-present','select-stock','kernel','dtb','write','readback','activate']
        self.assertEqual([e for e in events if e in order],order)

    TARGETS = TARGETS

    def test_the_target_bank_is_chosen_from_what_each_bank_holds(self):
        for banks,target in self.TARGETS.items():
            with self.subTest(banks=banks):
                d,r,events=self.transaction('ok',banks)
                self.assertEqual(r.returncode,0,r.stderr)
                for written in ('kernel','dtb','write','readback','activate'):
                    self.assertIn(f'{written}@{target}',events)
                self.assertIn(f'select-stock@{1-target}',events)
                self.assertEqual((d/f'volume{target}').read_bytes(),UPLOAD)
                self.assertEqual((d/f'volume{1-target}').read_bytes(),b'previous volume %d' % (1-target))
                self.assertIn(b'installing on bank %d' % target,r.stderr)

    def test_booted_stock_is_never_written(self):
        for banks,target in self.TARGETS.items():
            if not booted_stock(banks): continue
            with self.subTest(banks=banks):
                d,r,events=self.transaction('ok',banks)
                self.assertNotEqual(target,int(banks[1]))
                self.assertFalse(written_to(events,int(banks[1])))

    def test_refusals_change_nothing(self):
        for (fault,banks),said in {**REFUSALS,('gpt','r0fs'):b''}.items():
            with self.subTest(fault=fault,banks=banks):
                d,r,events=self.transaction(fault,banks)
                self.assertNotEqual(r.returncode,0)
                self.assertIn(said,r.stderr)
                for touched in ('select-stock','kernel','dtb','write','activate'):
                    self.assertNotIn(touched,events)
                for bank in (0,1): self.assertEqual((d/f'volume{bank}').read_bytes(),b'previous volume %d' % bank)
                self.assertTrue((d/'work/state/sirius-clean-system-flag').exists())

    def test_a_booted_fpvos_with_a_bad_bundle_never_takes_the_stock_bank(self):
        # The repair after a failed root: fpvOS's kernel on the booted bank,
        # its bundle damaged or unusable. Stock on the other bank stays.
        for banks in ('r0ds','r1sd','r0us','r1su'):
            with self.subTest(banks=banks):
                d,r,events=self.transaction('ok',banks)
                stock=1-int(banks[1])
                self.assertFalse(written_to(events,stock))
                self.assertEqual((d/f'volume{stock}').read_bytes(),b'previous volume %d' % stock)

    def test_every_case_keeps_a_stock_bank(self):
        # Whatever runs and whatever each bank holds: when a bank holds stock
        # before an install, one still does after it (or nothing changed).
        for banks in every_scenario():
            with self.subTest(banks=banks):
                d,r,events=self.transaction('ok',banks)
                if r.returncode:
                    for touched in ('select-stock','kernel','dtb','write','activate'): self.assertNotIn(touched,events)
                    continue
                target=[b for b in (0,1) if f'write@{b}' in events]
                self.assertEqual(len(target),1)
                kept=1-target[0]
                if stock_banks(banks):
                    self.assertIn(kept,stock_banks(banks))

    def test_stock_selects_the_bank_that_holds_stock(self):
        for banks,expected in STOCK_BANKS.items():
            with self.subTest(banks=banks):
                d,r,events=self.transaction('stock',banks)
                if expected is None:
                    self.assertNotEqual(r.returncode,0)
                    self.assertIn(b'no stock bank',r.stderr)
                else:
                    self.assertEqual(r.returncode,0,r.stderr)
                    self.assertEqual(r.stdout.strip(),b'stock bank %d' % expected)

    def test_stock_never_selects_a_bank_without_stock(self):
        for banks in every_scenario():
            with self.subTest(banks=banks):
                d,r,events=self.transaction('stock',banks)
                if r.returncode == 0:
                    self.assertIn(int(r.stdout.split()[-1]),stock_banks(banks))

    def test_faults_never_arm_or_overwrite_stock_selection(self):
        for fault in ('verify','select-stock','kernel','dtb','write','readback','corrupt','foreign'):
            for banks in ('r0fs','s0ss'):
                target=self.TARGETS[banks]
                with self.subTest(fault=fault,banks=banks):
                    d,r,events=self.transaction(fault,banks)
                    self.assertNotEqual(r.returncode,0)
                    self.assertNotIn('activate',events)
                    self.assertEqual((d/f'volume{1-target}').read_bytes(),b'previous volume %d' % (1-target))
                    if fault in ('verify','select-stock','kernel','dtb','foreign'):
                        self.assertNotIn('write',events)
                        self.assertEqual((d/f'volume{target}').read_bytes(),b'previous volume %d' % target)
                    if fault=='write':
                        self.assertEqual((d/f'volume{target}').read_bytes(),b'torn update')
                    if fault in ('write','readback','corrupt'):
                        self.assertFalse((d/'work/state/sirius-clean-system-flag').exists())

    def test_changed_upload_cannot_replace_verified_snapshot(self):
        d,r,events=self.transaction('mutate')
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual((d/'upload').read_bytes(),b'changed')
        self.assertEqual((d/'volume0').read_bytes(),UPLOAD)

    # --- The root mounted from flash (the recovery's boot) ---

    def test_an_install_records_the_bundle_it_wrote_for_its_bank(self):
        for banks,target in (('r0fs',0),('s0ss',1),('r1sf',1)):
            with self.subTest(banks=banks):
                d,r,events=self.transaction('ok',banks)
                self.assertEqual(r.returncode,0,r.stderr)
                self.assertEqual((d/f'work/state/fpvos-installed-{target}').read_text(),installed_record(UPLOAD))
                self.assertFalse((d/f'work/state/fpvos-installed-{1-target}').exists())
                self.assertNotIn('gzip',events)

    def test_an_install_drops_its_bank_record_before_writing_and_never_the_other(self):
        def records(d):
            for bank in (0,1): (d/f'work/state/fpvos-installed-{bank}').write_text(f'old {bank}\n')
        for fault in ('ok','verify','select-stock','kernel','dtb','write','readback','corrupt'):
            with self.subTest(fault=fault):
                d,r,events=self.transaction(fault,'r0fs',records)
                self.assertEqual((d/'work/state/fpvos-installed-1').read_text(),'old 1\n')
                record=d/'work/state/fpvos-installed-0'
                if fault=='ok':
                    self.assertEqual(record.read_text(),installed_record(UPLOAD))
                elif fault in ('verify','select-stock'):
                    # Refused before the bank is touched: nothing changes.
                    self.assertEqual(record.read_text(),'old 0\n')
                else:
                    # A half-written bank can never pass a boot's check.
                    self.assertFalse(record.exists())

    def installed(self,data,bank=0,record=True,crc_delta=0,record_bank=None):
        def prepare(d):
            (d/f'volume{bank}').write_bytes(data)
            if record:
                rb=bank if record_bank is None else record_bank
                (d/f'work/state/fpvos-installed-{rb}').write_text(installed_record(data,crc_delta))
        return prepare

    def test_a_boot_mounts_the_installed_root_where_it_lies(self):
        data=bundle()
        for banks,bank in (('r0fs',0),('r1sf',1)):
            with self.subTest(banks=banks):
                d,r,events=self.transaction('boot',banks,self.installed(data,bank))
                self.assertEqual(r.returncode,0,r.stderr)
                self.assertIn(f'open@{bank}',events)
                self.assertEqual([e for e in events if e.startswith('compare')],[f'compare-kernel@{bank}',f'compare-dtb@{bank}'])
                for never in ('readback','verify','gzip','release','write','select-stock','activate'):
                    self.assertNotIn(never,events)
                offset=512+10240+300
                self.assertEqual((d/'attached').read_text(),f'/dev/ubi{bank+1}_0 {offset} 8192\n')
                self.assertEqual(os.readlink(d/'work/root/rootfs.squashfs'),'/dev/loop7')
                self.assertEqual((d/'work/root/installed-sha256').read_text(),hashlib.sha256(data).hexdigest()+'\n')
                self.assertFalse((d/'work/root/kernel-head').exists())

    def test_a_boot_refuses_anything_but_the_bundle_installed_on_its_bank(self):
        good=bundle()
        torn_dtb=bytearray(good);torn_dtb[512+10240]^=1
        torn_header=bytearray(good);torn_header[100]^=1
        # The old format: the RAM cpio root, as a bridge bundle carries it.
        cpio=bytearray(good);cpio[96+104*2:96+104*2+32]=b'rootfs.cpio.gz'.ljust(32,b'\0')
        struct.pack_into('<I',cpio,508,zlib.crc32(bytes(cpio[:508])+bytes(4)))
        cases={'no record':('boot',self.installed(good,record=False)),
               'the other bank\'s record':('boot',self.installed(good,record_bank=1)),
               'another bundle':('boot',self.installed(good,crc_delta=1)),
               'torn header':('boot',self.installed(bytes(torn_header))),
               'torn dtb':('boot',self.installed(bytes(torn_dtb))),
               'not a squashfs':('boot',self.installed(bundle(root=b'x'*8192))),
               'the old cpio root':('boot',self.installed(bytes(cpio))),
               'volume too small':('boot-small',self.installed(good[:-1])),
               'kernel differs':('boot-kernel',self.installed(good)),
               'dtb differs':('boot-dtb',self.installed(good))}
        for name,(mode,prepare) in cases.items():
            with self.subTest(case=name):
                d,r,events=self.transaction(mode,'r0fs',prepare)
                self.assertEqual(r.returncode,1,r.stderr)
                self.assertNotIn('attach',events)
                self.assertFalse((d/'work/root/installed-sha256').exists())
                self.assertFalse((d/'work/root/rootfs.squashfs').exists())

    def test_a_boot_that_fails_after_attaching_releases_the_volume(self):
        d,r,events=self.transaction('boot-attach','r0fs',self.installed(bundle()))
        self.assertEqual(r.returncode,1)
        self.assertLess(events.index('attach'),events.index('release'))
        self.assertFalse((d/'attached').exists())
        self.assertFalse((d/'work/root/rootfs.squashfs').exists())

    def test_a_clean_request_wins_over_the_installed_root(self):
        def prepare(d):
            self.installed(bundle())(d)
            (d/'work/state/fpvos-update-clean').write_text('1\n')
        d,r,events=self.transaction('boot','r0fs',prepare)
        self.assertEqual(r.returncode,10,r.stderr)
        self.assertNotIn('open',events)
        self.assertFalse((d/'work/state/fpvos-update-clean').exists())

    # --- p1_root_release (p1_release_sim.c) ---

    def release(self,mounts='',loops=None,blocks=('ubiblock1_0',),busy=0):
        """LOOPS: loop number -> backing file. BUSY: how many removals of a
        ubiblock fail with EBUSY first (-1: always)."""
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);d=Path(temp.name)
        (d/'proc').mkdir();(d/'proc/mounts').write_text(mounts)
        (d/'sys/block').mkdir(parents=True);(d/'dev').mkdir()
        for n,backing in (loops if loops is not None else {3:'/dev/ubiblock1_0'}).items():
            (d/f'sys/block/loop{n}/loop').mkdir(parents=True)
            if backing: (d/f'sys/block/loop{n}/loop/backing_file').write_text(backing+'\n')
            (d/f'dev/loop{n}').write_text('')
        for b in blocks:
            (d/f'sys/block/{b}').mkdir()
            (d/'dev'/b.replace('block','')).write_text('')
        r=subprocess.run([str(self.build/'release'),str(busy)],cwd=d,capture_output=True,text=True)
        return r,(d/'ioctls').read_text().splitlines() if (d/'ioctls').exists() else []

    def test_release_detaches_only_loops_over_ubiblock_then_the_ubiblock(self):
        r,calls=self.release(loops={3:'/dev/ubiblock1_0',1:'/opt/kestrel.squashfs',2:None})
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(calls,['clear dev/loop3','remove dev/ubi1_0'])

    def test_release_waits_for_the_loop_to_let_go(self):
        r,calls=self.release(busy=3)
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(calls,['clear dev/loop3']+['busy dev/ubi1_0']*3+['remove dev/ubi1_0'])
        r,calls=self.release(busy=-1)
        self.assertNotEqual(r.returncode,0)
        self.assertIn('stays held',r.stderr)

    def test_release_touches_nothing_while_a_root_from_flash_is_mounted(self):
        for mounts in ('/dev/loop3 /rom squashfs ro 0 0\n','/dev/ubiblock0_0 / squashfs ro 0 0\n'):
            with self.subTest(mounts=mounts):
                r,calls=self.release(mounts='rootfs / rootfs rw 0 0\n'+mounts)
                self.assertNotEqual(r.returncode,0)
                self.assertEqual(calls,[])
        r,calls=self.release(mounts='rootfs / rootfs rw 0 0\ntmpfs /run tmpfs rw 0 0\n')
        self.assertEqual(r.returncode,0,r.stderr)

class BridgeTests(unittest.TestCase):
    """The bridge bundle (package.py --root-name): the board's kernel and DTB
    with the root under the name an older installed recovery takes."""
    def images(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup); d = Path(temp.name)
        (d / 'kernel.img').write_bytes(b'K' * 1000)
        (d / 'betafpv-p1-air.dtb').write_bytes(b'D' * 300)
        (d / 'rootfs.squashfs').write_bytes(squashfs())
        (d / 'rootfs.cpio.gz').write_bytes(b'\x1f\x8b\x08' + b'C' * 2000)
        return d

    def test_the_bridge_carries_the_same_kernel_and_dtb_and_the_cpio_root(self):
        d = self.images()
        new, bridge = package.build(d, BOARD), package.build(d, BOARD, root_name='rootfs.cpio.gz')
        names = [bridge[96 + 104 * i:96 + 104 * i + 32].rstrip(b'\0') for i in range(3)]
        self.assertEqual(names, [b'kernel.img', b'betafpv-p1-air.dtb', b'rootfs.cpio.gz'])
        self.assertEqual(bridge[512:512 + 1300], new[512:512 + 1300])
        self.assertEqual(bridge[512 + 1300:], (d / 'rootfs.cpio.gz').read_bytes())
        self.assertEqual(struct.unpack_from('<I', bridge, 508)[0], zlib.crc32(bridge[:508] + bytes(4)))
        self.assertEqual(BOARD['names'][2], 'rootfs.squashfs')   # the profile itself is left alone

    def test_only_an_update_bundle_renames_its_root_and_only_to_a_valid_name(self):
        d = self.images()
        for bad in ('', '../rootfs', 'x' * 32):
            with self.subTest(name=bad), self.assertRaises(ValueError):
                package.build(d, BOARD, root_name=bad)
        with self.assertRaises(ValueError):
            package.build(d, dict(BOARD, counts=[3, 2], restore_sources=['a', 'b']), vendor_restore=True,
                          root_name='rootfs.cpio.gz')


class BootGuardTests(unittest.TestCase):
    def test_entry_preserves_header_and_returns_to_original_branch(self):
        mod = runpy.run_path(str(ROOT / 'boot/p1-bootguard.py'))
        image = bytearray(256)
        image[56:60] = b'ARM\x64'
        struct.pack_into('<I', image, 4, 0x14000010)
        struct.pack_into('<Q', image, 16, 4096)
        code = bytes(mod['GUARD_BYTES'] - 4) + mod['branch'](0)
        result = mod['guard'](bytes(image), code)
        self.assertEqual(result[4:256], image[4:])
        def target(pc):
            imm = struct.unpack_from('<I', result, pc)[0] & 0x3ffffff
            if imm & (1 << 25): imm -= 1 << 26
            return pc + 4 * imm
        self.assertEqual(target(0), len(image))
        self.assertEqual(target(len(result)-4), 4)
        struct.pack_into('<Q', image, 16, 256)
        with self.assertRaises(ValueError): mod['guard'](bytes(image), code)
        struct.pack_into('<Q', image, 16, 4096)
        struct.pack_into('<Q', image, 8, 0x80000)
        with self.assertRaises(ValueError): mod['guard'](bytes(image), code)

    def test_guard_assembles_to_the_checked_size(self):
        gcc, objcopy = shutil.which('aarch64-linux-gnu-gcc'), shutil.which('aarch64-linux-gnu-objcopy')
        if not gcc or not objcopy: self.skipTest('no aarch64 cross toolchain')
        mod = runpy.run_path(str(ROOT / 'boot/p1-bootguard.py'))
        with tempfile.TemporaryDirectory() as d:
            subprocess.run([gcc, '-c', str(ROOT / 'boot/p1-bootguard.S'), '-o', f'{d}/g.o'], check=True)
            subprocess.run([objcopy, '-O', 'binary', '-j', '.text', f'{d}/g.o', f'{d}/g.bin'], check=True)
            code = Path(f'{d}/g.bin').read_bytes()
        self.assertEqual(len(code), mod['GUARD_BYTES'])
        self.assertEqual(code[-4:], mod['branch'](0))

    def test_crash_restarts_boot_fpvos_until_the_last_try(self):
        # Runs the guard itself under qemu-aarch64, with its two register pages
        # mapped at their physical addresses (the test build returns at the end).
        gcc, qemu = shutil.which('aarch64-linux-gnu-gcc'), shutil.which('qemu-aarch64')
        if not gcc or not qemu: self.skipTest('no aarch64 cross toolchain or qemu-aarch64')
        harness = r'''
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
void p1_bootguard(void);
static volatile uint32_t *page(uintptr_t at)
{
    void *p = mmap((void *)at, 4096, PROT_READ | PROT_WRITE,
                   MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
    if (p != (void *)at) exit(2);
    return p;
}
int main(int argc, char **argv)
{
    volatile uint32_t *scratch = page(0x0a106000) + 0x138 / 4, *wdt = page(0x01600000);
    (void)argc;
    *scratch = strtoul(argv[1], NULL, 0);
    p1_bootguard();
    printf("%#x %#x %#x %#x\n", *scratch, wdt[0], wdt[1], wdt[3]);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as d:
            Path(f'{d}/h.c').write_text(harness)
            subprocess.run([gcc, '-static', '-O1', '-DP1_BOOTGUARD_TEST', f'{d}/h.c',
                            str(ROOT / 'boot/p1-bootguard.S'), '-o', f'{d}/h'], check=True)
            def boot(scratch):
                out = subprocess.run([qemu, f'{d}/h', hex(scratch)], capture_output=True,
                                     text=True, check=True).stdout.split()
                value, enable, top, _ = (int(x, 16) for x in out)
                self.assertEqual((enable, top), (1, 0xff))  # watchdog armed every time
                return value
            # Power-up, then two panics/hangs in a row: fpvOS again, bit 0 clear.
            self.assertEqual(boot(0), 0x102)
            self.assertEqual(boot(0x102), 0x202)
            # The third reset in a row asks the SPL for the USB downloader.
            self.assertEqual(boot(0x202), 3)
            self.assertEqual(boot(0xf02), 3)
            # syscon-reboot-mode's normal restart (2) and a power cycle (0) start over.
            self.assertEqual(boot(2), 0x102)

if __name__=='__main__': unittest.main()
