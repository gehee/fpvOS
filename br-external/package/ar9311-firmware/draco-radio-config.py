#!/usr/bin/env python3
"""Assemble B07 static RF defaults; device calibration is merged at boot.

Mirrors the stock startup's channel/customer/user overlay order. Factory
power offsets and saved pairing are deliberately not taken from another unit.
"""
import json
from pathlib import Path
import sys


def merge(base, patch):
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            merge(base[key], value)
        else:
            base[key] = value
    return base


def assemble(directory):
    base = json.loads((directory / "bb_config_gnd.json").read_text())
    for name in ("chan_valid_bmp.json", "cust_valid_bmp.json", "usr_cfg.json"):
        patch = json.loads((directory / name).read_text())
        if not isinstance(patch, dict):
            raise ValueError("expected a configuration object: " + name)
        merge(base, patch)
    if base.get("board") != "c401_pro":
        raise ValueError("unexpected Draco RF board")
    if base["baseband"]["basic"]["power"]["pwr_offset"] != [0, 0, 0, 0]:
        raise ValueError("release contains unexpected per-device offsets")
    # fpvOS uses the air unit as AP and every receiver as DEV. This changes
    # protocol role only; RF pin setup, channel masks and power tables remain
    # Draco's. A new receiver starts unpaired; Kestrel applies its saved AP.
    base["baseband"]["basic"]["role"] = "dev"
    base["baseband"]["basic"]["dev"]["ap_mac"] = "00000000"
    return base


if __name__ == "__main__":
    result = assemble(Path(sys.argv[1]))
    Path(sys.argv[2]).write_text(json.dumps(result, indent=2) + "\n")
