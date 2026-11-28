################################################################################
#
# analogascention
#
################################################################################

# AnalogAscention is its own project: https://github.com/abdukir/AnalogAscention
# A release carries the two files this package needs as assets: the source
# (analogascention-VERSION.tar.gz, made by git archive) and the analog radio
# image (analogascention.img, built by firmware/build.sh from Open8030 and a
# patch, with Open8030's own RISC-V toolchain: it is not in the source tree).
# Both are checked against analogascention.hash. A new release changes the
# version line below and the hash file, nothing else (docs/RELEASING.md).
#
# To build a local checkout instead, without any download:
# ANALOGASCENTION_OVERRIDE_SRCDIR=/path/to/AnalogAscention (in local.mk or on the
# make command line); run firmware/build.sh in that checkout first, so that it
# holds firmware/analogascention.img.
ANALOGASCENTION_VERSION ?= 0.1.0-beta1
ANALOGASCENTION_SITE ?= https://github.com/abdukir/AnalogAscention/releases/download/v$(ANALOGASCENTION_VERSION)
ANALOGASCENTION_LICENSE = GPL-3.0-or-later, GPL-2.0-or-later (radio link client), OFL-1.1 (font), MIT or Public Domain (stb_truetype)
ANALOGASCENTION_LICENSE_FILES = LICENSE ui/font/OFL-ChakraPetch.txt ui/third_party/LICENSE-stb.txt

ifeq ($(ANALOGASCENTION_OVERRIDE_SRCDIR),)
# from ANALOGASCENTION_SITE, next to the source
ANALOGASCENTION_EXTRA_DOWNLOADS = analogascention.img
ANALOGASCENTION_RADIO_IMAGE = $(ANALOGASCENTION_DL_DIR)/analogascention.img
else
ANALOGASCENTION_RADIO_IMAGE = $(@D)/firmware/analogascention.img
endif

ANALOGASCENTION_BOARD = $(call qstrip,$(BR2_PACKAGE_ANALOGASCENTION_BOARD))

# Recording and playback (DVR) need the hardware codec library, Rockchip MPP:
# built in when the system has it, and the application is then linked
# dynamically. Without it the application is static and has no DVR.
ifeq ($(BR2_PACKAGE_ROCKCHIP_MPP),y)
ANALOGASCENTION_DEPENDENCIES += rockchip-mpp
ANALOGASCENTION_MAKE_OPTS += \
	MPP_INC=$(STAGING_DIR)/usr/include/rockchip \
	MPP_LIB=$(STAGING_DIR)/usr/lib
endif

define ANALOGASCENTION_BUILD_CMDS
	$(TARGET_MAKE_ENV) $(MAKE) -C $(@D) \
		CROSS="$(TARGET_CROSS)" \
		CFLAGS="$(TARGET_CFLAGS) -O3 -ffast-math -Wall" \
		BOARD="$(ANALOGASCENTION_BOARD)" \
		$(ANALOGASCENTION_MAKE_OPTS) \
		build/analogascention
endef

# No radio config is installed: analogascention-ctl makes it at each start from
# the box's own (/lib/firmware/bb_config_gnd_open8030.json, which fpvOS's
# open8030 package installs), as its content is the radio vendor's.
define ANALOGASCENTION_INSTALL_TARGET_CMDS
	test -f $(ANALOGASCENTION_RADIO_IMAGE) || \
		{ echo "analogascention: no radio image at $(ANALOGASCENTION_RADIO_IMAGE): run firmware/build.sh in the source tree" >&2; exit 1; }
	$(INSTALL) -D -m 0755 $(@D)/build/analogascention $(TARGET_DIR)/usr/bin/analogascention
	$(INSTALL) -D -m 0755 $(@D)/packaging/fpvos/analogascention-ctl $(TARGET_DIR)/usr/sbin/analogascention-ctl
	$(INSTALL) -D -m 0644 $(ANALOGASCENTION_RADIO_IMAGE) $(TARGET_DIR)/lib/firmware/analogascention.img
endef

# Start-up mode (the receiver's "Start-up: REMEMBER"): after S60ar8030 and
# S70kestrel, see the script.
define ANALOGASCENTION_INSTALL_INIT_SYSV
	$(INSTALL) -D -m 0755 $(@D)/packaging/fpvos/S75analogascention $(TARGET_DIR)/etc/init.d/S75analogascention
endef

$(eval $(generic-package))
