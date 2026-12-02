################################################################################
#
# p1-aio-vendor
#
################################################################################

P1_AIO_VENDOR_VERSION = 2.1.2
P1_AIO_VENDOR_SOURCE = P1_SKY_AIO_v2.1.2_20260817_1c34cf1.img
# No download link yet: the image is taken from the download directory itself
# (see P1_AIO_VENDOR_REQUIRE_CACHED), its hash checked as for any download.
P1_AIO_VENDOR_SITE = $(P1_AIO_VENDOR_DL_DIR)
P1_AIO_VENDOR_SITE_METHOD = file
P1_AIO_VENDOR_LICENSE = PROPRIETARY
P1_AIO_VENDOR_REDISTRIBUTE = NO
P1_AIO_VENDOR_DEPENDENCIES = host-python3 host-lzo host-squashfs
P1_AIO_VENDOR_INSTALL_TARGET = NO
P1_AIO_VENDOR_ADD_TOOLCHAIN_DEPENDENCY = NO

# Without the image in the download directory, say where it goes.
define P1_AIO_VENDOR_REQUIRE_CACHED
	test -f $(P1_AIO_VENDOR_DL_DIR)/$(P1_AIO_VENDOR_SOURCE) || { \
		echo "p1-aio-vendor: put BETAFPV's $(P1_AIO_VENDOR_SOURCE) in $(P1_AIO_VENDOR_DL_DIR)/" >&2; \
		exit 1; }
endef
P1_AIO_VENDOR_PRE_DOWNLOAD_HOOKS += P1_AIO_VENDOR_REQUIRE_CACHED

define P1_AIO_VENDOR_EXTRACT_CMDS
	cp '$(P1_AIO_VENDOR_DL_DIR)/$(P1_AIO_VENDOR_SOURCE)' $(@D)/stock.img
endef

define P1_AIO_VENDOR_BUILD_CMDS
	$(HOST_DIR)/bin/python3 $(P1_AIO_VENDOR_PKGDIR)/extract.py \
		--image $(@D)/stock.img --output $(@D)/stock \
		--liblzo $(HOST_DIR)/lib/liblzo2.so \
		--unsquashfs $(HOST_DIR)/bin/unsquashfs
endef

$(eval $(generic-package))
