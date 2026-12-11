################################################################################
#
# p1-air-camera-firmware
#
################################################################################

P1_AIR_CAMERA_FIRMWARE_VERSION = 1
P1_AIR_CAMERA_FIRMWARE_SOURCE =
P1_AIR_CAMERA_FIRMWARE_LICENSE = PROPRIETARY
P1_AIR_CAMERA_FIRMWARE_REDISTRIBUTE = NO
P1_AIR_CAMERA_FIRMWARE_DEPENDENCIES = p1-air-vendor host-squashfs

# The ISP tuning: stock 2.1.2's (another SC231AI tuning, which looks better
# than 1.0.44's), from the AIO's 2.1.2 runtime or the P1 Air's (the same
# file in both), else the P1 Air 1.0.44's.
ifeq ($(BR2_PACKAGE_P1_AIO_VENDOR),y)
P1_AIR_CAMERA_FIRMWARE_DEPENDENCIES += p1-aio-vendor
P1_AIR_CAMERA_FIRMWARE_TUNING_ROOT = $(P1_AIO_VENDOR_DIR)/stock/root.squashfs
P1_AIR_CAMERA_FIRMWARE_SUMS = files-2.1.2.sha256
else ifeq ($(BR2_PACKAGE_P1_AIR_212_VENDOR),y)
P1_AIR_CAMERA_FIRMWARE_DEPENDENCIES += p1-air-212-vendor
P1_AIR_CAMERA_FIRMWARE_TUNING_ROOT = $(P1_AIR_212_VENDOR_DIR)/stock/root.squashfs
P1_AIR_CAMERA_FIRMWARE_SUMS = files-2.1.2.sha256
else
P1_AIR_CAMERA_FIRMWARE_TUNING_ROOT = $(P1_AIR_VENDOR_DIR)/stock/root.squashfs
P1_AIR_CAMERA_FIRMWARE_SUMS = files.sha256
endif

# Check extracted contents as well as the enclosing vendor release hash.
define P1_AIR_CAMERA_FIRMWARE_BUILD_CMDS
	$(HOST_DIR)/bin/unsquashfs -cat \
		$(P1_AIR_CAMERA_FIRMWARE_TUNING_ROOT) \
		usr/usrdata/tunning/sc231_tuning_preview_fpv.bin > $(@D)/sc231-tuning-preview-fpv.bin
	$(HOST_DIR)/bin/unsquashfs -cat \
		$(P1_AIR_CAMERA_FIRMWARE_TUNING_ROOT) \
		usr/usrdata/tunning/nt99235_tuning_preview_fpv.bin > $(@D)/nt99235-tuning-preview-fpv.bin
	$(HOST_DIR)/bin/unsquashfs -cat \
		$(P1_AIR_VENDOR_DIR)/stock/root.squashfs \
		usr/bin/chagall_lowmem.bin.gz > $(@D)/chagall-lowmem.bin.gz
	$(ZCAT) $(@D)/chagall-lowmem.bin.gz > $(@D)/chagall-lowmem.bin
	cd $(@D) && sha256sum -c $(P1_AIR_CAMERA_FIRMWARE_PKGDIR)/$(P1_AIR_CAMERA_FIRMWARE_SUMS)
endef

define P1_AIR_CAMERA_FIRMWARE_INSTALL_TARGET_CMDS
	cd $(@D) && sha256sum -c $(P1_AIR_CAMERA_FIRMWARE_PKGDIR)/$(P1_AIR_CAMERA_FIRMWARE_SUMS)
	$(INSTALL) -D -m 0644 $(@D)/sc231-tuning-preview-fpv.bin \
		$(TARGET_DIR)/lib/firmware/artosyn/sc231-tuning-preview-fpv.bin
	$(INSTALL) -D -m 0644 $(@D)/nt99235-tuning-preview-fpv.bin \
		$(TARGET_DIR)/lib/firmware/artosyn/nt99235-tuning-preview-fpv.bin
	# The ISP and CVISP load this name (device tree); ar9311-camera-load
	# points it at the probed sensor's tuning, the SC231AI's until then.
	ln -sf sc231-tuning-preview-fpv.bin \
		$(TARGET_DIR)/lib/firmware/artosyn/p1-air-camera-tuning.bin
	$(INSTALL) -D -m 0644 $(@D)/chagall-lowmem.bin \
		$(TARGET_DIR)/lib/firmware/artosyn/p1-chagall-lowmem.bin
endef

$(eval $(generic-package))
