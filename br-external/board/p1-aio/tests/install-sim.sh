#!/bin/sh
# Runs install.sh with stock 2.1.2's own busybox and tools (an arm64 chroot of
# stock's root) against a simulated stock AIO: /proc, /sys/class/mtd and
# /dev/mtdN are files, flash_erase writes 0xff. Then checks what "install"
# left on the simulated flash, and that a second run refuses.
#   install-sim.sh <stock-root-dir> <fpvos-p1-aio-install.tar> <work-dir>
# Run as root on an arm64 host or container (chroot).
set -eu
stock=$1 tar=$2 w=$3
here=$(cd "$(dirname "$0")/.." && pwd)
rm -rf "$w"; mkdir -p "$w"
cp -a "$stock" "$w/root"
r=$w/root
mkdir -p "$r/proc" "$r/dev" "$r/tmp" "$r/usr/usrdata" "$r/sys/class/mtd"
rm -f "$r/dev/zero" "$r/dev/null"
mknod "$r/dev/zero" c 1 5; mknod "$r/dev/null" c 1 3
printf '{\n\t"software_version":     "2.1.2.rel"\n}\n' > "$r/usr/usrdata/sdk_version.json"
cp "$here/proc-mtd.expected" "$r/proc/mtd"
echo 'console=ttyS0,1152000 loglevel=1,quiet mem=128m root=/dev/mtdblock16 rootfstype=squashfs rootwait ro mtdparts=artosyn_qspi:... part_info=2735' > "$r/proc/cmdline"
# mtd devices: index name size (hex), from stock's /proc/mtd
tail -n +2 "$here/proc-mtd.expected" | while read -r dev size erase name; do
    n=${dev#mtd}; n=${n%:}; name=${name#\"}; name=${name%\"}
    d=$r/sys/class/mtd/mtd$n; mkdir -p "$d"
    echo "$name" > "$d/name"; echo nor > "$d/type"; echo $((0x$size)) > "$d/size"
    head -c $((0x$size)) /dev/zero | tr '\000' '\377' > "$r/dev/mtd$n"
done
# stock's GPT record 0 at the start of the gpt partition (mtd4)
dd if="$here/stock-2.1.2-gpt-primary.bin" of="$r/dev/mtd4" conv=notrunc 2>/dev/null
cat > "$r/etc/flash_erase" <<'EOF'
#!/bin/sh
# simulated mtd-utils flash_erase: -q DEV START COUNT, 4 KiB sectors -> 0xff
[ "$1" = -q ] && shift
dev=$1 start=$2 count=$3
head -c $((count * 4096)) /dev/zero | tr '\000' '\377' |
    dd of="$dev" bs=4096 seek=$((start / 4096)) conv=notrunc 2>/dev/null
EOF
chmod +x "$r/etc/flash_erase"
# No link onto the PATH: stock has none, and install.sh must not need one.

run() { chroot "$r" /bin/sh -c "cd /tmp && rm -rf fpvos-p1-aio-install && tar -xf - && sh fpvos-p1-aio-install/install.sh $1" < "${bundle:-$tar}"; }

echo "== check"; run check
echo "== select before stage 1 refuses"
if run select 2>&1 | grep -q 'does not hold this bundle'; then echo PASS; else echo FAIL; exit 1; fi
echo "== bank1"; run bank1
[ "$(dd if="$r/dev/mtd0" bs=4096 skip=$((0x1ffb000 / 4096)) count=5 2>/dev/null | tr -d '\377' | wc -c)" = 0 ] &&
    echo "PASS stage 1 leaves the backup GPT area erased" || { echo "FAIL stage 1 wrote the GPT area"; exit 1; }
echo "== select"; run select
b=$w/bundle; mkdir -p "$b"; tar -xf "$tar" -C "$b"; b=$b/fpvos-p1-aio-install
fail=0
same() { # file dev offset
    n=$(wc -c < "$1")
    if cmp -s "$1" "$(dd if="$2" bs=4096 skip=$(( $3 / 4096 )) count=$(( n / 4096 )) 2>/dev/null | cat > "$w/x"; echo "$w/x")"; then
        echo "PASS $(basename "$1") at $(basename "$2")+$3"
    else
        echo "FAIL $(basename "$1") at $(basename "$2")+$3"; fail=1
    fi
}
same "$b/kernel.img" "$r/dev/mtd13" 0
same "$b/betafpv-p1-aio.dtb" "$r/dev/mtd15" 0
same "$b/rootfs.squashfs" "$r/dev/mtd17" 0
same "$b/gpt-tail.bin" "$r/dev/mtd0" $((0x1ffb000))
cmp -s "$here/stock-2.1.2-gpt-primary.bin" "$(dd if="$r/dev/mtd4" bs=512 count=34 2>/dev/null > "$w/x"; echo "$w/x")" &&
    echo "PASS GPT record 0 untouched" || { echo "FAIL GPT record 0 changed"; fail=1; }
for n in 12 14 16; do
    [ "$(tr -d '\377' < "$r/dev/mtd$n" | wc -c)" = 0 ] && echo "PASS bank 0 mtd$n untouched" || { echo "FAIL mtd$n written"; fail=1; }
done
# The backup area after a cut erase or write of fpvOS's record (stock boots:
# no whole record). The record's own leftovers are erased by the next
# install; anything else is refused.
tailsum() { dd if="$r/dev/mtd0" bs=4096 skip=$((0x1ffb000 / 4096)) count=5 2>/dev/null | md5sum | cut -d' ' -f1; }
ff() { head -c "$1" /dev/zero | tr '\000' '\377'; }
echo "== the whole record with stock running is reported"
if run check 2>&1 | grep -q "holds fpvOS's whole boot record, yet stock is running"; then echo PASS; else echo FAIL; fail=1; fi
echo "== the record without its header (a cut erase) is known, and stage 1 erases it"
ff 4096 | dd of="$r/dev/mtd0" bs=4096 seek=$((0x1fff000 / 4096)) conv=notrunc 2>/dev/null
before=$(tailsum)
if run check 2>&1 | grep -q "holds part of fpvOS's boot record"; then echo PASS; else echo FAIL; fail=1; fi
[ "$(tailsum)" = "$before" ] && echo "PASS check wrote nothing" || { echo "FAIL check changed the backup area"; fail=1; }
run bank1 > "$w/again.log" 2>&1 || { cat "$w/again.log"; echo FAIL; fail=1; }
grep -q "erasing what is left of fpvOS's boot record" "$w/again.log" && [ "$(tailsum)" = "$(ff 20480 | md5sum | cut -d' ' -f1)" ] &&
    echo "PASS stage 1 erased it and ran" || { echo "FAIL leftovers not erased"; fail=1; }
echo "== something else in the backup area refuses"
printf 'not fpvOS' | dd of="$r/dev/mtd0" bs=1 seek=$((0x1ffd000)) conv=notrunc 2>/dev/null
before=$(tailsum)
if run bank1 2>&1 | grep -q "STOP: the backup GPT area holds something that is not fpvOS's"; then echo PASS; else echo FAIL; fail=1; fi
[ "$(tailsum)" = "$before" ] && echo "PASS nothing written" || { echo "FAIL the backup area was written"; fail=1; }
echo "== another GPT record 0 refuses, and its bytes are in the output"
printf '\125' | dd of="$r/dev/mtd4" bs=1 seek=$((512 + 56)) conv=notrunc 2>/dev/null
gpt0=$(dd if="$r/dev/mtd4" bs=512 count=34 2>/dev/null | sha256sum | cut -d' ' -f1)
before=$(tailsum)
run check > "$w/gpt0.log" 2>&1 && { echo "FAIL check passed"; fail=1; }
grep -q "STOP: GPT record 0 is not the one this bundle was made for" "$w/gpt0.log" &&
    grep -q "fpvOS: GPT record 0 SHA-256 $gpt0, this bundle's" "$w/gpt0.log" &&
    grep -q '^fpvOS: gpt0 000230 .* 55 ' "$w/gpt0.log" &&
    [ "$(grep -c '^fpvOS: gpt0 ' "$w/gpt0.log")" -lt 400 ] &&
    echo "PASS refused, with the record ($(grep -c '^fpvOS: gpt0 ' "$w/gpt0.log") lines)" || { cat "$w/gpt0.log"; echo FAIL; fail=1; }
[ "$(tailsum)" = "$before" ] && [ ! -e "$r/tmp/fpvos-gpt0.bin" ] && echo "PASS nothing written" || { echo "FAIL something was left or written"; fail=1; }
# Another unit (a second tester's record 0: its own GUIDs). The reference
# unit's bundle refuses it; the bundle made for it, as the Flasher Companion
# makes one (gpt-tail.bin from mkgptbank.py on its record, gpt0.sha256 the
# record's), installs, with that unit's backup record.
echo "== another unit: the reference bundle refuses, its own installs"
unit2=$here/tests/stock-2.1.2-gpt-primary-unit2.bin
dd if="$unit2" of="$r/dev/mtd4" conv=notrunc 2>/dev/null
ff 20480 | dd of="$r/dev/mtd0" bs=4096 seek=$((0x1ffb000 / 4096)) conv=notrunc 2>/dev/null
if run check 2>&1 | grep -q "STOP: GPT record 0 is not the one this bundle was made for"; then echo PASS; else echo FAIL; fail=1; fi
u=$w/unit2; mkdir -p "$u"; tar -xf "$tar" -C "$u"
# pack: the bundle directory $u as it is, with its sums made again -> $1
pack() {
    (cd "$u/fpvos-p1-aio-install" && sha256sum kernel.img betafpv-p1-aio.dtb rootfs.squashfs gpt-tail.bin gpt0.sha256 install.sh proc-mtd.expected > SHA256SUMS)
    tar --format=ustar --owner=0 --group=0 --numeric-owner --mtime=@0 --sort=name -C "$u" -cf "$1" fpvos-p1-aio-install
}
python3 "$here/mkgptbank.py" "$unit2" "$u/fpvos-p1-aio-install/gpt-tail.bin"
sha256sum < "$unit2" | cut -d' ' -f1 > "$u/fpvos-p1-aio-install/gpt0.sha256"
pack "$w/unit2.tar"
# What only the unit can catch: a bundle whose sums and record-0 SHA-256 are
# right, with a boot record that is not that record 0 with bank 1 selected.
# crcs: a tail's (or with "0", a record 0's) two CRCs made to hold again.
crcs() { python3 - "$@" <<'PY'
import struct, sys, zlib
f, rec0 = sys.argv[1], len(sys.argv) > 2
d = bytearray(open(f, 'rb').read()); h, e = (512, 1024) if rec0 else (0x4e00, 0xe00)
struct.pack_into('<I', d, h + 88, zlib.crc32(bytes(d[e:e + 16384])))
d[h + 16:h + 20] = bytes(4); struct.pack_into('<I', d, h + 16, zlib.crc32(bytes(d[h:h + 92])))
open(f, 'wb').write(d)
PY
}
poke() { printf "$3" | dd of="$1" bs=1 seek=$(($2)) conv=notrunc 2>/dev/null; }
good=$w/tail2.good; cp "$u/fpvos-p1-aio-install/gpt-tail.bin" "$good"
before=$(tailsum)
refuses() { # what: the bundle in $u, packed, stops at the boot record check with nothing written
    pack "$w/bad.tar"
    if bundle=$w/bad.tar run select 2>&1 | grep -q "STOP: the bundle's boot record (gpt-tail.bin) is not this unit's"; then
        [ "$(tailsum)" = "$before" ] && echo "PASS refused: $1" || { echo "FAIL written: $1"; fail=1; }
    else echo "FAIL not refused: $1"; fail=1; fi
    cp "$good" "$u/fpvos-p1-aio-install/gpt-tail.bin"
}
t=$u/fpvos-p1-aio-install/gpt-tail.bin
python3 "$here/mkgptbank.py" "$here/stock-2.1.2-gpt-primary.bin" "$t"; refuses "another unit's boot record"
poke "$t" "0xe00 + 5 * 128 + 53" '\000'; poke "$t" "0xe00 + 6 * 128 + 53" '\200'; crcs "$t"; refuses "uboot1 made active too"
poke "$t" "0xe00 + 12 * 128 + 53" '\000'; crcs "$t"; refuses "userapp1 not active"
poke "$t" "0xe00 + 8 * 128 + 32" '\201'; crcs "$t"; refuses "kernel1 moved"
poke "$t" "0x4e00 + 20" '\003'; crcs "$t"; refuses "generation 3"
poke "$t" "0x4e00 + 72" '\140'; crcs "$t"; refuses "the entries placed elsewhere"
poke "$t" "0x4e00 + 56" '\125'; crcs "$t"; refuses "another disk GUID"
poke "$t" "0xe00 + 16" '\125'; crcs "$t"; refuses "another partition GUID"
poke "$t" "0xe00 + 100 * 128 + 16" '\125'; crcs "$t"; refuses "a GUID in an unused entry"
poke "$t" "0xe00 + 300" '\125'; refuses "entries their CRC does not cover"
poke "$t" "0x4e00 + 40" '\201'; refuses "a header its CRC does not cover"
poke "$t" 100 '\000'; refuses "something before the record"
echo "== a record 0 that is not stock's layout refuses, whatever the bundle says"
odd=$w/odd.bin; cp "$unit2" "$odd"; poke "$odd" "1024 + 8 * 128 + 40" '\200'; crcs "$odd" 0
dd if="$odd" of="$r/dev/mtd4" conv=notrunc 2>/dev/null
sha256sum < "$odd" | cut -d' ' -f1 > "$u/fpvos-p1-aio-install/gpt0.sha256"; pack "$w/odd.tar"
if bundle=$w/odd.tar run select 2>&1 | grep -q "STOP: GPT record 0 is not stock 2.1.2's (its layout, or a CRC of it)"; then
    [ "$(tailsum)" = "$before" ] && echo PASS || { echo "FAIL written"; fail=1; }
else echo FAIL; fail=1; fi
dd if="$unit2" of="$r/dev/mtd4" conv=notrunc 2>/dev/null
sha256sum < "$unit2" | cut -d' ' -f1 > "$u/fpvos-p1-aio-install/gpt0.sha256"
bundle=$w/unit2.tar
for m in check bank1 select; do run $m > "$w/unit2-$m.log" 2>&1 || { cat "$w/unit2-$m.log"; echo "FAIL $m"; fail=1; }; done
cmp -s "$here/tests/gpt-tail-unit2.bin" "$(dd if="$r/dev/mtd0" bs=4096 skip=$((0x1ffb000 / 4096)) count=5 2>/dev/null > "$w/x"; echo "$w/x")" &&
    echo "PASS the unit's own backup record" || { echo "FAIL backup record"; fail=1; }
cmp -s "$unit2" "$(dd if="$r/dev/mtd4" bs=512 count=34 2>/dev/null > "$w/x"; echo "$w/x")" &&
    echo "PASS its record 0 untouched" || { echo "FAIL its record 0 changed"; fail=1; }
# A unit stock's own updater moved back to bank 0 (a tester's, 2026-12-05):
# its record 0 in the updater's form. The bundle made for it installs, with
# its backup record in that form too; one not in that form refuses.
echo "== a record 0 stock's updater wrote: its own bundle installs"
upd=$here/stock-2.1.2-gpt-primary-updater.bin
dd if="$upd" of="$r/dev/mtd4" conv=notrunc 2>/dev/null
ff 20480 | dd of="$r/dev/mtd0" bs=4096 seek=$((0x1ffb000 / 4096)) conv=notrunc 2>/dev/null
python3 "$here/mkgptbank.py" "$upd" "$t"
sha256sum < "$upd" | cut -d' ' -f1 > "$u/fpvos-p1-aio-install/gpt0.sha256"
pack "$w/upd.tar"
good=$w/tailu.good; cp "$t" "$good"
before=$(tailsum)
poke "$t" "0x4e00 + 24" '\177\373'; crcs "$t"; refuses "its own LBA where the factory's record puts it"
poke "$t" "0x4e00 + 200" '\000'; refuses "zeros after the header (the factory's form)"
poke "$t" "0xe00 + 3 * 128 + 124" '\125'; crcs "$t"; refuses "an entry's leftover bytes not the record 0's"
poke "$t" "0xe00 + 7 * 128 + 120" '\000'; crcs "$t"; refuses "an entry's flag changed"
bundle=$w/upd.tar
for m in check bank1 select; do run $m > "$w/upd-$m.log" 2>&1 || { cat "$w/upd-$m.log"; echo "FAIL $m"; fail=1; }; done
cmp -s "$here/tests/gpt-tail-updater.bin" "$(dd if="$r/dev/mtd0" bs=4096 skip=$((0x1ffb000 / 4096)) count=5 2>/dev/null > "$w/x"; echo "$w/x")" &&
    echo "PASS the unit's own backup record, in the updater's form" || { echo "FAIL backup record"; fail=1; }
cmp -s "$upd" "$(dd if="$r/dev/mtd4" bs=512 count=34 2>/dev/null > "$w/x"; echo "$w/x")" &&
    echo "PASS its record 0 untouched" || { echo "FAIL its record 0 changed"; fail=1; }
bundle=
exit $fail
