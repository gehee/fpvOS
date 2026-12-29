#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Adapt pinned Draco A2 Pro Air stock defaults (2.0.0 B07) to the validated Open8030 AP transport.

The vendor app normally supplies these settings. Do not include bench peer IDs
or factory offsets: Open8030 reads its OTP identity, Kestrel manages peers, and
radio-calibrate supplies the individual unit's power offsets at runtime.
"""
import json
import sys
from pathlib import Path


def configure(config):
    basic = config["baseband"]["basic"]
    basic["role"] = "ap"
    basic["ap"]["mcs"]["slot"]["init"] = -1
    # The AP parser requires at least one MCS policy row; the stock air
    # config carries none.  The grounds' hardware-verified table, until the
    # air unit gets its own tuning.
    tab = basic["ap"]["mcs"]["slot"].setdefault("mcs_tab", [])
    if not tab:
        for mcs, snr_up, snr_dw in ((-1, 36, 29), (0, 92, 65), (3, 168, 119),
                                    (5, 479, 302), (6, 946, 597), (8, 1888, 1191),
                                    (10, 3682, 2323)):
            tab.append({"mcs": mcs, "snr_up": snr_up, "snr_dw": snr_dw,
                        "ldpc_up_num": 0, "ldpc_dw_num": 4, "ldpc_dw_conti_num": 2,
                        "up_keep_time": 300, "dw_keep_time": 15})
    basic["ap"]["candidate"]["slot"] = []
    # Parsed as a placeholder; Open8030 replaces this with the radio OTP ID.
    basic["ap"]["mac"] = "00000000"
    basic["dev"]["ap_mac"] = "00000000"
    # The grounds' list (open8030/bb_config_fpvos_gnd.json): air and ground name
    # channels by index, so the order must match. 5839000 at index 15 is not
    # a typo; the stock Caddx ground lists have it there too. The fpvOS
    # Draco VRX ground uses the same base (hardware/draco.json overrides power
    # only), so the list is unchanged from P1 Air's.
    basic["channel"]["freq"] = [
        4915000, 4945000, 4975000, 5005000, 5035000, 5065000,
        5120000, 5160000, 5200000, 5240000, 5275000, 5320000,
        5360000, 5400000, 5440000, 5839000, 5475000, 5510000,
        5545000, 5580000, 5620000, 5660000, 5695000, 5740000,
        5770000, 5805000, 5878000, 5914000, 5955000, 5985000,
        6015000, 6045000, 6075000, 6110000, 6145000, 6180000,
        6220000, 6255000, 6290000, 6325000, 6360000, 6395000,
    ]
    basic["channel"]["init_chan"] = 25
    slot = basic["para"]["slot"]
    for direction in ("tx", "rx"):
        slot[direction].update(tintlv_len=12, tintlv_num=1, bandwidth="2.5")
    slot["rx"]["rx_mode"] = "1T1R"
    # The AP parser wants the slot single-stream and the broadcast STBC.
    slot["tx"]["tx_mode"] = "1TX"
    slot["tx"]["retx_count"] = 6
    broadcast = basic["para"]["br"]
    for direction in ("tx", "rx"):
        broadcast[direction].update(tintlv_len=12, tintlv_num=2, bandwidth="5")
    broadcast["rx"].update(enable_tintlv=True, rx_mode="2T2R_STBC")
    broadcast["tx"].update(retx_count=100, tx_mode="2TX_STBC")
    # Required by the AP parser: manual-on LNAs, no multi or RC hop.
    lna = basic.setdefault("lna", {})
    for section in ("inner", "fem"):
        lna.setdefault(section, {}).update(mode="manu", manu="on")
    basic["channel"].setdefault("multi_mode", {})["enable"] = False
    basic["channel"].setdefault("rc_hop", {})["enable"] = False
    basic["power"]["pwr_init"] = 23
    basic["power"].pop("pwr_offset", None)
    config.setdefault("sync_config", {})["enable"] = 0
    return config


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: configure.py STOCK.json OUTPUT.json")
    source, output = map(Path, sys.argv[1:])
    output.write_text(json.dumps(configure(json.loads(source.read_text())),
                                 separators=(",", ":"), sort_keys=True) + "\n")
