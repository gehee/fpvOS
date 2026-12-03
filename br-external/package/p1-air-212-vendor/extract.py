#!/usr/bin/env python3
"""Extract the verified P1 Air 2.1.2 stock root filesystem without executing it."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile

IMAGE_SHA256 = "739124ded12826c6ff5e0d70ed0266810975e0071d46980a37c4383f35778669"
SOURCE = Path(__file__).resolve().parents[1] / "ar9311-firmware/extract-ascent-vrx-firmware.py"
spec = importlib.util.spec_from_file_location("otra", SOURCE)
otra = importlib.util.module_from_spec(spec)
spec.loader.exec_module(otra)


def extract(image, output, library, unsquashfs):
    data = image.read_bytes()
    if hashlib.sha256(data).hexdigest() != IMAGE_SHA256:
        raise ValueError("P1 Air stock image SHA-256 mismatch; expected release 2.1.2")
    # As in 1.0.44: the root is UBI volume 0 on userapp0 (128 KiB blocks).
    root = otra.volume(otra.partition(data, "userapp0", otra.lzo_decoder(library)),
                       131072, 0)
    if root[:4] != b"hsqs":
        raise ValueError("P1 Air 2.1.2 root volume is not a squashfs")
    output.mkdir(parents=True, exist_ok=True)
    # Verify the product before publishing any output. Do not unpack device
    # nodes or follow links from the vendor filesystem on the build host.
    with tempfile.TemporaryDirectory(dir=output) as directory:
        staged = Path(directory) / "root.squashfs"
        staged.write_bytes(root)
        info = json.loads(subprocess.check_output([
            str(unsquashfs), "-cat", str(staged), "usr/usrdata/sdk_version.json"]))
        if (info.get("product_version"), info.get("software_version"),
                info.get("hardware_version")) != ("P1_SKY", "2.1.2.rel", "V1.0"):
            raise ValueError("unexpected P1 Air product/version")
        manifest = {"product": "P1_SKY", "version": "2.1.2.rel", "hardware": "V1.0",
                    "image_sha256": IMAGE_SHA256,
                    "rootfs_sha256": hashlib.sha256(root).hexdigest(),
                    "partition": "userapp0", "peb_size": 131072, "volume_id": 0}
        staged.replace(output / "root.squashfs")
        (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--liblzo", type=Path, required=True)
    parser.add_argument("--unsquashfs", type=Path, required=True)
    args = parser.parse_args()
    extract(args.image, args.output, args.liblzo, args.unsquashfs)


if __name__ == "__main__":
    main()
