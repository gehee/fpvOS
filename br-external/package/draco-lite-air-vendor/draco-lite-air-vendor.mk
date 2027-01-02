################################################################################
#
# draco-lite-air-vendor
#
################################################################################

DRACO_LITE_AIR_VENDOR_VERSION = 2.0.0
DRACO_LITE_AIR_VENDOR_SOURCE = A1_SKY_DRACO_LITE_PLUS_V2.0.0_2002.img
DRACO_LITE_AIR_VENDOR_DIR = $(BUILD_DIR)/draco-lite-air-vendor-$(DRACO_LITE_AIR_VENDOR_VERSION)
# The image is taken from the download directory itself (see
# DRACO_LITE_AIR_VENDOR_REQUIRE_CACHED), its hash checked as for any download.
# HGLRC's copy of the stock firmware:
# https://drive.google.com/drive/folders/1H1mFBPa1LaOkBsgq4IsXH-ZjVdjbgimj
# (the file A1_SKY_DRACO_LITE_PLUS_V2.0.0_2002.img).
DRACO_LITE_AIR_VENDOR_SITE = $(DRACO_LITE_AIR_VENDOR_DL_DIR)
DRACO_LITE_AIR_VENDOR_SITE_METHOD = file
DRACO_LITE_AIR_VENDOR_LICENSE = PROPRIETARY
DRACO_LITE_AIR_VENDOR_REDISTRIBUTE = NO
DRACO_LITE_AIR_VENDOR_DEPENDENCIES = host-python3 host-lzo host-squashfs
DRACO_LITE_AIR_VENDOR_INSTALL_IMAGES = YES
DRACO_LITE_AIR_VENDOR_ADD_TOOLCHAIN_DEPENDENCY = NO

# Without the image in the download directory, say where it goes.
define DRACO_LITE_AIR_VENDOR_REQUIRE_CACHED
	test -f $(DRACO_LITE_AIR_VENDOR_DL_DIR)/$(DRACO_LITE_AIR_VENDOR_SOURCE) || { \
		echo "draco-lite-air-vendor: put HGLRC's $(DRACO_LITE_AIR_VENDOR_SOURCE) in $(DRACO_LITE_AIR_VENDOR_DL_DIR)/" >&2; \
		exit 1; }
endef
DRACO_LITE_AIR_VENDOR_PRE_DOWNLOAD_HOOKS += DRACO_LITE_AIR_VENDOR_REQUIRE_CACHED

define DRACO_LITE_AIR_VENDOR_EXTRACT_CMDS
	cp '$(DRACO_LITE_AIR_VENDOR_DL_DIR)/$(DRACO_LITE_AIR_VENDOR_SOURCE)' $(@D)/stock.img
endef

define DRACO_LITE_AIR_VENDOR_BUILD_CMDS
	$(HOST_DIR)/bin/python3 $(DRACO_LITE_AIR_VENDOR_PKGDIR)/extract.py \
		--image $(@D)/stock.img --output $(@D)/stock \
		--liblzo $(HOST_DIR)/lib/liblzo2.so \
		--unsquashfs $(HOST_DIR)/bin/unsquashfs
endef

# Only the manifest goes to the images directory. REDISTRIBUTE = NO keeps the
# vendor files out of legal-info, not out of images/, which gets published:
# the stock root filesystem stays in this package's build directory, where
# the packages that extract from it read it.
define DRACO_LITE_AIR_VENDOR_INSTALL_IMAGES_CMDS
	mkdir -p $(BINARIES_DIR)/draco-lite-air-stock
	cp $(@D)/stock/*.json $(BINARIES_DIR)/draco-lite-air-stock/
endef

$(eval $(generic-package))
