################################################################################
#
# fpvos-update
#
################################################################################

FPVOS_UPDATE_VERSION = 1
FPVOS_UPDATE_SITE = $(BR2_EXTERNAL_FPVOS_PATH)/package/fpvos-update
FPVOS_UPDATE_SITE_METHOD = local
FPVOS_UPDATE_LICENSE = GPL-2.0-or-later
FPVOS_UPDATE_LICENSE_FILES = src/COPYING
FPVOS_UPDATE_DEPENDENCIES = busybox
FPVOS_UPDATE_INSTALL_IMAGES = YES

ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_ASCENT_VRX),y)
FPVOS_UPDATE_BOARD = ascent-vrx
endif
ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_ASCENT_F401),y)
FPVOS_UPDATE_BOARD = ascent-f401
endif
ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_P1_AIR),y)
FPVOS_UPDATE_BOARD = p1-air
FPVOS_UPDATE_DEPENDENCIES += host-dtc
endif
ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_DRACO_AIR),y)
FPVOS_UPDATE_BOARD = draco-air
FPVOS_UPDATE_DEPENDENCIES += host-dtc
endif
ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_DRACO_LITE_AIR),y)
FPVOS_UPDATE_BOARD = draco-lite-air
FPVOS_UPDATE_DEPENDENCIES += host-dtc
endif
ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_P1_AIO),y)
FPVOS_UPDATE_BOARD = p1-aio
FPVOS_UPDATE_DEPENDENCIES += host-dtc
endif
ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_P1_GOGGLE),y)
FPVOS_UPDATE_BOARD = p1-goggle
FPVOS_UPDATE_DEPENDENCIES += host-dtc
endif
ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_P1_GND),y)
FPVOS_UPDATE_BOARD = p1-gnd
FPVOS_UPDATE_DEPENDENCIES += host-dtc
endif
ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_SKYZONE_STEADYDIGITAL),y)
FPVOS_UPDATE_BOARD = skyzone-steadydigital
FPVOS_UPDATE_DEPENDENCIES += host-dtc
endif
ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_ASCENT_LITE),y)
FPVOS_UPDATE_BOARD = ascent-lite
endif
ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_ASCENT_GT_PRO),y)
FPVOS_UPDATE_BOARD = ascent-gt-pro
endif
ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_ASCENT_VRX_PRO),y)
FPVOS_UPDATE_BOARD = ascent-vrx-pro
FPVOS_UPDATE_SERIAL = y
endif

ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_DRACO),y)
FPVOS_UPDATE_BOARD = draco
FPVOS_UPDATE_DEPENDENCIES += host-dtc
endif

# A NAND board: its profile, NAND tool, image checks and an embedded bootstrap
# for the stock runtime. The serial backend (backends/serial/backend.mk) sets
# these for boards updated another way.
FPVOS_UPDATE_PROFILE = $(@D)/backends/$(FPVOS_UPDATE_BOARD)/profile.json
FPVOS_UPDATE_BOARD_SRCS = $(@D)/src/bootstrap-common.c $(@D)/backends/$(FPVOS_UPDATE_BOARD)/bootstrap.c \
	$(@D)/bootstrap-resources.c $(@D)/nand.o $(@D)/backends/$(FPVOS_UPDATE_BOARD)/images.c
define FPVOS_UPDATE_EMBED_CMDS
	$(BR2_EXTERNAL_FPVOS_PATH)/../scripts/fpvos-version > $(@D)/bootstrap-fpvos-version
	python3 $(FPVOS_UPDATE_SITE)/embed-bootstrap.py $(TARGET_DIR)/bin/busybox \
		$(@D)/backends/$(FPVOS_UPDATE_BOARD) $(@D)/bootstrap-resources.c $(@D)/bootstrap-fpvos-version
endef
define FPVOS_UPDATE_INSTALL_BOOTSTRAP_CMDS
	$(INSTALL) -D -m 0755 $(FPVOS_UPDATE_SITE)/backends/$(FPVOS_UPDATE_BOARD)/bootstrap.sh \
		$(BINARIES_DIR)/fpvos-$(FPVOS_UPDATE_BOARD)-bootstrap.sh
	$(FPVOS_UPDATE_PACK_BOOTSTRAP_CMDS)
endef
# The boards whose launcher also takes the installer packed (it unpacks it in
# RAM). As stock's busybox 1.25 reads it: CRC32, and a dictionary that small
# since xz -d takes that much memory.
ifneq ($(filter skyzone-steadydigital draco draco-lite-air,$(FPVOS_UPDATE_BOARD)),)
define FPVOS_UPDATE_PACK_BOOTSTRAP_CMDS
	xz -c --check=crc32 --lzma2=preset=9e,dict=2MiB $(@D)/fpvos-update \
		> $(BINARIES_DIR)/fpvos-update-$(FPVOS_UPDATE_BOARD).xz
endef
endif

define FPVOS_UPDATE_BUILD_CMDS
	python3 $(@D)/generate-profile.py $(FPVOS_UPDATE_PROFILE) $(@D)/profile.c
	$(TARGET_CC) $(TARGET_CFLAGS) -Wall -Wextra -Werror -I$(@D)/src \
		-Dmain=fpvos_receiver_main -c $(@D)/src/receiver.c -o $(@D)/receiver.o
	$(TARGET_CC) $(TARGET_CFLAGS) -Wall -Wextra -Werror -I$(@D)/src \
		-Dmain=fpvos_verify_main -c $(@D)/src/verify.c -o $(@D)/verify.o
	$(FPVOS_UPDATE_BUILD_BACKEND_CMDS)
	$(FPVOS_UPDATE_EMBED_CMDS)
	$(TARGET_CC) $(TARGET_CFLAGS) -Wall -Wextra -Werror -I$(@D)/src \
		$(@D)/src/main.c $(@D)/receiver.o $(@D)/verify.o $(@D)/profile.c \
		$(FPVOS_UPDATE_BOARD_SRCS) \
		$(FPVOS_UPDATE_BACKEND_LINK) $(TARGET_LDFLAGS) -static -o $(@D)/fpvos-update
	$(TARGET_STRIP) --remove-section=.comment --remove-section=.note $(@D)/fpvos-update
endef

define FPVOS_UPDATE_INSTALL_TARGET_CMDS
	$(FPVOS_UPDATE_INSTALL_BACKEND_CMDS)
	$(INSTALL) -D -m 0755 $(@D)/src/run-receiver $(TARGET_DIR)/usr/sbin/fpvos-update-service
	$(INSTALL) -D -m 0755 $(@D)/fpvos-update $(TARGET_DIR)/usr/sbin/fpvos-update
	$(INSTALL) -D -m 0755 $(@D)/src/fpvos-diag $(TARGET_DIR)/usr/sbin/fpvos-diag
	ln -sf fpvos-update $(TARGET_DIR)/usr/sbin/fpvos-update-receiver
	ln -sf ../sbin/fpvos-update $(TARGET_DIR)/usr/libexec/fpvos-update-verify
endef

define FPVOS_UPDATE_INSTALL_IMAGES_CMDS
	$(INSTALL) -D -m 0755 $(@D)/fpvos-update $(BINARIES_DIR)/fpvos-update-$(FPVOS_UPDATE_BOARD)
	$(FPVOS_UPDATE_INSTALL_BOOTSTRAP_CMDS)
	# Remove artifacts under the names older versions of this package used.
	rm -f $(BINARIES_DIR)/fpvos-ar9311-bootstrap.tar $(BINARIES_DIR)/fpvos-ar9311-bootstrap.sh \
		$(BINARIES_DIR)/fpvos-update-ar9311 $(BINARIES_DIR)/fpvos-ar9311.fwu
endef

$(eval $(generic-package))

# Include backend command hooks after generic-package: Buildroot derives the
# package name from the last parsed makefile's directory.
ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_ASCENT_VRX),y)
include $(FPVOS_UPDATE_SITE)/backends/ascent-vrx/backend.mk
endif

ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_ASCENT_F401),y)
include $(FPVOS_UPDATE_SITE)/backends/ascent-f401/backend.mk
endif

ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_P1_AIR),y)
include $(FPVOS_UPDATE_SITE)/backends/p1-air/backend.mk
endif
ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_DRACO_AIR),y)
include $(FPVOS_UPDATE_SITE)/backends/draco-air/backend.mk
include $(FPVOS_UPDATE_SITE)/backends/draco-lite-air/backend.mk
endif
ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_DRACO_LITE_AIR),y)
include $(FPVOS_UPDATE_SITE)/backends/draco-lite-air/backend.mk
endif

ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_SKYZONE_STEADYDIGITAL),y)
include $(FPVOS_UPDATE_SITE)/backends/skyzone-steadydigital/backend.mk
endif

ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_ASCENT_LITE),y)
include $(FPVOS_UPDATE_SITE)/backends/ascent-lite/backend.mk
endif

ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_ASCENT_GT_PRO),y)
include $(FPVOS_UPDATE_SITE)/backends/ascent-gt-pro/backend.mk
endif

ifeq ($(FPVOS_UPDATE_SERIAL),y)
include $(FPVOS_UPDATE_SITE)/backends/serial/backend.mk
FPVOS_UPDATE_EMBED_CMDS =
FPVOS_UPDATE_INSTALL_BOOTSTRAP_CMDS =
endif

ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_P1_GOGGLE),y)
include $(FPVOS_UPDATE_SITE)/backends/p1-goggle/backend.mk
endif

ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_P1_AIO),y)
include $(FPVOS_UPDATE_SITE)/backends/p1-aio/backend.mk
FPVOS_UPDATE_EMBED_CMDS =
FPVOS_UPDATE_INSTALL_BOOTSTRAP_CMDS =
endif

ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_P1_GND),y)
include $(FPVOS_UPDATE_SITE)/backends/p1-gnd/backend.mk
endif

ifeq ($(BR2_PACKAGE_FPVOS_UPDATE_DRACO),y)
include $(FPVOS_UPDATE_SITE)/backends/draco/backend.mk
endif
