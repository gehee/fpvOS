#!/usr/bin/env python3
"""Host-side checks for the ascent-f401 (CX10) board target.

No hardware, no Buildroot, no dtc needed: stdlib only. Run from
anywhere:

    python3 br-external/board/ascent-f401/tests/test_board401.py

Checks are deliberately negative as well as positive: the board
must not contain VRX/P1 values that were never verified for the
CX10 (LT9611, Gnd485, the VRX radio profile, a bound GM8827C
node at the excluded 0x39), and must keep the experimental
status honest in its README.
"""
import json
import re
import sys
from pathlib import Path

BOARD = Path(__file__).resolve().parent.parent
ROOT = BOARD.parents[2]
FAILURES = []


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f" -- {detail}" if detail and not ok else ""))
    if not ok:
        FAILURES.append(name)


def read(path):
    return Path(path).read_text(errors="replace")


def strip_comments(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return "\n".join(l for l in text.splitlines()
                      if not l.lstrip().startswith("#"))


dts = read(BOARD / "dts/ascent-f401.dts")
dts_code = strip_comments(dts)
defconfig = read(ROOT / "br-external/configs/ascentf401_defconfig")
fragment = read(BOARD / "linux.fragment")
readme = read(BOARD / "README.md")

# Registration: every place a new board must be wired in.
check("board Kconfig symbol",
      "config BR2_FPVOS_BOARD_ASCENT_F401" in read(ROOT / "br-external/board/Config.in"))
check("build.sh target", "ascent-f401 [config|kernel|all]" in read(ROOT / "build.sh"))
check("updater choice + backend",
      "BR2_PACKAGE_FPVOS_UPDATE_ASCENT_F401" in
      read(ROOT / "br-external/package/fpvos-update/Config.in") and
      "backends/ascent-f401/backend.mk" in
      read(ROOT / "br-external/package/fpvos-update/fpvos-update.mk"))
check("kestrel-native depends",
      "BR2_FPVOS_BOARD_ASCENT_F401" in
      read(ROOT / "br-external/package/kestrel-native/Config.in"))
check("fpvos-recovery depends",
      "BR2_PACKAGE_FPVOS_UPDATE_ASCENT_F401" in
      read(ROOT / "br-external/package/fpvos-recovery/Config.in"))
check("external.mk layout header hook",
      "ASCENT_F401_LAYOUT_KERNEL_HEADER" in read(ROOT / "br-external/external.mk"))

# Defconfig: F401 symbols land, codec reuses the verified profile.
for sym in ["BR2_FPVOS_BOARD_ASCENT_F401=y",
            "BR2_PACKAGE_FPVOS_UPDATE_ASCENT_F401=y",
            "BR2_PACKAGE_AR9311_FIRMWARE_ASCENT_17_5_15=y",
            'BR2_PACKAGE_OPEN8030_PROFILE="ascent-vrx.c"',
            'BR2_PACKAGE_FPVOS_USB_BOARD="ascent-f401"',
            "board/ascent-f401/linux-patches",
            "board/ascent-vrx/linux-patches"]:
    check(f"defconfig {sym}", sym in defconfig)
check("defconfig has no dropped OPEN8030_CONFIG symbol",
      "OPEN8030_CONFIG=" not in defconfig)

# DTS: CX10 wiring in, other boards' wiring out.
for needle in ['compatible = "caddx,ascent-f401"',
               'model = "Caddx Ascent Goggles F401 V2.0 (CX10)"',
               'artosyn,display-profile = "ascent-f401-bt1120"',
               'compatible = "nxp,pcf8563"',
               'label = "fpvos"']:
    check(f"dts {needle}", needle in dts_code)
for banned in ["LT9611", "lt9611", "Gnd485", "gnd485", "QY45043A0",
               "bridge@39", "gm8827c@"]:
    check(f"dts code has no {banned}", banned not in dts_code)
check("dts i2c4 has no resets property",
      "periph_reset 20" not in dts_code)
check("dts SoC rtc disabled (PCF8563 is the clock)",
      re.search(r"&rtc \{\s*status = \"disabled\";", dts_code) is not None)
# Supply: ar9311_temp hwmon in0 on SAR ADC ch 1 with the CX10's own
# measured divider ratio; no borrowed VRX vin-fit, and &adc (IIO)
# disabled so the temp driver is the ADC's only sampler.
check("dts supply vin channel/ratio on soc_temp",
      "artosyn,vin-channel = <1>;" in dts_code and
      "artosyn,vin-ratio-permille = <15216>;" in dts_code)
check("dts has no vin-fit (board-485 coefficients)",
      "vin-fit" not in dts_code)
check("dts adc disabled (soc_temp owns the SAR ADC)",
      re.search(r"&adc \{\s*status = \"disabled\";", dts_code) is not None)
check("defconfig ar9311_temp enabled",
      "BR2_PACKAGE_AR9311_TEMP=y" in defconfig)
check("fragment has no IIO SAR ADC",
      "CONFIG_ARTOSYN_ADC=y" not in fragment)

# Fragment: BT.1120 panel, no HDMI bridge, no GM8827C driver, PCF8563.
for needle in ["CONFIG_DRM_PANEL_ASCENT_F401_BT1120=y",
               "CONFIG_RTC_DRV_PCF8563=y",
               "CONFIG_GPIO_SYSFS=y", "CONFIG_I2C_CHARDEV=y"]:
    check(f"fragment {needle}", needle in fragment)
check("fragment has no LT9611", "LT9611" not in strip_comments(fragment))
check("fragment has no GM8827C driver",
      "CONFIG_DRM_GM8827C" not in fragment)
check("defconfig vo-aacenc for DVR audio",
      "BR2_PACKAGE_VO_AACENC=y" in defconfig)
check("dts backlight default off until sequenced",
      "default-brightness-level = <0>;" in dts_code)

# Backend profile: board 401, partition-capped bundle, restore bundle
# declared (stock kernel+DTB; round trip not yet hardware-verified).
profile = json.loads(read(ROOT / "br-external/package/fpvos-update"
                               "/backends/ascent-f401/profile.json"))
check("profile board_id/hardware",
      profile["board_id"] == 401 and profile["hardware"] == "Gnd401")
check("profile dtb name", profile["names"][1] == "ascent-f401.dtb")
check("profile bundle within fpvos partition limit",
      profile["bundle_limits"][0] <= 21757952)
check("profile limits kernel/dtb/rootfs",
      profile["limits"] == [6291456, 393216, 16777216])
check("profile restore declared",
      profile["counts"] == [3, 2] and
      profile["restore_sources"] == ["kernel.before.bin", "dtb.before.bin"] and
      profile["bundle_limits"][1] == 6685184)
backend = ROOT / "br-external/package/fpvos-update/backends/ascent-f401"
for src in ["images.c", "nand.c"]:
    check(f"backend {src} has no gnd485",
          "gnd485" not in read(backend / src).lower())
check("backend expects the DTS root compatible",
      '"caddx,ascent-f401"' in read(backend / "images.c"))
# No flash writes until the way back to stock is proven on the goggles.
nand = strip_comments(read(backend / "nand.c"))
check("backend NAND writes off",
      re.search(r"^\s*#define NAND_WRITES 0$", read(backend / "nand.c"), re.M) is not None
      and "if (!NAND_WRITES && (is_install || is_clean))" in nand)
check("update-helper refuses clean and install",
      "    clean|install)\n" in read(backend / "update-helper"))

# The kernel patch's hunk headers match its lines: patch(1) refuses it otherwise.
def bad_hunks(text):
    bad, lines, i = [], text.split("\n"), 0
    while i < len(lines):
        m = re.match(r"@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@", lines[i])
        i += 1
        if not m:
            continue
        head, old, new = i, int(m[1] or 1), int(m[2] or 1)
        while (old > 0 or new > 0) and i < len(lines) and lines[i][:1] in (" ", "+", "-"):
            old -= lines[i][0] in " -"
            new -= lines[i][0] in " +"
            i += 1
        after = lines[i] if i < len(lines) else ""
        if old or new or (after[:1] in (" ", "+", "-") and not after.startswith("--- ")):
            bad.append(head)
    return bad


usb_patch = ROOT / "br-external/package/fpvos-usb/0002-boards-ascent-f401.patch"
for hook in ["radio-stop", "chip-load", "radio-start", "temperature"]:
    check(f"fpvos-usb hook {hook}",
          f"+++ b/boards/ascent-f401/{hook}\n" in read(usb_patch))
for patch in sorted((BOARD / "linux-patches").glob("*.patch")) + [usb_patch]:
    bad = bad_hunks(read(patch))
    check(f"{patch.name} hunk line counts", not bad, f"at lines {bad}")

# Evidence files parse and stay honest.
keys = json.loads(read(BOARD / "keys.json"))
check("keys on i2c-1 0x54, 8 entries",
      keys["i2c"]["bus"] == 1 and keys["i2c"]["slave_address_7bit"] == "0x54"
      and len(keys["i2c"]["table"]) == 8)
gm = json.loads(read(BOARD / "gm8827c-init.json"))
check("gm8827c bus unidentified, table present",
      gm["i2c"]["bus"] is None and len(gm["init_table"]) == 15)
radio = read(BOARD / "radio.json")
check("radio.json MACs are placeholders", "66000000" in radio)

# Panel script: stock sequence, GPIO20 PDWN, no bridge force-init.
s45 = read(BOARD / "rootfs-overlay/etc/init.d/S45ascent-f401-panel")
check("S45 PDWN GPIO20", "PDWN_GPIO=20" in s45)
check("S45 bias 0x3e", "0x3e" in s45)
check("S45 gpio base not found fails, no fallback 0",
      "GPIO_BASE=0" not in s45 and "echo 0)" not in s45 and "no Artosyn gpiochip" in s45)
check("S45 no force-init / persist experiment flags",
      "force-bridge-init" not in s45 and "strap105" not in s45
      and "pdwn-gpio" not in s45)

# Honesty: experimental status and garble stated, no vendor blobs.
check("README says experimental + garbled",
      "experimental" in readme.lower() and "garbled" in readme.lower())
blobs = [p for p in BOARD.rglob("*")
         if p.suffix in (".bin", ".img", ".fwu", ".dtb") and p.is_file()]
check("no vendor binaries in board dir", not blobs, str(blobs))

print()
if FAILURES:
    print(f"{len(FAILURES)} FAILURES: {FAILURES}")
    sys.exit(1)
print("ascent-f401 board checks OK")
