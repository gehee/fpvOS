# SPDX-License-Identifier: GPL-2.0-or-later
"""P1 recovery selection and activation ordering, with file-backed UBI faults."""
import os
import runpy
import shutil
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
import zlib
from test_update import ROOT, SRC

BACKEND = ROOT / 'br-external/package/fpvos-update/backends/p1-air'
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
# kernel with a damaged bundle, 'e' erased, 'x' stock's kernel and 'y' fpvOS's
# kernel with a writable volume whose header cannot be read.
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
           'r0sf':1,'r1fs':0,'r0sd':1,'r0se':1,
           # an install interrupted while writing its volume, retried
           's0sy':1,'s1ys':0,'r0sy':1,'r1ys':0,
           'r0ys':0,'r1sy':1,          # an update interrupted the same way
           'r0sx':1,'s0sx':1}          # beside a stock bank that cannot boot
# (fault, scenario) -> what the refusal says.
REFUSALS = {('ok','s0sb'):b'cannot be used',('ok','s1bs'):b'cannot be used',('ok','s0bb'):b'cannot be used',
            ('ok','r0us'):b'boot into update mode',('ok','r1su'):b'boot into update mode',
            ('ok','r0es'):b'cannot be told',('ok','r0bs'):b'cannot be told',('ok','r1ee'):b'cannot be told',
            # stock's kernel over a root that cannot be read is not stock:
            # the other bank (stock here) is never taken for the target
            ('ok','r0xs'):b'cannot be told',('ok','r1sx'):b'cannot be told'}
# Scenario -> the bank "stock" selects (None: refused).
STOCK_BANKS = {'r0fs':1,'r1sf':0,'r0us':1,'r1su':0,'r0ds':1,   # from fpvOS, booted or in its recovery
               'r0ss':0,'r1ss':1,'r0sf':0,                     # RAM recovery over a booted stock
               's0bs':0,'s1sb':1,'s0bf':0,                     # stock itself
               'r0ff':None,'r0fe':None,'r0fb':None,'r0fd':None,'r0uu':None,'r0fu':None,'r0es':1,
               'r0fx':None,'r0xx':None,'r0fy':None,'r0xs':1,'r0ys':1,'s0bx':0}


def every_scenario():
    for runtime in 'sr':
        for active in '01':
            for a in 'fsbudexy':
                for b in 'fsbudexy':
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
        common=['cc','-O2','-Wall','-Wextra','-Werror','-ffunction-sections','-fdata-sections','-I'+str(SRC),'-DP1_WORK="work"','-DP1_ROOT_IMAGES="root"']+getattr(cls,'config_flags',[])
        renames=['p1_preflight','p1_stock','p1_state_mount','p1_state_unmount','p1_bundle_read','p1_bundle_write','p1_bundle_present','p1_active_bank','p1_mtd','p1_gpt_read']
        subprocess.run(common+['-D'+s+'=unused_'+s for s in renames]+['-c',str(BACKEND/'storage.c'),'-o',str(cls.build/'storage.o')],check=True)
        subprocess.run(common+[str(Path(__file__).with_name('p1_transaction_sim.c')),str(cls.build/'storage.o'),str(SRC/'bootstrap-common.c'),'-Wl,--gc-sections','-Wl,--wrap=execlp','-Wl,--wrap=lstat','-o',str(cls.build/'transaction')],check=True)
        subprocess.run(common+[str(Path(__file__).with_name('p1_flash_sim.c')),str(cls.build/'storage.o'),'-Wl,--gc-sections','-Wl,--wrap=open','-Wl,--wrap=ioctl','-Wl,--wrap=pwrite','-Wl,--wrap=pread','-Wl,--wrap=fsync','-o',str(cls.build/'flash')],check=True)
        subprocess.run(common+[str(Path(__file__).with_name('p1_volume_sim.c')),'-Wl,--gc-sections','-Wl,--wrap=open','-Wl,--wrap=__open_2','-Wl,--wrap=opendir','-Wl,--wrap=access','-Wl,--wrap=ioctl','-o',str(cls.build/'volume')],check=True)
        (cls.build/'layout.c').write_text('#include <stdio.h>\n#include "'+str(BACKEND/'layout.h')+'"\nint main(void) { unsigned char g[2][AR9311_GPT_BYTES]; if (fread(g,1,sizeof(g),stdin)!=sizeof(g)) return 2; return !p1_layout_valid(g); }\n')
        subprocess.run(common+[str(cls.build/'layout.c'),'-o',str(cls.build/'layout')],check=True)
        (cls.build/'why.c').write_text('#include <stdio.h>\n#include "'+str(BACKEND/'layout.h')+'"\nint main(void) { unsigned char g[2][AR9311_GPT_BYTES]; char why[160]; unsigned r=9,b=9; if (fread(g,1,sizeof(g),stdin)!=sizeof(g)) return 2; if (p1_layout_why(g,&r,&b,why,sizeof(why))) printf("ok %u %u\\n",r,b); else puts(why); return 0; }\n')
        subprocess.run(common+[str(cls.build/'why.c'),'-o',str(cls.build/'why')],check=True)

    @classmethod
    def tearDownClass(cls): cls.temp.cleanup()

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

    def present(self,content=None,app='userapp'):
        """p1_bundle_present for the bundle volume laid out by volume(), its
        node holding CONTENT."""
        with tempfile.TemporaryDirectory() as t:
            d=Path(t)
            bank=getattr(self,'app_partition',('userapp0',))[0][-1]
            for n,(mtd,offset,size,name,ebs) in enumerate((('usr_data',0x7100000,0x600000,'usrdata',40),(*getattr(self,'app_partition',('userapp0',0x1700000)),0x2d00000,app,353))):
                for path,text in {f'sys/class/mtd/mtd{n}/name':mtd,f'sys/class/mtd/mtd{n}/offset':str(offset),
                                  f'sys/class/ubi/ubi{n}/mtd_num':str(n),f'sys/class/ubi/ubi{n}/ro_mode':'0',
                                  f'sys/class/ubi/ubi{n}_0/name':name,f'sys/class/ubi/ubi{n}_0/type':'dynamic',
                                  f'sys/class/ubi/ubi{n}_0/reserved_ebs':str(ebs),
                                  f'sys/class/ubi/ubi{n}_0/usable_eb_size':'126976'}.items():
                    (d/path).parent.mkdir(parents=True,exist_ok=True);(d/path).write_text(text+'\n')
                (d/'dev').mkdir(exist_ok=True)
                (d/f'dev/ubi{n}_0').write_bytes(content if n==1 and content is not None else b'')
                with open(d/f'dev/mtd{n}','wb') as f: f.truncate(size)
            r=subprocess.run([str(self.build/'volume'),'present'+bank],cwd=d,capture_output=True,text=True)
            self.assertEqual(r.returncode,0,r.stderr)
            return int(r.stdout)

    def test_the_bundle_volume_says_what_it_holds(self):
        self.assertEqual(self.present(b'FPVOSUP1'+bytes(504)),1)
        # stock's root (a squashfs), or an empty volume: readable, not a bundle
        self.assertEqual(self.present(b'hsqs'+bytes(508)),0)
        self.assertEqual(self.present(b'\xff'*512),0)
        # a header that cannot be read (here short; on the unit an interrupted
        # volume update or an ECC failure) is never "something else", i.e. stock
        self.assertEqual(self.present(b''),-2)
        self.assertEqual(self.present(b'FPVOSUP1'),-2)
        # not the expected volume: unusable
        self.assertEqual(self.present(b'FPVOSUP1'+bytes(504),app='rootfs'),-1)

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
        # Another kernel - stock's - or one whose name does not start "fpvOS ".
        self.assertEqual(self.kernel_kind(self.kernel_header(b'Linux-4.9.38')),0)
        self.assertEqual(self.kernel_kind(self.kernel_header(b'fpvOS')),0)
        self.assertEqual(self.kernel_kind(self.kernel_header(b'fpvOSX recovery')),0)
        # Any fpvOS image's kernel is never stock's: another P1 unit's (an older
        # goggles-only build on a ground unit), or another build of ours.
        for other in (b'fpvOS P1 recovery',b'fpvOS P1 goggles recovery',b'fpvOS P1 ground recovery',
                      b'fpvOS SteadyDigital recovery',ours+b' 2'):
            self.assertEqual(self.kernel_kind(self.kernel_header(other)),1,other)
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

    def transaction(self,mode,banks='r0fs'):
        """An install. BANKS: what runs, the booted bank, then what bank 0
        and bank 1 hold (p1_transaction_sim.c)."""
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);d=Path(temp.name)
        (d/'work/state/fpvos-boot').mkdir(parents=True,mode=0o700)
        (d/'work/state/fpvos-boot/owner').write_text('fpvOS P1 boot agent 1\n')
        (d/'work/state/fpvos-boot/fpvos-update').write_bytes(b'old agent')
        (d/'work/state/sirius-clean-system-flag').write_text('web:/usrdata/fpvos-boot/boot.sh\n' if mode!='foreign' else 'usb:vendor\n')
        for bank in (0,1): (d/f'volume{bank}').write_bytes(b'previous volume %d' % bank)
        (d/'upload').write_bytes(b'valid verified snapshot')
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
        self.assertEqual((d/'volume0').read_bytes(),b'valid verified snapshot')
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
                self.assertEqual((d/f'volume{target}').read_bytes(),b'valid verified snapshot')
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
        for fault in ('verify','gzip','select-stock','kernel','dtb','write','readback','corrupt','foreign'):
            for banks in ('r0fs','s0ss'):
                target=self.TARGETS[banks]
                with self.subTest(fault=fault,banks=banks):
                    d,r,events=self.transaction(fault,banks)
                    self.assertNotEqual(r.returncode,0)
                    self.assertNotIn('activate',events)
                    self.assertEqual((d/f'volume{1-target}').read_bytes(),b'previous volume %d' % (1-target))
                    if fault in ('verify','gzip','select-stock','kernel','dtb','foreign'):
                        self.assertNotIn('write',events)
                        self.assertEqual((d/f'volume{target}').read_bytes(),b'previous volume %d' % target)
                    if fault=='write':
                        self.assertEqual((d/f'volume{target}').read_bytes(),b'torn update')
                    if fault in ('write','readback','corrupt'):
                        self.assertFalse((d/'work/state/sirius-clean-system-flag').exists())

    def nand(self,mode,banks='r0fs',flag=None):
        """nand boot or nand clean (MODE "boot"/"clean", "...:nomount" when
        stock's usr_data cannot be mounted), the booted bank holding fpvOS."""
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);d=Path(temp.name)
        (d/'work/state').mkdir(parents=True,mode=0o700)
        (d/'work/state/sirius-clean-system-flag').write_text('web:/usrdata/fpvos-boot/boot.sh\n')
        if flag is not None: (d/'work/state/fpvos-update-clean').write_text(flag)
        for bank in (0,1): (d/f'volume{bank}').write_bytes(b'previous volume %d' % bank)
        r=subprocess.run([str(self.build/'transaction'),mode,banks],cwd=d,capture_output=True)
        events=(d/'events').read_text().splitlines() if (d/'events').exists() else []
        return d,r,events

    def test_a_boot_reads_and_checks_the_booted_bank(self):
        d,r,events=self.nand('boot')
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertIn('readback@0',events)
        self.assertIn('compare-kernel@0',events)
        self.assertIn('compare-dtb@0',events)
        self.assertEqual((d/'work/boot.fwu').read_bytes(),b'previous volume 0')

    def test_a_clean_request_stops_the_boot_once(self):
        d,r,events=self.nand('boot',flag='1\n')
        self.assertEqual(r.returncode,10,r.stderr)
        self.assertNotIn('readback',events)
        self.assertFalse((d/'work/state/fpvos-update-clean').exists())

    def test_a_boot_without_usr_data_boots_fpvos(self):
        # Stock's usr_data missing or not mountable: no clean request can be
        # read, and the installed fpvOS boots instead of USB recovery.
        d,r,events=self.nand('boot:nomount')
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertIn(b'usr_data cannot be mounted',r.stderr)
        self.assertIn('readback@0',events)
        self.assertNotIn('unmount',events)
        # nothing selected or written, stock's hook left as it is
        for touched in ('select-stock','activate','kernel','dtb','write'): self.assertNotIn(touched,events)
        self.assertTrue((d/'work/state/sirius-clean-system-flag').exists())

    def test_a_boot_still_refuses_a_bad_bundle_without_usr_data(self):
        d,r,events=self.nand('boot:nomount:readback')
        self.assertNotEqual(r.returncode,0)

    def test_clean_and_install_still_refuse_without_usr_data(self):
        d,r,events=self.nand('clean:nomount')
        self.assertNotEqual(r.returncode,0)
        self.assertNotEqual(r.returncode,10)
        d,r,events=self.nand('clean')
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual((d/'work/state/fpvos-update-clean').read_text(),'1\n')
        for banks in ('r0fs','s0ss','r0ss'):
            with self.subTest(banks=banks):
                d,r,events=self.transaction('nomount',banks)
                self.assertNotEqual(r.returncode,0)
                for touched in ('select-stock','kernel','dtb','write','activate'): self.assertNotIn(touched,events)
                for bank in (0,1): self.assertEqual((d/f'volume{bank}').read_bytes(),b'previous volume %d' % bank)
                self.assertTrue((d/'work/state/sirius-clean-system-flag').exists())

    def test_changed_upload_cannot_replace_verified_snapshot(self):
        d,r,events=self.transaction('mutate')
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual((d/'upload').read_bytes(),b'changed')
        self.assertEqual((d/'volume0').read_bytes(),b'valid verified snapshot')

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
