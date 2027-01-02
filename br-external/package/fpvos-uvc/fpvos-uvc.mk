################################################################################
#
# fpvos-uvc  (DVR > USB Video: kestrel-gnd's pictures as a USB camera)
#
################################################################################

FPVOS_UVC_VERSION = 1
FPVOS_UVC_SITE = $(BR2_EXTERNAL_FPVOS_PATH)/package/fpvos-uvc/src
FPVOS_UVC_SITE_METHOD = local
FPVOS_UVC_LICENSE = GPL-3.0-or-later
# No licence file in src/: the SPDX header is its licence statement.
FPVOS_UVC_LICENSE_FILES = fpvos-uvc.c

define FPVOS_UVC_BUILD_CMDS
	$(TARGET_CC) $(TARGET_CFLAGS) -Wall -Wextra $(TARGET_LDFLAGS) \
		-o $(@D)/fpvos-uvc $(@D)/fpvos-uvc.c
endef

define FPVOS_UVC_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0755 $(@D)/fpvos-uvc $(TARGET_DIR)/usr/sbin/fpvos-uvc
	$(INSTALL) -D -m 0755 $(@D)/fpvos-usb-video $(TARGET_DIR)/usr/sbin/fpvos-usb-video
endef

$(eval $(generic-package))
