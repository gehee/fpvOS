#!/bin/sh
# install-sim.sh's other half: a unit whose stock 2.1.2 runs from bank 1, by
# the backup GPT record, with record 0 erased (a tester's, 2026-12-04:
# stock-2.1.2-gpt-backup-bank1.bin). fpvOS must go to bank 0 and be selected
# by record 0, with stock's bank 1 and its backup record never written.
#   install-sim-bank1.sh <stock-root-dir> <fpvos-p1-aio-install.tar> <work-dir> [factory]
# With "factory", the unit's backup record is in the factory's form (a
# tester's, 2026-12-22: stock-2.1.2-gpt-backup-bank1-factory.bin).
# Run as root on an arm64 host or container (chroot).
set -eu
stock=$1 tar=$2 w=$3
here=$(cd "$(dirname "$0")/.." && pwd)
form=${4:+-$4}
unit=$here/stock-2.1.2-gpt-backup-bank1$form.bin
other=$here/stock-2.1.2-gpt-backup-bank1.bin
[ -n "$form" ] || other=$here/stock-2.1.2-gpt-backup-bank1-factory.bin
rm -rf "$w"; mkdir -p "$w"
cp -a "$stock" "$w/root"
r=$w/root
mkdir -p "$r/proc" "$r/dev" "$r/tmp" "$r/usr/usrdata" "$r/sys/class/mtd"
rm -f "$r/dev/zero" "$r/dev/null"
mknod "$r/dev/zero" c 1 5; mknod "$r/dev/null" c 1 3
printf '{\n\t"software_version":     "2.1.2.rel"\n}\n' > "$r/usr/usrdata/sdk_version.json"
cp "$here/proc-mtd.expected" "$r/proc/mtd"
echo 'console=ttyS0,1152000 loglevel=1,quiet mem=128m root=/dev/mtdblock17 rootfstype=squashfs rootwait ro mtdparts=artosyn_qspi:... part_info=5463' > "$r/proc/cmdline"
tail -n +2 "$here/proc-mtd.expected" | while read -r dev size erase name; do
    n=${dev#mtd}; n=${n%:}; name=${name#\"}; name=${name%\"}
    d=$r/sys/class/mtd/mtd$n; mkdir -p "$d"
    echo "$name" > "$d/name"; echo nor > "$d/type"; echo $((0x$size)) > "$d/size"
    head -c $((0x$size)) /dev/zero | tr '\000' '\377' > "$r/dev/mtd$n"
done
# Stock's backup record at the flash's end; record 0 (mtd4) erased. Stock in
# bank 1 and an older one in bank 0, as marks to find again.
dd if="$unit" of="$r/dev/mtd0" bs=4096 seek=$((0x1ffb000 / 4096)) conv=notrunc 2>/dev/null
for n in 13 15 17; do printf 'stock on bank 1, mtd%s' $n | dd of="$r/dev/mtd$n" conv=notrunc 2>/dev/null; done
for n in 12 14 16; do printf 'an older stock on bank 0, mtd%s' $n | dd of="$r/dev/mtd$n" conv=notrunc 2>/dev/null; done
cat > "$r/etc/flash_erase" <<'EOF'
#!/bin/sh
# simulated mtd-utils flash_erase: -q DEV START COUNT, 4 KiB sectors -> 0xff
[ "$1" = -q ] && shift
dev=$1 start=$2 count=$3
head -c $((count * 4096)) /dev/zero | tr '\000' '\377' |
    dd of="$dev" bs=4096 seek=$((start / 4096)) conv=notrunc 2>/dev/null
EOF
chmod +x "$r/etc/flash_erase"

# The bundle for this unit, as the Flasher Companion makes it: the build's,
# with gpt-head.bin (mkgptbank.py --from-backup on its backup record) and
# gpt1.sha256 in place of gpt-tail.bin and gpt0.sha256.
u=$w/unit; mkdir -p "$u"; tar -xf "$tar" -C "$u"; b=$u/fpvos-p1-aio-install
rm -f "$b/gpt-tail.bin" "$b/gpt0.sha256"
python3 "$here/mkgptbank.py" --from-backup "$unit" "$b/gpt-head.bin"
sha256sum < "$unit" | cut -d' ' -f1 > "$b/gpt1.sha256"
pack() {
    (cd "$b" && sha256sum kernel.img betafpv-p1-aio.dtb rootfs.squashfs gpt-head.bin gpt1.sha256 install.sh proc-mtd.expected > SHA256SUMS)
    tar --format=ustar --owner=0 --group=0 --numeric-owner --mtime=@0 --sort=name -C "$u" -cf "$1" fpvos-p1-aio-install
}
pack "$w/unit.tar"
bundle=$w/unit.tar
run() { chroot "$r" /bin/sh -c "cd /tmp && rm -rf fpvos-p1-aio-install && tar -xf - && sh fpvos-p1-aio-install/install.sh $1" < "$bundle"; }

fail=0
ff() { head -c "$1" /dev/zero | tr '\000' '\377'; }
sumof() { md5sum | cut -d' ' -f1; }
headsum() { dd if="$r/dev/mtd4" bs=4096 count=5 2>/dev/null | sumof; }
# What must never change: stock's bank 1, its backup record and everything
# else of the flash's own file, and the partitions fpvOS has no business in.
stocks() { for n in 0 1 2 3 5 6 7 8 9 10 11 13 15 17; do md5sum < "$r/dev/mtd$n"; done | sumof; }
stock_before=$(stocks)
untouched() { [ "$(stocks)" = "$stock_before" ] && echo "PASS stock's bank 1, its record and the rest untouched ($1)" || { echo "FAIL stock's side changed ($1)"; fail=1; }; }

echo "== the reference bundle (a bank-0 unit's) refuses"
if bundle=$tar run check 2>&1 | grep -q "STOP: stock runs from bank 1 here, and this bundle is for a unit on bank 0"; then echo PASS; else echo FAIL; fail=1; fi
echo "== check"; run check
[ "$(headsum)" = "$(ff 20480 | sumof)" ] && echo "PASS check wrote nothing" || { echo "FAIL check wrote"; fail=1; }
echo "== select before stage 1 refuses"
if run select 2>&1 | grep -q 'does not hold this bundle'; then echo PASS; else echo FAIL; fail=1; fi
echo "== bank1 (stage 1: here it writes bank 0)"; run bank1 | tee "$w/stage1.log"
grep -q 'fpvOS: bank 0 written and verified' "$w/stage1.log" && echo PASS || { echo FAIL; fail=1; }
[ "$(headsum)" = "$(ff 20480 | sumof)" ] && echo "PASS stage 1 leaves the gpt partition erased" || { echo "FAIL stage 1 wrote the gpt partition"; fail=1; }
untouched "stage 1"
echo "== select"; run select | tee "$w/stage2.log"
grep -q 'fpvOS: selected' "$w/stage2.log" && grep -q 'Stock stays on bank 1' "$w/stage2.log" && echo PASS || { echo FAIL; fail=1; }
same() { # file dev
    n=$(wc -c < "$1")
    dd if="$2" bs=4096 count=$(( n / 4096 )) 2>/dev/null > "$w/x"
    cmp -s "$1" "$w/x" && echo "PASS $(basename "$1") at $(basename "$2")" || { echo "FAIL $(basename "$1") at $(basename "$2")"; fail=1; }
}
same "$b/kernel.img" "$r/dev/mtd12"
same "$b/betafpv-p1-aio.dtb" "$r/dev/mtd14"
same "$b/rootfs.squashfs" "$r/dev/mtd16"
same "$b/gpt-head.bin" "$r/dev/mtd4"
cmp -s "$here/tests/gpt-head-bank1$form.bin" "$b/gpt-head.bin" && echo "PASS the record is the fixture's" || { echo "FAIL record differs from the fixture"; fail=1; }
[ "$(dd if="$r/dev/mtd4" bs=4096 skip=5 2>/dev/null | sumof)" = "$(ff $((0x10000 - 0x5000)) | sumof)" ] &&
    echo "PASS the rest of the gpt partition untouched" || { echo "FAIL the gpt partition written past the record"; fail=1; }
untouched "stage 2"
# What the boot loader would do with the two records now (its rule, read from
# stock's SPL): each valid by signature, header CRC, own LBA and entries CRC;
# the higher generation wins, record 0 on a tie.
python3 - "$r/dev/mtd4" "$r/dev/mtd0" <<'PY' && echo "PASS the SPL's rule picks record 0, bank 0" || { echo "FAIL the SPL's rule"; fail=1; }
import struct, sys, zlib
r0 = open(sys.argv[1], 'rb').read(0x4400)
f = open(sys.argv[2], 'rb'); f.seek(0x2000000 - 0x4200); t = f.read(0x4200)
r1 = bytes(512) + t[0x4000:] + t[:0x4000]          # as the SPL lays record 1 out
def valid(r, backup):
    h = r[512:604]
    if h[:8] != b'EFI PART': return False
    c = bytearray(h); c[16:20] = bytes(4)
    if zlib.crc32(c) != struct.unpack_from('<I', h, 16)[0]: return False
    my, last = struct.unpack_from('<Q', h, 24)[0], struct.unpack_from('<Q', h, 48)[0]
    if my != (last + 0x21 if backup else 1): return False
    n, size = struct.unpack_from('<II', h, 80)
    return zlib.crc32(r[1024:1024 + n * size]) == struct.unpack_from('<I', h, 88)[0]
gen = lambda r: struct.unpack_from('<I', r, 532)[0]
assert valid(r0, False) and valid(r1, True), (valid(r0, False), valid(r1, True))
pick = r0 if gen(r0) >= gen(r1) else r1
assert pick is r0 and gen(r0) == 2 and gen(r1) == 1
active = set()
for i in range(13):
    e = pick[1024 + i * 128:][:128]
    if struct.unpack_from('<Q', e, 48)[0] >> 47 & 1:
        active.add(e[56:].decode('utf-16-le', 'replace').split('\0')[0])
assert active == {'vendor', 'factory', 'usr_data', 'env1', 'uboot1', 'kernel0', 'dtb0', 'userapp0'}, active
PY

echo "== the whole record with stock running is reported"
if run check 2>&1 | grep -q "the gpt partition holds fpvOS's whole boot record, yet stock is running"; then echo PASS; else echo FAIL; fail=1; fi
echo "== the record without its first sector (a cut erase) is known, and stage 1 erases it"
ff 4096 | dd of="$r/dev/mtd4" conv=notrunc 2>/dev/null
before=$(headsum)
if run check 2>&1 | grep -q "the gpt partition holds part of fpvOS's boot record"; then echo PASS; else echo FAIL; fail=1; fi
[ "$(headsum)" = "$before" ] && echo "PASS check wrote nothing" || { echo "FAIL check changed the gpt partition"; fail=1; }
run bank1 > "$w/again.log" 2>&1 || { cat "$w/again.log"; echo FAIL; fail=1; }
grep -q "erasing what is left of fpvOS's boot record" "$w/again.log" && [ "$(headsum)" = "$(ff 20480 | sumof)" ] &&
    echo "PASS stage 1 erased it and ran" || { echo "FAIL leftovers not erased"; fail=1; }
echo "== a record cut before its header (a cut write) is known too"
dd if="$b/gpt-head.bin" of="$r/dev/mtd4" bs=512 skip=2 seek=2 conv=notrunc 2>/dev/null
if run check 2>&1 | grep -q "the gpt partition holds part of fpvOS's boot record"; then echo PASS; else echo FAIL; fail=1; fi
run select > "$w/again2.log" 2>&1 || { cat "$w/again2.log"; echo FAIL; fail=1; }
same "$b/gpt-head.bin" "$r/dev/mtd4"
echo "== something else in the gpt partition refuses"
printf 'not fpvOS' | dd of="$r/dev/mtd4" bs=1 seek=$((0x2000)) conv=notrunc 2>/dev/null
before=$(headsum)
if run bank1 2>&1 | grep -q "STOP: the gpt partition holds something that is not fpvOS's"; then echo PASS; else echo FAIL; fail=1; fi
[ "$(headsum)" = "$before" ] && echo "PASS nothing written" || { echo "FAIL the gpt partition was written"; fail=1; }
ff 20480 | dd of="$r/dev/mtd4" conv=notrunc 2>/dev/null
untouched "the leftovers"

# What only the unit can catch: a bundle whose sums and record-1 SHA-256 are
# right, with a record 0 that is not that record with bank 0 selected.
crcs() { python3 - "$1" <<'PY'
import struct, sys, zlib
d = bytearray(open(sys.argv[1], 'rb').read())
struct.pack_into('<I', d, 512 + 88, zlib.crc32(bytes(d[1024:1024 + 16384])))
d[528:532] = bytes(4); struct.pack_into('<I', d, 528, zlib.crc32(bytes(d[512:604])))
open(sys.argv[1], 'wb').write(d)
PY
}
poke() { printf "$3" | dd of="$1" bs=1 seek=$(($2)) conv=notrunc 2>/dev/null; }
t=$b/gpt-head.bin; good=$w/head.good; cp "$t" "$good"
before=$(headsum)
refuses() {
    pack "$w/bad.tar"
    if bundle=$w/bad.tar run select 2>&1 | grep -q "STOP: the bundle's boot record (gpt-head.bin) is not this unit's"; then
        [ "$(headsum)" = "$before" ] && echo "PASS refused: $1" || { echo "FAIL written: $1"; fail=1; }
    else echo "FAIL not refused: $1"; fail=1; fi
    cp "$good" "$t"
}
echo "== a record 0 that is not this unit's backup record with bank 0 selected refuses"
poke "$t" "1024 + 5 * 128 + 53" '\200'; poke "$t" "1024 + 6 * 128 + 53" '\000'; crcs "$t"; refuses "uboot0 made active too"
poke "$t" "1024 + 11 * 128 + 53" '\000'; crcs "$t"; refuses "userapp0 not active"
poke "$t" "1024 + 8 * 128 + 53" '\200'; crcs "$t"; refuses "kernel1 left active"
poke "$t" "1024 + 7 * 128 + 32" '\201'; crcs "$t"; refuses "kernel0 moved"
poke "$t" "512 + 20" '\003'; crcs "$t"; refuses "generation 3"
poke "$t" "512 + 24" '\002'; crcs "$t"; refuses "not at LBA 1"
poke "$t" "512 + 72" '\003'; crcs "$t"; refuses "the entries placed elsewhere"
poke "$t" "512 + 56" '\125'; crcs "$t"; refuses "another disk GUID"
poke "$t" "1024 + 16" '\125'; crcs "$t"; refuses "another partition GUID"
poke "$t" "1024 + 3 * 128 + 126" '\125'; crcs "$t"; refuses "an entry's last bytes changed"
poke "$t" "1024 + 100 * 128 + 16" '\125'; crcs "$t"; refuses "a GUID in an unused entry"
poke "$t" "1024 + 300" '\125'; refuses "entries their CRC does not cover"
poke "$t" "512 + 40" '\201'; refuses "a header its CRC does not cover"
poke "$t" 100 '\001'; refuses "another protective MBR"
python3 "$here/mkgptbank.py" --from-backup "$other" "$t"; refuses "a record 0 in the other form"
poke "$t" 18000 '\000'; refuses "something after the record"
python3 "$here/mkgptbank.py" "$here/stock-2.1.2-gpt-primary.bin" "$w/tail.f" && head -c 20480 "$w/tail.f" > "$t"; refuses "a bank-0 unit's backup record in its place"

echo "== a backup record that is not the bundle's, or not such a unit's, refuses"
taildev() { dd if="$1" of="$r/dev/mtd0" bs=4096 seek=$((0x1ffb000 / 4096)) conv=notrunc 2>/dev/null; }
odd=$w/odd.bin; cp "$unit" "$odd"; poke "$odd" "0x4e00 + 56" '\125'
python3 - "$odd" <<'PY'
import struct, sys, zlib
d = bytearray(open(sys.argv[1], 'rb').read()); d[0x4e10:0x4e14] = bytes(4)
struct.pack_into('<I', d, 0x4e10, zlib.crc32(bytes(d[0x4e00:0x4e5c]))); open(sys.argv[1], 'wb').write(d)
PY
taildev "$odd"
run check > "$w/gpt1.log" 2>&1 && { echo "FAIL check passed"; fail=1; }
grep -q "STOP: GPT record 1 is not the one this bundle was made for" "$w/gpt1.log" && grep -q '^fpvOS: gpt1 004e30 ' "$w/gpt1.log" &&
    echo "PASS another unit's record refused, with its bytes" || { cat "$w/gpt1.log"; echo FAIL; fail=1; }
# the right SHA-256 for a record that is not the layout: uboot0 active instead of uboot1
cp "$unit" "$odd"; poke "$odd" "0xe00 + 5 * 128 + 53" '\200'; poke "$odd" "0xe00 + 6 * 128 + 53" '\000'
python3 - "$odd" <<'PY'
import struct, sys, zlib
d = bytearray(open(sys.argv[1], 'rb').read())
struct.pack_into('<I', d, 0x4e00 + 88, zlib.crc32(bytes(d[0xe00:0x4e00]))); d[0x4e10:0x4e14] = bytes(4)
struct.pack_into('<I', d, 0x4e10, zlib.crc32(bytes(d[0x4e00:0x4e5c]))); open(sys.argv[1], 'wb').write(d)
PY
taildev "$odd"
sha256sum < "$odd" | cut -d' ' -f1 > "$b/gpt1.sha256"; pack "$w/odd.tar"
if bundle=$w/odd.tar run select 2>&1 | grep -q "STOP: GPT record 1 is not a bank-1 stock 2.1.2 unit's"; then
    [ "$(headsum)" = "$before" ] && echo "PASS another layout refused" || { echo "FAIL written"; fail=1; }
else echo FAIL; fail=1; fi
# Each form's flags are checked, and in the factory's the leftover bytes too.
cp "$unit" "$odd"; poke "$odd" "0xe00 + 2 * 128 + 120" '\003'; crcs1() { python3 - "$1" <<'PY'
import struct, sys, zlib
d = bytearray(open(sys.argv[1], 'rb').read())
struct.pack_into('<I', d, 0x4e00 + 88, zlib.crc32(bytes(d[0xe00:0x4e00]))); d[0x4e10:0x4e14] = bytes(4)
struct.pack_into('<I', d, 0x4e10, zlib.crc32(bytes(d[0x4e00:0x4e5c]))); open(sys.argv[1], 'wb').write(d)
PY
}
odd_refuses() { # what
    crcs1 "$odd"; taildev "$odd"; sha256sum < "$odd" | cut -d' ' -f1 > "$b/gpt1.sha256"; pack "$w/odd.tar"
    if bundle=$w/odd.tar run select 2>&1 | grep -q "STOP: GPT record 1 is not a bank-1 stock 2.1.2 unit's"; then
        [ "$(headsum)" = "$before" ] && echo "PASS refused: $1" || { echo "FAIL written: $1"; fail=1; }
    else echo "FAIL not refused: $1"; fail=1; fi
}
odd_refuses "an entry's flag changed"
if [ -n "$form" ]; then
    cp "$unit" "$odd"; poke "$odd" "0xe00 + 2 * 128 + 124" '\125'; odd_refuses "leftover bytes in the factory's form"
fi
taildev "$unit"
sha256sum < "$unit" | cut -d' ' -f1 > "$b/gpt1.sha256"
untouched "the refusals"

echo "== this unit's bundle on a unit that runs stock from bank 0 refuses"
sed -i 's/mtdblock17/mtdblock16/' "$r/proc/cmdline"
if run check 2>&1 | grep -q "STOP: stock runs from bank 0 here, and this bundle is for a unit on bank 1"; then echo PASS; else echo FAIL; fail=1; fi
sed -i 's/mtdblock16/mtdblock17/' "$r/proc/cmdline"
echo "== and once more, whole: check, stage 1, stage 2"
for m in check bank1 select; do run $m > "$w/final-$m.log" 2>&1 || { cat "$w/final-$m.log"; echo "FAIL $m"; fail=1; }; done
same "$good" "$r/dev/mtd4"
untouched "the end"
exit $fail
