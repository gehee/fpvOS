/* HGLRC Draco GND (B07, 2 W), SDIO receiver (DEV).
 * Host: AR9311 (artosyn_sdio.ko), SDIO ID 4152:8031.
 * Draco's stock radio image (bb_demo_gnd.img, board "c401_pro") is the same
 * c401 generation as the SteadyDigital receiver's, so the pin list, the RF
 * front-end tail (banks 2 and 3) and the bank-2 I/O domain are inherited
 * from that profile. Draco's own RF power calibration is separate:
 * hardware/draco.json carries the stock B07 table (closeloop, 5-32 dBm).
 * Verified on a Draco B07 unit on 2026-12-14: bound to a Caddx Ascent
 * Lite+ and streamed live video at MCS 8, 20 MHz, SNR about 16 dB with no
 * lost frames. The stock image itself never answers the host's link hello
 * over SDIO; that is why this profile replaces it. No SPI flash on this
 * board: build with -DAR_FACTORY_OPTIONAL.
 * Reverse engineered data, not vendor executable code.
 * Provenance and differences from other profiles: profiles/README.md.
 */
#include "ar_boot.h"

#include "bb_defaults.inc"

static const uint8_t pins[80] = {
    /* bank, pin, mux, 0 - board type 5's pin list, then its RF front-end tail */
    0, 0, 0, 0,
    0, 1, 0, 0,
    0, 2, 0, 0,
    0, 3, 0, 0,
    0, 4, 0, 0,
    1, 0, 0, 0,
    1, 3, 1, 0,
    1, 4, 1, 0,
    2, 4, 9, 0,
    2, 2, 6, 0,
    2, 5, 4, 0,
    3, 10, 0, 0,
    3, 11, 0, 0,
    3, 12, 0, 0,
    3, 4, 1, 0,
    3, 5, 1, 0,
    3, 6, 1, 0,
    3, 7, 1, 0,
    3, 8, 1, 0,
    3, 9, 1, 0,
};

/* FCH encoding keys: the MCS -> frame-control-header key table, inherited
 * from the c401_pro generation stock firmware (it differs from the Ascent
 * images'). Draco's own stock image stores its boot data in a layout the
 * extraction tooling does not read yet. */
static const uint8_t fch_keys[100] = {
    0x02, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x02, 0x00, 0x00,
    0x00, 0x00, 0x01, 0x00, 0x00, 0x01, 0x01, 0x00, 0x00, 0x02, 0x01, 0x00, 0x00, 0x00, 0x02, 0x00, 0x00, 0x01, 0x02, 0x00,
    0x00, 0x02, 0x02, 0x00, 0x00, 0x00, 0x03, 0x00, 0x00, 0x01, 0x03, 0x00, 0x00, 0x02, 0x03, 0x00, 0x00, 0x00, 0x04, 0x00,
    0x00, 0x01, 0x04, 0x00, 0x00, 0x00, 0x01, 0x01, 0x00, 0x01, 0x01, 0x01, 0x00, 0x02, 0x01, 0x01, 0x00, 0x00, 0x02, 0x01,
    0x00, 0x01, 0x02, 0x01, 0x00, 0x02, 0x02, 0x01, 0x00, 0x00, 0x03, 0x01, 0x00, 0x01, 0x03, 0x01, 0x00, 0x02, 0x03, 0x01,
};

const struct ar_boot_profile ar_boot_embedded_profile = {
    .defaults = defaults,
    .defaults_length = sizeof defaults,
    .pins = pins,
    .pins_length = sizeof pins,
    .plan = NULL,
    .plan_length = 0,
    .fch_keys = fch_keys,
    .keys_length = sizeof fch_keys,
    .flash_parts = NULL,  /* no table: identify by SFDP */
    .flash_part_count = 0,
    .io_domains = 2,     /* stock: bank 2's domain */
};