################################################################################
#
# draco-lite-air-radio-config
#
################################################################################

DRACO_LITE_AIR_RADIO_CONFIG_VERSION = 1
DRACO_LITE_AIR_RADIO_CONFIG_SOURCE =
DRACO_LITE_AIR_RADIO_CONFIG_LICENSE = PROPRIETARY
DRACO_LITE_AIR_RADIO_CONFIG_REDISTRIBUTE = NO
DRACO_LITE_AIR_RADIO_CONFIG_DEPENDENCIES = draco-lite-air-vendor host-python3 host-squashfs

define DRACO_LITE_AIR_RADIO_CONFIG_BUILD_CMDS
	$(HOST_DIR)/bin/unsquashfs -cat $(DRACO_LITE_AIR_VENDOR_DIR)/stock/root.squashfs \
		usr/usrdata/ar813x/bb_config_air.json > $(@D)/stock.json
	$(HOST_DIR)/bin/python3 $(DRACO_LITE_AIR_RADIO_CONFIG_PKGDIR)/configure.py \
		$(@D)/stock.json $(@D)/base.json
endef

define DRACO_LITE_AIR_RADIO_CONFIG_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0644 $(@D)/base.json $(TARGET_DIR)/usr/share/radio/draco-lite-air.json
	mkdir -p $(TARGET_DIR)/lib/firmware
	ln -sf /run/ar9311-radio/config.json $(TARGET_DIR)/lib/firmware/draco-lite-air-radio.json
endef

$(eval $(generic-package))
