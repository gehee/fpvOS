################################################################################
#
# ar9311-radio
#
################################################################################

AR9311_RADIO_VERSION = 1
AR9311_RADIO_SITE = $(BR2_EXTERNAL_FPVOS_PATH)/package/ar9311-radio/src
AR9311_RADIO_SITE_METHOD = local
AR9311_RADIO_LICENSE = GPL-2.0-or-later (kernel module), GPL-3.0 (client)
AR9311_RADIO_LICENSE_FILES = LICENSE COPYING.GPL3
AR9311_RADIO_DEPENDENCIES = ar-libre ar9311-mmc
ifeq ($(BR2_PACKAGE_AR9311_RADIO_OPEN8030),y)
AR9311_RADIO_DEPENDENCIES += open8030
else
AR9311_RADIO_DEPENDENCIES += ar9311-firmware
endif
AR9311_RADIO_MODULE_SUBDIRS = .

ifeq ($(BR2_PACKAGE_AR9311_RADIO_CALIBRATION),y)
AR9311_RADIO_DEPENDENCIES += jansson

define AR9311_RADIO_BUILD_CALIBRATION
	$(TARGET_CC) $(TARGET_CFLAGS) -Wall -Wextra -Werror \
		$(@D)/calibrate.c $(TARGET_LDFLAGS) -ljansson -o $(@D)/radio-calibrate
endef

define AR9311_RADIO_INSTALL_CALIBRATION
	$(INSTALL) -D -m 0755 $(@D)/radio-calibrate $(TARGET_DIR)/usr/libexec/radio-calibrate
endef
endif

# The P1 inittabs and update helpers run S43factory unconditionally: install it
# on those boards with the radio itself, not only with calibration (it mounts
# the factory volume read-only and is harmless without radio-calibrate).
ifneq ($(BR2_FPVOS_BOARD_P1_AIR)$(BR2_FPVOS_BOARD_P1_GOGGLE)$(BR2_FPVOS_BOARD_P1_GND)$(BR2_FPVOS_BOARD_DRACO_VRX),)
define AR9311_RADIO_INSTALL_FACTORY
	$(INSTALL) -D -m 0755 $(@D)/S43factory $(TARGET_DIR)/etc/init.d/S43factory
endef
endif

define AR9311_RADIO_BUILD_CMDS
	test "$(BR2_PACKAGE_AR9311_RADIO_OPEN8030)" != y -o "$(BR2_PACKAGE_OPEN8030_TRANSPORT_SDIO)" = y || \
		{ echo "AR9311 radio requires Open8030 SDIO transport" >&2; exit 1; }
	$(AR9311_RADIO_BUILD_CALIBRATION)
	$(TARGET_CC) $(TARGET_CFLAGS) -Wall -Wextra -Werror \
		$(@D)/radio.c $(@D)/sky.c $(TARGET_LDFLAGS) -lar8030_client -pthread -o $(@D)/ar9311-radio
endef

define AR9311_RADIO_INSTALL_TARGET_CMDS
	$(AR9311_RADIO_INSTALL_FACTORY)
	$(AR9311_RADIO_INSTALL_CALIBRATION)
	$(INSTALL) -D -m 0755 $(@D)/ar9311-radio $(TARGET_DIR)/usr/bin/ar9311-radio
	$(INSTALL) -D -m 0755 $(@D)/S44ar9311-radio $(TARGET_DIR)/etc/init.d/S44ar9311-radio
endef

$(eval $(kernel-module))
$(eval $(generic-package))
