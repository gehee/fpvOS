#!/usr/bin/env python3
"""Extract the verified P1 AIO stock root filesystem without executing it."""

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile

IMAGE_SHA256 = "fd0f265d80482c97c7dd414ce4c9887640a4ae4466b1e4b298960f96a088e056"
SOURCE = Path(__file__).resolve().parents[1] / "ar9311-firmware/extract-ascent-vrx-firmware.py"
spec = importlib.util.spec_from_file_location("otra", SOURCE)
otra = importlib.util.module_from_spec(spec)
spec.loader.exec_module(otra)


def extract(image, output, library, unsquashfs):
    data = image.read_bytes()
    if hashlib.sha256(data).hexdigest() != IMAGE_SHA256:
        raise ValueError("P1 AIO stock image SHA-256 mismatch; expected release 2.1.2")
    # The AIO's root is a squashfs straight on the NOR's userapp0, no UBI.
    root = otra.partition(data, "userapp0", otra.lzo_decoder(library))
    if root[:4] != b"hsqs":
        raise ValueError("P1 AIO userapp0 is not a squashfs")
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as directory:
        staged = Path(directory) / "root.squashfs"
        staged.write_bytes(root)
        info = json.loads(subprocess.check_output([
            str(unsquashfs), "-cat", str(staged), "usr/usrdata/sdk_version.json"]))
        if (info.get("product_version"), info.get("software_version"),
                info.get("hardware_version")) != ("P1_SKY", "2.1.2.rel", "V1.3"):
            raise ValueError("unexpected P1 AIO product/version")
        manifest = {"product": "P1_SKY AIO", "version": "2.1.2.rel", "hardware": "V1.3",
                    "image_sha256": IMAGE_SHA256,
                    "rootfs_sha256": hashlib.sha256(root).hexdigest(),
                    "partition": "userapp0"}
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
