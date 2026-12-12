#!/usr/bin/env python3
"""gnd-config.py <bb_config_fpvos_gnd.json> <hardware.json> <output> [--auto-width]

A ground's Open8030 radio configuration: fpvOS's own, shared by every ground
(bb_config_fpvos_gnd.json: the MCS table and its timing, the link profiles,
the channel plan), with the receiver family's hardware values laid over it
(hardware/*.json: PA calibration, starting power, ranging offset).
--auto-width turns on automatic channel width (bw_auto), for the grounds
whose 40 MHz modes need it.

A hardware file may only add keys the shared file does not have, so a
setting lives in exactly one of the two."""
import json
import sys


def merge(shared, hardware, path=""):
    for key, value in hardware.items():
        where = f"{path}.{key}" if path else key
        if key not in shared:
            shared[key] = value
        elif isinstance(shared[key], dict) and isinstance(value, dict):
            merge(shared[key], value, where)
        else:
            sys.exit(f"gnd-config: {where} is in both the shared and the hardware file")


def dumps(value, indent=0):
    """JSON with one key per line and short lists on one line."""
    pad = " " * indent
    if isinstance(value, dict):
        if not value:
            return "{}"
        items = [f'{pad} {json.dumps(k)}: {dumps(v, indent + 1)}' for k, v in value.items()]
        return "{\n" + ",\n".join(items) + f"\n{pad}}}"
    if isinstance(value, list) and not any(isinstance(v, (dict, list)) for v in value):
        return "[" + ", ".join(json.dumps(v) for v in value) + "]"
    if isinstance(value, list):
        items = [f"{pad} {dumps(v, indent + 1)}" for v in value]
        return "[\n" + ",\n".join(items) + f"\n{pad}]"
    return json.dumps(value)


def main(argv):
    flags = [a for a in argv if a.startswith("--")]
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 3 or set(flags) - {"--auto-width"}:
        sys.exit(__doc__)
    shared_path, hardware_path, output = args
    with open(shared_path) as f:
        config = json.load(f)
    with open(hardware_path) as f:
        merge(config, json.load(f))
    config["baseband"]["basic"]["dev"]["mcs"]["slot"]["bw_auto"]["enable"] = "--auto-width" in flags
    with open(output, "w") as f:
        f.write(dumps(config) + "\n")


if __name__ == "__main__":
    main(sys.argv[1:])
