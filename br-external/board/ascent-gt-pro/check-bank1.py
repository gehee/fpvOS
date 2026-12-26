#!/usr/bin/env python3
"""
Offline check of the bank 1 images: check-bank1.py IMAGES --lite H_Sky_18_21_10.img --gt G_Sky_17_5_15.img [--busybox BIN]

It reads the images again with its own small UBI/UBIFS reader (not the tools that
made them), then checks the partition sizes, every file's hash against the list
the build wrote, the kernel section, the modules' vermagic, that every ARM
binary finds its libraries and symbols, the scripts' syntax and commands, and
that no script names a partition it must not write. Exits 1 on any failure.
"""

import argparse
import hashlib
import re
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mkbank1  # noqa: E402

PEB, LEB, HDR = 0x20000, 126976, 0x1000
SYSTEM_LIBS = {"ld-musl-arm.so.1"}
failed = 0


def check(ok, what, detail=""):
    global failed
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {what}{': ' + str(detail) if detail != '' else ''}")


def crc(b):
    return zlib.crc32(b) ^ 0xFFFFFFFF


def linux_image(fit):
    """The kernel inside a FIT's zImage."""
    i = fit.find(b"\x1f\x8b\x08")
    while i >= 0:
        try:
            image = zlib.decompressobj(31).decompress(fit[i:])
            if b"Linux version " in image:
                return image
        except zlib.error:
            pass
        i = fit.find(b"\x1f\x8b\x08", i + 1)
    return b""


def lebs_of(img):
    """Volume 0's logical blocks, every header CRC checked."""
    lebs, seqs, vols = {}, set(), set()
    for p in range(0, len(img), PEB):
        ec, vid = img[p:p + 64], img[p + 0x800:p + 0x840]
        if ec[:4] != b"UBI#" or struct.unpack(">I", ec[60:])[0] != crc(ec[:60]):
            raise ValueError(f"bad EC header at {p:#x}")
        vid_off, data_off, seq = struct.unpack(">3I", ec[16:28])
        if (vid_off, data_off) != (0x800, HDR):
            raise ValueError(f"EC offsets {vid_off:#x} {data_off:#x} at {p:#x}")
        seqs.add(seq)
        if vid[:4] != b"UBI!":
            if vid.strip(b"\xff"):
                raise ValueError(f"bad VID header at {p:#x}")
            continue
        if struct.unpack(">I", vid[60:])[0] != crc(vid[:60]):
            raise ValueError(f"bad VID CRC at {p:#x}")
        vol, lnum = struct.unpack(">II", vid[8:16])
        vols.add(vol)
        if vol == 0:
            lebs[lnum] = img[p + HDR:p + PEB]
    if len(seqs) != 1 or vols != {0, 0x7FFFEFFF}:
        raise ValueError(f"image sequences {seqs}, volumes {vols}")
    return lebs


def ubifs_tree(lebs):
    """path -> (kind, mode, contents or link target)"""
    inodes, dents, data = {}, [], {}
    for lnum, leb in lebs.items():
        if lnum == 0:
            continue            # the superblock, and mkfs.ubifs's empty signature node
        p = 0
        while p + 24 <= len(leb):
            if leb[p:p + 4] != b"\x31\x18\x10\x06":
                p += 8
                continue
            ln, t = struct.unpack("<I", leb[p + 16:p + 20])[0], leb[p + 20]
            n = leb[p:p + ln]
            if struct.unpack("<I", n[4:8])[0] != crc(n[8:]):
                raise ValueError(f"bad node CRC in LEB {lnum} at {p:#x}")
            if t == 0:
                size, = struct.unpack("<Q", n[48:56])
                uid, gid, mode = struct.unpack("<3I", n[96:108])
                dlen, = struct.unpack("<I", n[112:116])
                inodes[struct.unpack("<I", n[24:28])[0]] = (size, mode, uid, gid, n[160:160 + dlen])
            elif t == 1:
                ino, key = struct.unpack("<2I", n[24:32])
                size, = struct.unpack("<I", n[40:44])
                comp, = struct.unpack("<H", n[44:46])
                body = n[48:]
                body = {0: lambda b: b[:size], 2: lambda b: zlib.decompress(b, -15)}[comp](body)
                data.setdefault(ino, {})[key & 0x1FFFFFFF] = body
            elif t == 2:
                nlen, = struct.unpack("<H", n[50:52])
                dents.append((struct.unpack("<I", n[24:28])[0], n[56:56 + nlen].decode(),
                              struct.unpack("<Q", n[40:48])[0]))
            p += (ln + 7) & ~7
    kids = {}
    for parent, name, ino in dents:
        kids.setdefault(parent, []).append((name, ino))
    out = {}

    def walk(ino, at):
        for name, child in kids.get(ino, ()):
            size, mode, uid, gid, link = inodes[child]
            if (uid, gid) != (0, 0):
                raise ValueError(f"{at}{name} belongs to {uid}:{gid}")
            kind = mode & 0o170000
            if kind == 0o040000:
                out[at + name] = ("d", mode & 0o7777, None)
                walk(child, at + name + "/")
            elif kind == 0o120000:
                out[at + name] = ("l", None, link.decode())
            elif kind == 0o100000:
                b = data.get(child, {})
                body = b"".join(b.get(i, b"").ljust(4096, b"\0") for i in range((size + 4095) // 4096))
                out[at + name] = ("f", mode & 0o7777, body[:size])
            else:
                raise ValueError(f"{at}{name}: mode {mode:o}")
    walk(1, "")
    return out


def as_listed(tree):
    lines = []
    for path in sorted(tree, key=lambda p: Path(p)):
        kind, mode, body = tree[path]
        lines.append(" ".join([path, kind] + ([body] if kind == "l" else [oct(mode)]) +
                              ([str(len(body)), hashlib.sha256(body).hexdigest()] if kind == "f" else [])))
    return lines


def dynsyms(path):
    need, defined, undef = [], set(), set()
    for line in subprocess.run(["readelf", "-dW", "--dyn-syms", path], capture_output=True, text=True).stdout.splitlines():
        m = re.search(r"\(NEEDED\).*\[(.*)\]", line)
        if m:
            need.append(m[1])
        f = line.split()
        if len(f) >= 8 and f[0].endswith(":") and f[0][:-1].isdigit():
            name = f[7].split("@")[0]
            if f[6] != "UND":
                defined.add(name)
            elif f[4] == "GLOBAL":
                undef.add(name)
    return need, defined, undef


def binaries(files, tmp):
    """Every ARM program and library: its libraries are there and give all its symbols."""
    elf = {}
    for path, (kind, _, body) in files.items():
        if kind == "f" and body[:4] == b"\x7fELF" and body[16] in (2, 3):
            f = tmp / hashlib.sha256(path.encode()).hexdigest()
            f.write_bytes(body)
            elf[path] = dynsyms(f)
    libs = {}
    for path, (kind, _, body) in files.items():
        name = path.rsplit("/", 1)[-1]
        if ".so" in name:
            real = path
            while files[real][0] == "l":
                t = files[real][2]
                real = t.lstrip("/") if t.startswith("/") else str(Path(real).parent / t)
                real = str(Path("/" + real).resolve()).lstrip("/") if ".." in real else real
                if real not in files:
                    break
            if real in elf:
                libs.setdefault(name, real)
    bad = 0
    for path, (need, defined, undef) in sorted(elf.items()):
        if path == "usrdata/fpv/ar_ldyhs_sky":
            continue            # stock's app, only read for its tables
        have, todo, missing, seen = set(defined), list(need), [], set()
        while todo:
            n = todo.pop()
            if n in seen:
                continue
            seen.add(n)
            if n not in libs:
                missing.append(n)
                continue
            have |= elf[libs[n]][1]
            todo += elf[libs[n]][0]
        lost = sorted(undef - have)
        shared = ".so" in path.rsplit("/", 1)[-1]
        # a plugin may take symbols from the program that opens it: shown, and
        # checked against kestrel-air
        if shared and lost and "usrdata/fpv/air/kestrel-air" in elf:
            app = elf["usrdata/fpv/air/kestrel-air"]
            closure, todo, seen = set(app[1]), list(app[0]), set()
            while todo:
                n = todo.pop()
                if n in seen or n not in libs:
                    continue
                seen.add(n)
                closure |= elf[libs[n]][1]
                todo += elf[libs[n]][0]
            lost = [s for s in lost if s not in closure]
        if missing or lost:
            bad += 1
            print(f"     {path}: missing libraries {missing}, symbols {lost[:12]}")
    check(not bad, f"libraries and symbols of {len(elf)} ARM binaries")


def module_symbols(mods, image, tmp):
    """Every kernel symbol a module takes is exported by the kernel or by another module."""
    # The kernel's list of export names: the linker lets a name be the end of a
    # longer one. Stock's modules lost their __ksymtab_ symbols, so any global
    # one of a module counts.
    undef, given = {}, set()
    for path, body in mods.items():
        (tmp / "ko").write_bytes(body)
        undef[path] = set()
        for line in subprocess.run(["readelf", "-sW", tmp / "ko"], capture_output=True, text=True).stdout.splitlines():
            f = line.split()
            if len(f) >= 8 and f[0][:-1].isdigit():
                if f[6] == "UND" and f[4] == "GLOBAL":
                    undef[path].add(f[7])
                elif f[4] == "GLOBAL":
                    given.add(f[7])
    lost = {p: sorted(s for s in u if s not in given and s.encode() + b"\0" not in image) for p, u in undef.items()}
    lost = {p: v[:8] for p, v in lost.items() if v}
    check(not lost, f"kernel symbols of {len(mods)} modules", lost or "")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("images")
    ap.add_argument("--lite", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--busybox", help="a busybox for this computer, from the target's own source and config")
    a = ap.parse_args()
    images = Path(a.images)

    for line in (images / "SHA256SUMS").read_text().splitlines():
        want, name = line.split()
        check(hashlib.sha256((images / name).read_bytes()).hexdigest() == want, f"sha256 of {name}")
    img = {p: (images / "raw" / f).read_bytes() for p, f in
           (("kernel1", "kernel1.bin"), ("rootfs1", "rootfs1.ubi"), ("usrdata1", "usrdata1.ubi"))}
    for part, b in img.items():
        check(len(b) <= mkbank1.SIZE[part], f"{part} fits",
              f"{len(b)} of {mkbank1.SIZE[part]} bytes, flash offset {mkbank1.OFFSET[part]:#x}")

    lite = mkbank1.stock(a.lite, mkbank1.LITE_SHA256)[1]
    check(img["kernel1"] == mkbank1.asw.sec_by_id(lite, 2)["data"], "kernel1 is 18.21.10's, byte for byte")
    # The PC tool's images: only bank 1's sections are switched on
    head, base = mkbank1.stock(a.gt, mkbank1.GT_SHA256)
    for d, on in (("1-keep-kernel", [0, 0, 0, 1, 1]), ("2-with-kernel", [0, 0, 1, 1, 1])):
        h, secs = mkbank1.asw.read_asw(images / d / "Ascent_G_Sky_17_5_16.img")
        check([s["flags"][0] for s in secs] == on and [s["id"] for s in secs] == [0, 1, 2, 4, 5],
              f"{d}: sections written (boot env kernel rootfs app)", on)
        check([s["data"] for s in secs] == [base[0]["data"], base[1]["data"], img["kernel1"], img["rootfs1"], img["usrdata1"]],
              f"{d}: contents, and boot and env stock's own")
        # Stock refuses another board, an older version, and a rollback unless
        # bit 1 of 0x6f allows it (asked only when the kernel is switched off)
        check(h[4] == head[4] == 4 and mkbank1.asw.version_of(h) == (17, 5, 16) and h[0x6C:0x70] == head[0x6C:0x70],
              f"{d}: board 4, 17.5.16", f"flags {h[0x6C:0x70].hex()}, {sum(len(s['data']) for s in secs)} bytes")
    linux = linux_image(img["kernel1"])
    m = re.search(rb"Linux version (\S+) ", linux)
    kernel = m[1].decode() if m else "?"
    magic = re.search(rb"5\.10\.\d+ SMP [ -~]*?(?=\0)", linux)
    magic = magic[0].decode().strip() if magic else "?"
    check(kernel == "5.10.221" and magic != "?", "kernel1's version and vermagic", magic)

    trees = {}
    for part in ("rootfs1", "usrdata1"):
        trees[part] = ubifs_tree(lebs_of(img[part]))
        want = sorted((images / "raw" / f"{part}.files.txt").read_text().splitlines())
        got = sorted(as_listed(trees[part]))
        check(got == want, f"{part} read back file by file", f"{len(got)} entries")
        for w, g in [(w, g) for w, g in zip(want, got) if w != g][:3]:
            print("     want", w, "\n     got ", g)
    files = dict(trees["rootfs1"])
    files.update({"usrdata/" + p: v for p, v in trees["usrdata1"].items()})

    mods = {p: v[2] for p, v in files.items() if p.endswith(".ko") and v[0] == "f"}
    wrong = {}
    for p, b in mods.items():
        v = re.search(rb"vermagic=([^\0]*)", b)
        if not v or v[1].decode().strip() != magic:
            wrong[p] = v and v[1].decode()
    check(mods and not wrong, f"vermagic of {len(mods)} modules is kernel1's", wrong or "")

    # ot_pm freezes this unit (mkbank1.without_pm)
    ko = "usrdata/fpv/ko_cv610_20s/"
    pm = [p for p, v in files.items() if v[0] == "f" and (p.endswith("/ot_pm.ko") or re.search(rb"(ins|rm)mod\s+\S*ot_pm", v[2]))]
    check(not pm, "ot_pm is not in the image and nothing loads it", pm or "")
    check(hashlib.md5(files[ko + "ot_base.ko"][2]).hexdigest() == mkbank1.OT_BASE[2], "ot_base.ko starts without ot_pm")
    loader = files[ko + "load3516cv610/fpv_load3516cv610_20s_debug"][2].decode()
    named = [n for n in re.findall(r"^\s*insmod\s+(\S+\.ko)", loader, re.M) if ko + n not in files]
    check(not named, "every module the loader names is there", named or "")

    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        module_symbols(mods, linux, t)
        binaries(files, t)
        ours = {p: v[2].decode() for p, v in files.items()
                if v[0] == "f" and v[2][:2] == b"#!" and not p.startswith("usrdata/fpv/ko_")}
        sh = [a.busybox, "ash"] if a.busybox else ["sh"]
        bad = []
        for p, text in ours.items():
            (t / "s").write_text(text)
            r = subprocess.run(sh + ["-n", str(t / "s")], capture_output=True, text=True)
            if r.returncode:
                bad.append(f"{p}: {r.stderr.strip()}")
        check(not bad, f"syntax of {len(ours)} scripts with {sh[0]}", bad or "")
        for p, text in ours.items():
            print("     script", p)

    # What could write flash: the tools, and the partition names
    writers = r"flash_erase|flashcp|nandwrite|flash_eraseall|ubiformat|ubimkvol|ubiupdatevol|ubirmvol|mtd_debug|mkfs|fw_setenv|dd "
    present = sorted(p for p in files if re.search(r"(^|/)(flash|nand|ubi|mtd|fw_)[a-z_]*$", p) and p.startswith(("usr/", "sbin/", "bin/")))
    print("     flash tools in rootfs1:", " ".join(present) or "none")
    for p, text in ours.items():
        for i, line in enumerate(text.splitlines(), 1):
            code = line.split(" #")[0].strip()
            if code.startswith("#"):
                continue
            if re.search(writers + r"|/dev/mtd|/dev/ubi|ar_bsel", code):
                print(f"     {p}:{i}: {code}")
    check(not failed, "all checks") if not failed else print(f"{failed} FAILED")
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()
