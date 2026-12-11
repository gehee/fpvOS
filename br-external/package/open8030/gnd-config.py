#!/usr/bin/env python3
"""gnd-config.py <stock bb_config_gnd_pro.json> <output>

The goggle radio's configuration under Open8030: the stock VRX Pro file with
fpvOS's link tuning: automatic width on, and the MCS table and timing every
fpvOS ground runs."""
import json
import sys

# The table every fpvOS ground runs (board/p1-goggle/radio.json, the stock
# VRX Pro file's own rows): thresholds in its SNR units, a row up only after
# 300 ms of good samples, down after 4 bad samples in 8 or 2 in a row.
MCS_TAB = [
    {"mcs": -1, "snr_up": 36, "snr_dw": 29},
    {"mcs": 0, "snr_up": 92, "snr_dw": 65},
    {"mcs": 3, "snr_up": 168, "snr_dw": 119},
    {"mcs": 5, "snr_up": 479, "snr_dw": 302},
    {"mcs": 6, "snr_up": 946, "snr_dw": 597},
    {"mcs": 8, "snr_up": 1888, "snr_dw": 1191},
    {"mcs": 10, "snr_up": 3682, "snr_dw": 2323},
]
ROW = {"ldpc_up_num": 0, "ldpc_dw_num": 4, "ldpc_dw_conti_num": 2,
       "up_keep_time": 300, "dw_keep_time": 15}
# Milliseconds after each MCS request before the next decision (stock 100).
HOLD_TIME = 50
ORDER = ["mcs", "snr_up", "snr_dw", "ldpc_up_num", "ldpc_dw_num",
         "ldpc_dw_conti_num", "up_keep_time", "dw_keep_time"]


def main(stock, output):
    try:
        with open(stock) as f:
            config = json.load(f)
    except OSError as e:
        sys.exit(f"gnd-config: {e} - run the VRX Pro firmware extractor, "
                 "or set OPEN8030_STOCK_GND_CONFIG")
    try:
        if config["baseband"]["basic"]["role"] != "dev":
            sys.exit(f"{stock}: not a ground (dev role) configuration")
        slot = config["baseband"]["basic"]["dev"]["mcs"]["slot"]
        slot["bw_auto"]["enable"]
        slot["mcs_tab"]
    except (KeyError, TypeError) as e:
        sys.exit(f"{stock}: no baseband.basic.dev.mcs.slot {e} - not the stock layout")
    slot["bw_auto"]["enable"] = True
    slot["hold_time"] = HOLD_TIME
    slot["mcs_tab"] = [{k: {**ROW, **row}[k] for k in ORDER} for row in MCS_TAB]
    with open(output, "w") as f:
        f.write(json.dumps(config, indent=1))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
