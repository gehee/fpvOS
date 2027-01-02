/* HGLRC Draco Lite Air Unit, SDIO transmitter (AP).
 *
 * Board identity, reverse engineered from the unit's own stock radio image
 * (bb_demo_air.img, SHA-256 372529a6...): the image's board-name detection
 * maps "fpv_air_pro" to variant 2, whose pin init (0x204d86) plus the shared
 * tail (0x234fe6) configures exactly the pin set below - the same 23 pins
 * as fpv_air_1t and the validated BetaFPV P1-air list. Stock function IDs
 * confirm the mux nibbles: GPIO functions 0x18+bank_base+pin (bank 0-4 =
 * 0x18-0x1c, bank 1 pin 0 = 0x1d, bank 3 pins 0-2 = 0x28-0x2a "D0-D2",
 * pins 10-12 = 0x32-0x34) are mux 0; the RF front-end controls (bank 3 pins
 * 4-9 = 0x7f-0x84) are mux 1; the bank-2 interface pins (stock functions
 * 0x47/0x49/0x4a) take the P1-air list's 4/9/6. Pad bytes for bank 3 pins
 * 0-2 come from the P1-air image's board table (stock writes pads through
 * its 0x219b78 argument). io_domains = 2 (bank 2), as every validated
 * air/gnd profile uses. The Lite Air's stock board name is "fpv_air_2t" in
 * the same image; its pins are carried from the variant-2 record above (the
 * air family shares the validated P1-air pin list) until the 2t variant's
 * init is traced separately. Reverse engineered data, not vendor executable
 * code. Bench-verify the 2TX_STBC front end and the link; the stock image
 * reports its build as Mar 10 2026. Provenance: profiles/README.md and
 * board/draco-lite-air/README.md.
 */
#include "ar_boot.h"

#include "bb_defaults.inc"

static const uint8_t pins[92] = {
    /* bank, pin, mux, pad */
    0, 0, 0, 0,
    0, 1, 0, 0,
    0, 2, 0, 0,
    0, 3, 0, 0,
    0, 4, 0, 0,
    1, 0, 0, 0,
    1, 3, 1, 0,
    1, 4, 1, 0,
    2, 2, 6, 0,
    2, 5, 4, 0,
    2, 4, 9, 0,
    3, 0, 0, 0x20,
    3, 1, 0, 0x40,
    3, 2, 0, 0x20,
    3, 4, 1, 0,
    3, 5, 1, 0,
    3, 6, 1, 0,
    3, 7, 1, 0,
    3, 8, 1, 0,
    3, 9, 1, 0,
    3, 10, 0, 0,
    3, 11, 0, 0,
    3, 12, 0, 0,
};

/* FCH encoding keys: the MCS -> frame-control-header key table from the box's
 * stock firmware (it differs from the Ascent images'). */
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
