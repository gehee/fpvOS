# CX10 radio configuration

`radio.json` is derived from the stock 18.21.17 ground radio
configuration (`bb_config_gnd.json`; identical in 18.21.10),
values carried over unchanged. The MAC addresses in it
(`66000000` / `66000001`) are the vendor placeholders from that
file, not a device identity — the same convention as the VRX.

The CX10 pin-mux differs from the Ascent VRX in 10 of 29 pins
(`radio-pinmux.json`), so the radio firmware needs its own
Open8030 profile, `profiles/ascent-f401.c`; borrowing
`ascent-vrx.c` would drive the wrong pins. Stock boot runs the
pin-mux before factory access, hence
`BR2_PACKAGE_OPEN8030_PINS_BEFORE_FACTORY=y` in the defconfig;
explicit I/O domains and factory-optional stay off until the
profile is validated on hardware.

Radio power/reset from stock scripts: GPIO12 radio 3V3 enable,
GPIO3 reset, GPIO35 SDIO IO voltage (vqmmc, 3.3 V). The CX10 is
single-antenna, so transmit-diversity settings do not help this
link. No TX power table is shipped for this board yet (the VRX
table is board-485 specific).

The defconfig selects the shared `caddx` ground hardware overlay
(`BR2_PACKAGE_OPEN8030_HARDWARE="caddx"`, as the VRX does);
`radio.json` here is the derived stock evidence the profile work
is based on.
