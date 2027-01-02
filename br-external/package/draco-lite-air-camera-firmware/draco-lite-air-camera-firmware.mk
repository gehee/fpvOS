################################################################################
#
# draco-lite-air-camera-firmware
#
################################################################################

DRACO_LITE_AIR_CAMERA_FIRMWARE_VERSION = 1
DRACO_LITE_AIR_CAMERA_FIRMWARE_SOURCE =
DRACO_LITE_AIR_CAMERA_FIRMWARE_LICENSE = PROPRIETARY
DRACO_LITE_AIR_CAMERA_FIRMWARE_REDISTRIBUTE = NO
DRACO_LITE_AIR_CAMERA_FIRMWARE_DEPENDENCIES = draco-lite-air-vendor host-squashfs

# Check extracted contents as well as the enclosing vendor release hash.
define DRACO_LITE_AIR_CAMERA_FIRMWARE_BUILD_CMDS
	$(HOST_DIR)/bin/unsquashfs -cat \
		$(DRACO_LITE_AIR_VENDOR_DIR)/stock/root.squashfs \
		usr/usrdata/tunning/sc231_tuning_preview_fpv.bin > $(@D)/sc231-tuning-preview-fpv.bin
	$(HOST_DIR)/bin/unsquashfs -cat \
		$(DRACO_LITE_AIR_VENDOR_DIR)/stock/root.squashfs \
		usr/usrdata/tunning/sc231_tuning_preview_fpv_night.bin > $(@D)/sc231-tuning-preview-fpv-night.bin
	$(HOST_DIR)/bin/unsquashfs -cat \
		$(DRACO_LITE_AIR_VENDOR_DIR)/stock/root.squashfs \
		usr/usrdata/tunning/sc231_tuning_preview_fpv_race.bin > $(@D)/sc231-tuning-preview-fpv-race.bin
	$(HOST_DIR)/bin/unsquashfs -cat \
		$(DRACO_LITE_AIR_VENDOR_DIR)/stock/root.squashfs \
		usr/usrdata/tunning/nt99235_tuning_preview_fpv.bin > $(@D)/nt99235-tuning-preview-fpv.bin
	$(HOST_DIR)/bin/unsquashfs -cat \
		$(DRACO_LITE_AIR_VENDOR_DIR)/stock/root.squashfs \
		usr/usrdata/tunning/os04j10_tuning_preview_artosyn.bin > $(@D)/os04j10-tuning-preview-artosyn.bin
	$(HOST_DIR)/bin/unsquashfs -cat \
		$(DRACO_LITE_AIR_VENDOR_DIR)/stock/root.squashfs \
		usr/usrdata/tunning/os04j10_tuning_preview_night.bin > $(@D)/os04j10-tuning-preview-night.bin
	$(HOST_DIR)/bin/unsquashfs -cat \
		$(DRACO_LITE_AIR_VENDOR_DIR)/stock/root.squashfs \
		usr/usrdata/tunning/os04j10_tuning_preview_race.bin > $(@D)/os04j10-tuning-preview-race.bin
	$(HOST_DIR)/bin/unsquashfs -cat \
		$(DRACO_LITE_AIR_VENDOR_DIR)/stock/root.squashfs \
		usr/bin/chagall_lowmem.bin.gz > $(@D)/chagall-lowmem.bin.gz
	$(ZCAT) $(@D)/chagall-lowmem.bin.gz > $(@D)/chagall-lowmem.bin
	cd $(@D) && sha256sum -c $(DRACO_LITE_AIR_CAMERA_FIRMWARE_PKGDIR)/files.sha256
endef

define DRACO_LITE_AIR_CAMERA_FIRMWARE_INSTALL_TARGET_CMDS
	cd $(@D) && sha256sum -c $(DRACO_LITE_AIR_CAMERA_FIRMWARE_PKGDIR)/files.sha256
	$(INSTALL) -D -m 0644 $(@D)/sc231-tuning-preview-fpv.bin \
		$(TARGET_DIR)/lib/firmware/artosyn/sc231-tuning-preview-fpv.bin
	$(INSTALL) -D -m 0644 $(@D)/sc231-tuning-preview-fpv-night.bin \
		$(TARGET_DIR)/lib/firmware/artosyn/sc231-tuning-preview-fpv-night.bin
	$(INSTALL) -D -m 0644 $(@D)/sc231-tuning-preview-fpv-race.bin \
		$(TARGET_DIR)/lib/firmware/artosyn/sc231-tuning-preview-fpv-race.bin
	$(INSTALL) -D -m 0644 $(@D)/nt99235-tuning-preview-fpv.bin \
		$(TARGET_DIR)/lib/firmware/artosyn/nt99235-tuning-preview-fpv.bin
	$(INSTALL) -D -m 0644 $(@D)/os04j10-tuning-preview-artosyn.bin \
		$(TARGET_DIR)/lib/firmware/artosyn/os04j10-tuning-preview-artosyn.bin
	$(INSTALL) -D -m 0644 $(@D)/os04j10-tuning-preview-night.bin \
		$(TARGET_DIR)/lib/firmware/artosyn/os04j10-tuning-preview-night.bin
	$(INSTALL) -D -m 0644 $(@D)/os04j10-tuning-preview-race.bin \
		$(TARGET_DIR)/lib/firmware/artosyn/os04j10-tuning-preview-race.bin
	# Bench-verified AE patch to the installed race bin (2026-12-22): damping
	# 50->32 at 0xba5fc and tolerance 2->5 at 0xba600. Race's stock tolerance
	# of 2 luma is below its own measurement noise (+/-2.3), which limit-cycles
	# the AE at ~15 Hz in steady light; at 5/32 it settles in +/-1-luma steps
	# and the dark-area static stays down. The patched file is sha256
	# 6f2f88320c84ccaabf121bb03a00950ed006da1fb1c5fc844102bdcb7bce62ec; the
	# stock hashes above still verify the extraction, and the writes are
	# idempotent if this runs twice.
	printf '\040' | dd of=$(TARGET_DIR)/lib/firmware/artosyn/os04j10-tuning-preview-race.bin \
		bs=1 seek=$$((0xba5fc)) conv=notrunc status=none
	printf '\005' | dd of=$(TARGET_DIR)/lib/firmware/artosyn/os04j10-tuning-preview-race.bin \
		bs=1 seek=$$((0xba600)) conv=notrunc status=none
	# The ISP and CVISP load this name (device tree); ar9311-camera-load
	# points it at the probed sensor's tuning, the SC231AI's until then.
	ln -sf sc231-tuning-preview-fpv.bin \
		$(TARGET_DIR)/lib/firmware/artosyn/draco-lite-air-camera-tuning.bin
	$(INSTALL) -D -m 0644 $(@D)/chagall-lowmem.bin \
		$(TARGET_DIR)/lib/firmware/artosyn/draco-chagall-lowmem.bin
endef

$(eval $(generic-package))
