#!/usr/bin/env python3
"""
The bank 1 images of the Ascent GT Pro. Bank 0 always keeps stock.

    mkbank1.py --rootfs-tar rootfs.tar --lite H_Sky_18_21_10.img --gt G_Sky_17_5_15.img
               [--unit DIR] -o IMAGES

  kernel1   the 18.21.10 kernel section, byte for byte (Linux 5.10.221)
  rootfs1   Buildroot's root filesystem, without /usrdata, plus stock's ar_bsel
  usrdata1  Buildroot's /usrdata, plus from 18.21.10 the MPP modules (without
            ot_pm: see without_pm), the tuning
            and the stock app (kestrel-air reads tables out of it; it is never
            run), and from the GT's 17.5.15 the radio firmware and configs
  --unit    the unit's own files for /factory (fpv_config.json, user_cfg.json,
            mp_cfg.json), copied into usrdata1. Personal: such an image is for
            that unit only.

raw/ has each as a partition's content, from its first byte. For the Caddx PC tool
the same parts are packed as stock's update image, twice:

  1-keep-kernel/Ascent_G_Sky_17_5_16.img   rootfs1 and usrdata1; the kernel in
                                           bank 1 stays
  2-with-kernel/Ascent_G_Sky_17_5_16.img   kernel1 as well

Stock's updater (ar_fpvhs_upgrade, read in the unit's 17.5.16) writes the bank it
was NOT started from, then selects it: start it from stock on bank 0, always. It
skips a section whose upgrade byte is 0, which boot and env have here; they hold
stock 17.5.15's own bytes all the same. Each UBI image is read back and compared with
the tree it was made from. Not under fakeroot: reading stock's images starts one.
"""

import argparse
import hashlib
import json
import os
import shutil
import sys
import tarfile
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "boot"))
import mkascentimg as asw  # noqa: E402

# stock's mtdparts (the env both banks share): name, offset, size
PARTS = [("boot", 0x80000), ("env", 0x80000), ("sel", 0x100000), ("kernel0", 0x400000),
         ("kernel1", 0x400000), ("factory", 0x600000), ("rootfs0", 0x1000000),
         ("rootfs1", 0x1000000), ("usrdata0", 0x2000000), ("usrdata1", 0x2000000)]
SIZE = dict(PARTS)
OFFSET = {n: sum(s for _, s in PARTS[:i]) for i, (n, _) in enumerate(PARTS)}
PEB = 0x20000
# UBI's own blocks: 2 for the volume table, 1 for wear levelling, 1 for atomic
# LEB changes, and its default reserve for blocks that go bad (20 per 1024)
UBI_SPARE = 4 + 20

LITE_SHA256 = "78d9e73ce8ffe3b42991b12cdecca0b7b1140c3f8cbbba484deeedae51301907"
GT_SHA256 = "9194b2766e739cb0aa79069d93dafbcf24a10985b4feec2d5dc6c901d7831c3b"
UNIT_FILES = {"fpv_config.json", "user_cfg.json", "mp_cfg.json"}


def die(msg):
    sys.exit(f"mkbank1: {msg}")


def stock(path, sha256):
    got = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    if got != sha256:
        die(f"{path} has SHA-256 {got}, not {sha256}")
    return asw.read_asw(path)


def pc_image(path, gt, header, parts, with_kernel):
    """Stock's update image with our three sections, boot and env switched off."""
    header, secs = bytearray(header), [dict(s) for s in gt]
    for i, s in enumerate(secs):
        s["data"] = {2: parts["kernel1"], 4: parts["rootfs1"], 5: parts["usrdata1"]}.get(s["id"], s["data"])
        header[0x14 + 12 * i + 1] = s["id"] in (4, 5) or (s["id"] == 2 and with_kernel)
    path.parent.mkdir()
    # Not older than the unit's version, or the updater refuses it
    asw.write_asw(path, bytes(header), secs, (17, 5, 16))


# ot_base.ko as patched below
OT_BASE = ("eb3a332372815a0d8eaa858b8f13b8b2", 2790, "bb692312503e87e20806efe928f7a76e")


def without_pm(ko):
    """Take ot_pm (core voltage scaling) out of the 18.21.10 modules.

    It looks up the boot loader's voltage table version and switches the PLL off on
    one it does not know. The GT Pro's older loader is such a one: loading ot_pm froze
    the unit (2026-12-23), and the GT's own stock never loads it. But 18.21.10's
    ot_base will not start the MPP without it ("please load ot_pm.ko!"):
    cmpi_init_modules starts with r5 = 0 and sets it on meeting module 0x3a. It now
    starts with r5 = 1 (movs r5, #0 -> #1). The voltage stays as the loader set it.
    """
    before, at, after = OT_BASE
    f = ko / "ot_base.ko"
    b = bytearray(f.read_bytes())
    if hashlib.md5(b).hexdigest() != before or b[at:at + 2] != b"\x00\x25":
        die("ot_base.ko is not the one the patch was made for")
    b[at] = 1
    if hashlib.md5(b).hexdigest() != after:
        die("ot_base.ko patched wrong")
    f.write_bytes(b)
    (ko / "ot_pm.ko").unlink()
    n = 0
    for f in (ko / "load3516cv610").iterdir():
        lines = f.read_text().splitlines(keepends=True)
        kept = [x for x in lines if x.split()[:2] not in (["insmod", "ot_pm.ko"], ["rmmod", "ot_pm"])]
        if kept != lines:
            f.write_text("".join(kept))
            n += 1
    if not n:
        die("no loader script loads ot_pm")


def copy(src, dst, mode=None):
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    dst.chmod(mode if mode is not None else src.stat().st_mode & 0o777)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rootfs-tar", required=True)
    ap.add_argument("--lite", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--unit")
    ap.add_argument("-o", "--out", required=True)
    a = ap.parse_args()
    lite = stock(a.lite, LITE_SHA256)[1]
    gt_header, gt = stock(a.gt, GT_SHA256)
    out = Path(a.out)
    raw = out / "raw"
    raw.mkdir(parents=True)

    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        root = t / "root"
        root.mkdir()
        with tarfile.open(a.rootfs_tar) as tar:
            # /dev is devtmpfs, mounted first thing in rcS (stock's is empty too)
            tar.extractall(root, [m for m in tar if not m.name.startswith("./dev/")], filter="tar")
        lite_fpv, gt_fpv, gt_root = t / "lite_fpv", t / "gt_fpv", t / "gt_root"
        asw.extract_ubi(asw.sec_by_id(lite, 5)["data"], lite_fpv)
        asw.extract_ubi(asw.sec_by_id(gt, 5)["data"], gt_fpv)
        asw.extract_ubi(asw.sec_by_id(gt, 4)["data"], gt_root)

        # rootfs1
        copy(gt_root / "bin/ar_bsel", root / "usr/sbin/ar_bsel", 0o755)
        data = t / "data"
        shutil.move(str(root / "usrdata"), str(data))
        for d in ("usrdata", "factory"):
            (root / d).mkdir(exist_ok=True)

        # usrdata1
        fpv = data / "fpv"
        shutil.copytree(lite_fpv / "fpv/ko_cv610_20s", fpv / "ko_cv610_20s", symlinks=True)
        without_pm(fpv / "ko_cv610_20s")
        shutil.copytree(lite_fpv / "fpv/tunning", fpv / "tunning")
        copy(lite_fpv / "fpv/ar_ldyhs_sky", fpv / "ar_ldyhs_sky", 0o644)
        for f in sorted((gt_fpv / "fpv/boot_ar8030").iterdir()):
            if f.name.startswith("bb_"):
                copy(f, fpv / "boot_ar8030" / f.name, 0o644)
        (fpv / "fpv_board_type").write_text("4861\n")
        factory = data / "factory"
        factory.mkdir()
        if a.unit:
            for f in sorted(Path(a.unit).iterdir()):
                if f.name in UNIT_FILES:
                    json.loads(f.read_text())
                    copy(f, factory / f.name, 0o644)
                    if f.name == "mp_cfg.json":
                        copy(f, data / f.name, 0o644)
            if not any(factory.iterdir()):
                die(f"--unit {a.unit}: none of {sorted(UNIT_FILES)}")

        images = {"kernel1": asw.sec_by_id(lite, 2)["data"]}
        for name, sid, tree in (("rootfs1", 4, root), ("usrdata1", 5, data)):
            params = asw.ubi_params(asw.sec_by_id(gt, sid)["data"])
            work = t / ("img-" + name)  # mkfs.ubifs refuses an output path that starts like the tree's
            work.mkdir()
            images[name] = asw.build_ubi(tree, params, work)
            back = t / ("back-" + name)
            asw.extract_ubi(images[name], back)
            if asw.tree_manifest(back) != asw.tree_manifest(tree):
                die(f"{name} did not read back as the tree it was made from")
            with open(raw / f"{name}.files.txt", "w") as f:
                for path, e in asw.tree_manifest(tree).items():
                    print(path, *e, file=f)

    for name, img in images.items():
        spare = 0 if name == "kernel1" else UBI_SPARE * PEB
        if len(img) + spare > SIZE[name]:
            die(f"{name} is {len(img):#x} bytes (+{spare:#x} for UBI), over {SIZE[name]:#x}")
        f = f"{name}.{'bin' if name == 'kernel1' else 'ubi'}"
        (raw / f).write_bytes(img)
        print(f"raw/{f}: {len(img)} bytes of {SIZE[name]}, for flash offset {OFFSET[name]:#x}")
    for d, with_kernel in (("1-keep-kernel", False), ("2-with-kernel", True)):
        pc_image(out / d / "Ascent_G_Sky_17_5_16.img", gt, gt_header, images, with_kernel)
    files = sorted(p for p in out.rglob("*") if p.suffix in (".bin", ".ubi", ".img"))
    (out / "SHA256SUMS").write_text("".join(
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(out)}\n" for p in files))


if __name__ == "__main__":
    os.umask(0o022)
    main()
