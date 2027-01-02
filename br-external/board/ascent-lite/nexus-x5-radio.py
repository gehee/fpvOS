#!/usr/bin/env python3
"""Make the Ascent Nexus X5's radio config from the Lite+'s.

    nexus-x5-radio.py bb_config_sky_cx472.json bb_config_sky_cx4722.json

The Nexus X5 (stock board type 4722) is new in stock 18.21.17, which starts
its radio with bb_demo_sky_cx472.img, the Lite+'s chip firmware, and
bb_config_sky_cx4722.json. fpvOS's air image is built on stock 18.21.10,
which has no such file. It is the Lite+'s bb_config_sky_cx472.json (the same
in 18.21.10 and 18.21.17) with three changes:

  - tx_mode 1TX -> 2TX_STBC and rx_mode 1T1R -> 2T2R_STBC: both RF paths;
  - in the TX power table (9 to 29 dBm), the second path's gain code (5th
    column) and, at 25 and 26 dBm, the code after it.

Only those values are here. The input and the output are checked against
the SHA-256 of stock's files, so the result is byte for byte 18.21.17's
bb_config_sky_cx4722.json, or nothing is written.
"""
import hashlib
import re
import sys

LITE_PLUS_SHA256 = "05142454c5f04ec78d25352716c201fe17d4ad75000193b455b28a872ac147ec"
NEXUS_X5_SHA256 = "ee20634009fcf660349b316aabbc1d1435d998e0a33f484215d93f575224b984"

MODES = {'"tx_mode": "1TX"': '"tx_mode": "2TX_STBC"',
         '"rx_mode": "1T1R"': '"rx_mode": "2T2R_STBC"'}
# dBm: (5th column, 6th column or None for unchanged)
POWER = {
    9: ("28", None), 10: ("27", None), 11: ("26", None), 12: ("25", None),
    13: ("24", None), 14: ("23", None), 15: ("22", None), 16: ("21", None),
    17: ("20", None), 18: ("1F", None), 19: ("1E", None), 20: ("1D", None),
    21: ("1C", None), 22: ("1B", None), 23: ("1A", None), 24: ("19", None),
    25: ("18", "90"), 26: ("17", "95"), 27: ("16", None), 28: ("15", None),
    29: ("15", None),
}


def die(msg):
    sys.exit(f"nexus-x5-radio: {msg}")


def main():
    if len(sys.argv) != 3:
        die("usage: nexus-x5-radio.py LITE_PLUS_JSON OUT_JSON")
    src = open(sys.argv[1], "rb").read()
    if hashlib.sha256(src).hexdigest() != LITE_PLUS_SHA256:
        die(f"{sys.argv[1]} is not stock's bb_config_sky_cx472.json")
    text = src.decode("utf-8")

    for old, new in MODES.items():
        if text.count(old) != 1:
            die(f"expected one {old}")
        text = text.replace(old, new)

    def row(m):
        dbm = int(m.group(2))
        codes = re.findall(r'"([0-9A-F]{2})"', m.group(3))
        if dbm not in POWER or len(codes) != 8:
            return m.group(0)
        c5, c6 = POWER.pop(dbm)
        parts = re.split(r'("[0-9A-F]{2}")', m.group(3))
        # parts: [pre, "c1", sep, "c2", ...]: the codes are at the odd indices.
        parts[9] = f'"{c5}"'
        if c6 is not None:
            parts[11] = f'"{c6}"'
        return m.group(1) + "".join(parts)

    text = re.sub(r'(\t+"(\d+)dbm"\s*: )(\[[^\]]*\])', row, text)
    if POWER:
        die(f"no power row for {sorted(POWER)} dBm")

    out = text.encode("utf-8")
    if hashlib.sha256(out).hexdigest() != NEXUS_X5_SHA256:
        die("the result is not stock 18.21.17's bb_config_sky_cx4722.json")
    with open(sys.argv[2], "wb") as f:
        f.write(out)


if __name__ == "__main__":
    main()
