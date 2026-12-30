################################################################################
#
# analogascention-radio-sdio
#
################################################################################

# The analog receiver's radio image for the P1 ground units (AR8030 on SDIO):
# Open8030 at a commit of its own, not the HD firmware's, plus the patches here.
# They were made and tested on this commit and its Nano VRX profile. Same
# compiler and Zephyr as the open8030 package.
ANALOGASCENTION_RADIO_SDIO_VERSION = 6efc12c99b81750f3dc48fb884157452ae91be36
ANALOGASCENTION_RADIO_SDIO_SITE ?= https://github.com/gehee/Open8030.git
ANALOGASCENTION_RADIO_SDIO_SITE_METHOD = git
ANALOGASCENTION_RADIO_SDIO_LICENSE = MIT, GPL-3.0-or-later (the patch), Apache-2.0 (Zephyr), GPL-3.0+ with GCC runtime exception (libgcc)
ANALOGASCENTION_RADIO_SDIO_LICENSE_FILES = LICENSE THIRD_PARTY.md

# Firmware for the radio chip: the target's toolchain is not used.
ANALOGASCENTION_RADIO_SDIO_ADD_TOOLCHAIN_DEPENDENCY = NO
ANALOGASCENTION_RADIO_SDIO_DEPENDENCIES = \
	host-riscv64-zephyr-elf-toolchain host-zephyr host-zephyr-python \
	host-ninja $(BR2_CMAKE_HOST_DEPENDENCY)

define ANALOGASCENTION_RADIO_SDIO_BUILD_CMDS
	cd $(@D) && $(HOST_MAKE_ENV) USER_CACHE_DIR=$(@D)/build/cache \
		$(HOST_DIR)/bin/python3 ./open8030 image \
		--profile profiles/betafpv-p1-nano-vrx.c \
		--output $(@D)/analogascention-sdio.img \
		--cflags=-DAR_FACTORY_OPTIONAL \
		--zephyr $(HOST_ZEPHYR_WORKSPACE)/zephyr \
		--toolchain $(HOST_RISCV64_ZEPHYR_ELF_TOOLCHAIN_INSTALL_DIR) \
		--python $(HOST_DIR)/bin/python3 \
		--build-dir $(@D)/build
endef

define ANALOGASCENTION_RADIO_SDIO_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0644 $(@D)/analogascention-sdio.img $(TARGET_DIR)/lib/firmware/analogascention-sdio.img
endef

$(eval $(generic-package))
