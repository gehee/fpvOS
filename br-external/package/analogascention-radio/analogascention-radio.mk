################################################################################
#
# analogascention-radio
#
################################################################################

# AnalogAscention's analog radio images, built here from source instead of
# taken from the release: Open8030 at the commit AnalogAscention's
# firmware/build.sh pins, plus a patch that ships in AnalogAscention's source,
# compiled with the same Zephyr and RISC-V compiler as the open8030 package
# (Zephyr 4.3.0, Zephyr SDK 1.0.1: the versions Open8030's toolchain.json pins).
# One image per patch, as its release has them (in /lib/firmware):
#   analogascention.img          firmware/open8030-analog.patch: the CPU path
#   analogascention-dmadiv.img   firmware/open8030-analog-dmadiv.patch: the DMA
#                                stream with antenna diversity (mode 59), the
#                                default sample path since 0.1.0-beta8
#   analogascention-dmawide.img  firmware/open8030-analog-dmawide.patch: the
#                                16 MHz DMA stream of antenna A (mode 43), what
#                                its receiver takes without the one above
#   analogascention-dmafuse.img  firmware/open8030-analog-dmafuse.patch (from
#                                0.1.0-beta10 on): the dmadiv image plus the
#                                two-antenna pair stream (mode 61), for the
#                                experimental RADIO > Antennas FUSION; loaded
#                                only when that is chosen
# With BR2_PACKAGE_ANALOGASCENTION_RADIO_SDIO, for a radio on SDIO, one image only:
#   analogascention-sdio.img     open8030-analog-dmadiv.patch and on top of it
#                                open8030-analog-sdio.patch: mode 59 over SDIO
# Each patch is against the pinned commit itself (its release builds each in a
# fresh clone): the variants are built in copies of the source taken before
# the first patch, under variants/ (made by the patch step, on a fresh
# extraction: it is never there before).
#
# The commit must be the one firmware/build.sh names: the build stops if it is
# not. A new AnalogAscention release that moves it changes the version line
# below and the hash file. ANALOGASCENTION_RADIO_SITE: a mirror with that commit.
ANALOGASCENTION_RADIO_VERSION = 61f4dc7093f61049491fa8732141c7b1a8f32ad5
ANALOGASCENTION_RADIO_SITE ?= https://github.com/gehee/Open8030.git
ANALOGASCENTION_RADIO_SITE_METHOD = git
ANALOGASCENTION_RADIO_LICENSE = MIT, GPL-3.0-or-later (the AnalogAscention patches), Apache-2.0 (Zephyr), GPL-3.0+ with GCC runtime exception (libgcc)
ANALOGASCENTION_RADIO_LICENSE_FILES = LICENSE THIRD_PARTY.md
ifeq ($(BR2_PACKAGE_ANALOGASCENTION_RADIO_SDIO),y)
ANALOGASCENTION_RADIO_PROFILE = profiles/betafpv-p1-nano-vrx.c
ANALOGASCENTION_RADIO_CFLAGS = -DAR_FACTORY_OPTIONAL
ANALOGASCENTION_RADIO_IMAGE = analogascention-sdio
ANALOGASCENTION_RADIO_PATCHES = open8030-analog-dmadiv.patch open8030-analog-sdio.patch
else
ANALOGASCENTION_RADIO_PROFILE = profiles/ascent-vrx-pro.c
ANALOGASCENTION_RADIO_CFLAGS = -DAR_FORCE_USB
ANALOGASCENTION_RADIO_IMAGE = analogascention
ANALOGASCENTION_RADIO_PATCHES = open8030-analog.patch
endif

# Firmware for the radio chip: the target's toolchain is not used.
ANALOGASCENTION_RADIO_ADD_TOOLCHAIN_DEPENDENCY = NO
ANALOGASCENTION_RADIO_DEPENDENCIES = \
	host-riscv64-zephyr-elf-toolchain host-zephyr host-zephyr-python \
	host-ninja $(BR2_CMAKE_HOST_DEPENDENCY)
# The patches are in AnalogAscention's source: extracted (or, with
# ANALOGASCENTION_OVERRIDE_SRCDIR, copied) before this package is patched.
ANALOGASCENTION_RADIO_PATCH_DEPENDENCIES = analogascention

# The variants, by image name without .img: the patch of each is
# firmware/open8030-NAME.patch with "analogascention" read as "analog", its
# reference SHA-256 firmware/NAME.img.sha256.
ifneq ($(BR2_PACKAGE_ANALOGASCENTION_RADIO_SDIO),y)
ANALOGASCENTION_RADIO_VARIANTS = analogascention-dmadiv analogascention-dmawide analogascention-dmafuse
endif

define ANALOGASCENTION_RADIO_APPLY_PATCH
	grep -qx 'commit=$(ANALOGASCENTION_RADIO_VERSION)' $(ANALOGASCENTION_DIR)/firmware/build.sh || \
		{ echo "analogascention-radio: AnalogAscention's firmware/build.sh pins another Open8030 commit than $(ANALOGASCENTION_RADIO_VERSION):" \
			"$$(grep -m1 '^commit=' $(ANALOGASCENTION_DIR)/firmware/build.sh)" >&2; exit 1; }
	$(foreach v,$(ANALOGASCENTION_RADIO_VARIANTS),
		mkdir -p $(@D)/variants/$(v)
		tar -C $(@D) --exclude=./variants -cf - . | tar -C $(@D)/variants/$(v) -xf -
		$(APPLY_PATCHES) $(@D)/variants/$(v) $(ANALOGASCENTION_DIR)/firmware $(subst analogascention,open8030-analog,$(v)).patch
	)
	$(foreach p,$(ANALOGASCENTION_RADIO_PATCHES),
		$(APPLY_PATCHES) $(@D) $(ANALOGASCENTION_DIR)/firmware $(p)
	)
endef
ANALOGASCENTION_RADIO_POST_PATCH_HOOKS += ANALOGASCENTION_RADIO_APPLY_PATCH

# The same build as firmware/build.sh: ./open8030 image, --profile and --cflags
# as there, in the tree $(1), to $(1)/$(2).img. The result is compared with the reference SHA-256
# AnalogAscention publishes; a difference is only reported (expected once the
# patch or the toolchain moves).
define ANALOGASCENTION_RADIO_BUILD_ONE
	cd $(1) && $(HOST_MAKE_ENV) USER_CACHE_DIR=$(1)/build/cache \
		$(HOST_DIR)/bin/python3 ./open8030 image \
		--profile $(ANALOGASCENTION_RADIO_PROFILE) \
		--output $(1)/$(2).img \
		--cflags=$(ANALOGASCENTION_RADIO_CFLAGS) \
		--zephyr $(HOST_ZEPHYR_WORKSPACE)/zephyr \
		--toolchain $(HOST_RISCV64_ZEPHYR_ELF_TOOLCHAIN_INSTALL_DIR) \
		--python $(HOST_DIR)/bin/python3 \
		--build-dir $(1)/build
	ref=$$(cut -d' ' -f1 $(ANALOGASCENTION_DIR)/firmware/$(2).img.sha256); \
	got=$$(sha256sum $(1)/$(2).img | cut -d' ' -f1); \
	if [ "$$got" = "$$ref" ]; then \
		echo "analogascention-radio: $(2).img $$got, the same as AnalogAscention's reference"; \
	else \
		echo "analogascention-radio: WARNING: $(2).img $$got differs from AnalogAscention's reference $$ref" >&2; \
	fi
endef

define ANALOGASCENTION_RADIO_BUILD_CMDS
	$(call ANALOGASCENTION_RADIO_BUILD_ONE,$(@D),$(ANALOGASCENTION_RADIO_IMAGE))
	$(foreach v,$(ANALOGASCENTION_RADIO_VARIANTS),
		$(call ANALOGASCENTION_RADIO_BUILD_ONE,$(@D)/variants/$(v),$(v))
	)
endef

define ANALOGASCENTION_RADIO_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0644 $(@D)/$(ANALOGASCENTION_RADIO_IMAGE).img $(TARGET_DIR)/lib/firmware/$(ANALOGASCENTION_RADIO_IMAGE).img
	$(foreach v,$(ANALOGASCENTION_RADIO_VARIANTS),
		$(INSTALL) -D -m 0644 $(@D)/variants/$(v)/$(v).img $(TARGET_DIR)/lib/firmware/$(v).img
	)
endef

$(eval $(generic-package))
