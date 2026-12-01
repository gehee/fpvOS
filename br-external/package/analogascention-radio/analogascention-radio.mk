################################################################################
#
# analogascention-radio
#
################################################################################

# AnalogAscention's analog radio image (/lib/firmware/analogascention.img),
# built here from source instead of taken from the release: Open8030 at the
# commit AnalogAscention's firmware/build.sh pins, plus the patch that ships in
# AnalogAscention's source (firmware/open8030-analog.patch), compiled with the
# same Zephyr and RISC-V compiler as the open8030 package (Zephyr 4.3.0, Zephyr
# SDK 1.0.1: the versions Open8030's toolchain.json pins).
#
# The commit must be the one firmware/build.sh names: the build stops if it is
# not. A new AnalogAscention release that moves it changes the version line
# below and the hash file. ANALOGASCENTION_RADIO_SITE: a mirror with that commit.
ANALOGASCENTION_RADIO_VERSION = 61f4dc7093f61049491fa8732141c7b1a8f32ad5
ANALOGASCENTION_RADIO_SITE ?= https://github.com/gehee/Open8030.git
ANALOGASCENTION_RADIO_SITE_METHOD = git
ANALOGASCENTION_RADIO_LICENSE = MIT, GPL-3.0-or-later (AnalogAscention's patch), Apache-2.0 (Zephyr), GPL-3.0+ with GCC runtime exception (libgcc)
ANALOGASCENTION_RADIO_LICENSE_FILES = LICENSE THIRD_PARTY.md
ANALOGASCENTION_RADIO_PROFILE = profiles/ascent-vrx-pro.c

# Firmware for the radio chip: the target's toolchain is not used.
ANALOGASCENTION_RADIO_ADD_TOOLCHAIN_DEPENDENCY = NO
ANALOGASCENTION_RADIO_DEPENDENCIES = \
	host-riscv64-zephyr-elf-toolchain host-zephyr host-zephyr-python \
	host-ninja $(BR2_CMAKE_HOST_DEPENDENCY)
# The patch is in AnalogAscention's source: extracted (or, with
# ANALOGASCENTION_OVERRIDE_SRCDIR, copied) before this package is patched.
ANALOGASCENTION_RADIO_PATCH_DEPENDENCIES = analogascention

define ANALOGASCENTION_RADIO_APPLY_PATCH
	grep -qx 'commit=$(ANALOGASCENTION_RADIO_VERSION)' $(ANALOGASCENTION_DIR)/firmware/build.sh || \
		{ echo "analogascention-radio: AnalogAscention's firmware/build.sh pins another Open8030 commit than $(ANALOGASCENTION_RADIO_VERSION):" \
			"$$(grep -m1 '^commit=' $(ANALOGASCENTION_DIR)/firmware/build.sh)" >&2; exit 1; }
	$(APPLY_PATCHES) $(@D) $(ANALOGASCENTION_DIR)/firmware open8030-analog.patch
endef
ANALOGASCENTION_RADIO_POST_PATCH_HOOKS += ANALOGASCENTION_RADIO_APPLY_PATCH

# The same build as firmware/build.sh: ./open8030 image --profile
# profiles/ascent-vrx-pro.c --cflags=-DAR_FORCE_USB. The result is compared
# with the reference SHA-256 AnalogAscention publishes; a difference is only
# reported (expected once the patch or the toolchain moves).
define ANALOGASCENTION_RADIO_BUILD_CMDS
	cd $(@D) && $(HOST_MAKE_ENV) USER_CACHE_DIR=$(@D)/build/cache \
		$(HOST_DIR)/bin/python3 ./open8030 image \
		--profile $(ANALOGASCENTION_RADIO_PROFILE) \
		--output $(@D)/analogascention.img \
		--cflags=-DAR_FORCE_USB \
		--zephyr $(HOST_ZEPHYR_WORKSPACE)/zephyr \
		--toolchain $(HOST_RISCV64_ZEPHYR_ELF_TOOLCHAIN_INSTALL_DIR) \
		--python $(HOST_DIR)/bin/python3 \
		--build-dir $(@D)/build
	ref=$$(cut -d' ' -f1 $(ANALOGASCENTION_DIR)/firmware/analogascention.img.sha256); \
	got=$$(sha256sum $(@D)/analogascention.img | cut -d' ' -f1); \
	if [ "$$got" = "$$ref" ]; then \
		echo "analogascention-radio: analogascention.img $$got, the same as AnalogAscention's reference"; \
	else \
		echo "analogascention-radio: WARNING: analogascention.img $$got differs from AnalogAscention's reference $$ref" >&2; \
	fi
endef

define ANALOGASCENTION_RADIO_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0644 $(@D)/analogascention.img $(TARGET_DIR)/lib/firmware/analogascention.img
endef

$(eval $(generic-package))
