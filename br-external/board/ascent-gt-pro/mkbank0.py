#!/usr/bin/env python3
"""
The three bank 0 images of the Ascent GT Pro: kernel0, rootfs0 and usrdata0.

    mkbank0.py --rootfs-tar rootfs.tar --lite H_Sky_18_21_10.img --gt G_Sky_17_5_15.img
               [--unit DIR] -o IMAGES

  kernel0   the 18.21.10 kernel section, byte for byte (Linux 5.10.221)
  rootfs0   Buildroot's root filesystem, without /usrdata, plus stock's ar_bsel
  usrdata0  Buildroot's /usrdata, plus from 18.21.10 the MPP modules, the tuning
            and the stock app (kestrel-air reads tables out of it; it is never
            run), and from the GT's 17.5.15 the radio firmware and configs
  --unit    the unit's own files for /factory (fpv_config.json, user_cfg.json,
            mp_cfg.json), copied into usrdata0. Personal: such an image is for
            that unit only.

Every image is a partition's content from its first byte; nothing is made for
boot, env, sel, factory or bank 1. Each UBI image is read back and compared with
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
    sys.exit(f"mkbank0: {msg}")


def stock(path, sha256):
    got = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    if got != sha256:
        die(f"{path} has SHA-256 {got}, not {sha256}")
    return asw.read_asw(path)[1]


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
    lite, gt = stock(a.lite, LITE_SHA256), stock(a.gt, GT_SHA256)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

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

        # rootfs0
        copy(gt_root / "bin/ar_bsel", root / "usr/sbin/ar_bsel", 0o755)
        data = t / "data"
        shutil.move(str(root / "usrdata"), str(data))
        for d in ("usrdata", "factory"):
            (root / d).mkdir(exist_ok=True)

        # usrdata0
        fpv = data / "fpv"
        shutil.copytree(lite_fpv / "fpv/ko_cv610_20s", fpv / "ko_cv610_20s", symlinks=True)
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

        images = {"kernel0": asw.sec_by_id(lite, 2)["data"]}
        for name, sid, tree in (("rootfs0", 4, root), ("usrdata0", 5, data)):
            params = asw.ubi_params(asw.sec_by_id(gt, sid)["data"])
            work = t / ("img-" + name)  # mkfs.ubifs refuses an output path that starts like the tree's
            work.mkdir()
            images[name] = asw.build_ubi(tree, params, work)
            back = t / ("back-" + name)
            asw.extract_ubi(images[name], back)
            if asw.tree_manifest(back) != asw.tree_manifest(tree):
                die(f"{name} did not read back as the tree it was made from")
            with open(out / f"{name}.files.txt", "w") as f:
                for path, e in asw.tree_manifest(tree).items():
                    print(path, *e, file=f)

    sums = []
    for name, img in images.items():
        spare = 0 if name == "kernel0" else UBI_SPARE * PEB
        if len(img) + spare > SIZE[name]:
            die(f"{name} is {len(img):#x} bytes (+{spare:#x} for UBI), over {SIZE[name]:#x}")
        f = f"{name}.{'bin' if name == 'kernel0' else 'ubi'}"
        (out / f).write_bytes(img)
        sums.append(f"{hashlib.sha256(img).hexdigest()}  {f}")
        print(f"{f}: {len(img)} bytes of {SIZE[name]}, for flash offset {OFFSET[name]:#x}")
    (out / "SHA256SUMS").write_text("\n".join(sums) + "\n")


if __name__ == "__main__":
    os.umask(0o022)
    main()
