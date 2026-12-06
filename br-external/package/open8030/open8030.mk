################################################################################
#
# open8030
#
################################################################################

# Radio-chip firmware, independent of the Linux host SoC or application.
# Board defconfigs select profile, transport, role and factory-data policy.
OPEN8030_VERSION ?= 5529edd9d4de6dfbe71437d9a40fb8cce4bc4b7c
OPEN8030_SITE ?= https://github.com/mh1412/Open8030.git
OPEN8030_SITE_METHOD = git
OPEN8030_CONFIG ?= $(call qstrip,$(BR2_PACKAGE_OPEN8030_CONFIG))

# A bare profile filename is one of Open8030's own profiles/; a bare config
# filename is the ground config gnd-config.py makes from the stock VRX Pro one
# (vendor/rootfs, from the firmware extractor). Absolute paths name private
# inputs. OPEN8030_PRIVATE_DIR overrides both directories at make time,
# OPEN8030_CONFIG_DIR the config's alone.
OPEN8030_STOCK_GND_CONFIG ?= $(BR2_EXTERNAL_FPVOS_PATH)/../vendor/rootfs/lib/firmware/bb_config_gnd_pro.json
OPEN8030_CONFIG_DIR ?= $(OPEN8030_PRIVATE_DIR)
OPEN8030_PROFILE_SOURCE = $(if $(OPEN8030_PRIVATE_DIR),$(OPEN8030_PRIVATE_DIR)/$(notdir $(OPEN8030_PROFILE)),$(if $(filter /%,$(OPEN8030_PROFILE)),$(OPEN8030_PROFILE),$(OPEN8030_DIR)/profiles/$(OPEN8030_PROFILE)))
OPEN8030_CONFIG_SOURCE = $(if $(OPEN8030_CONFIG_DIR),$(OPEN8030_CONFIG_DIR)/$(notdir $(OPEN8030_CONFIG)),$(if $(filter /%,$(OPEN8030_CONFIG)),$(OPEN8030_CONFIG),$(OPEN8030_DIR)/$(OPEN8030_CONFIG)))
OPEN8030_MAKE_CONFIG = $(if $(BR2_PACKAGE_OPEN8030_ROLE_AP)$(OPEN8030_CONFIG_DIR)$(filter /%,$(OPEN8030_CONFIG)),,y)
OPEN8030_DEPENDENCIES =
ifeq ($(BR2_PACKAGE_OPEN8030_PROFILE_P1_STOCK),y)
OPEN8030_PROFILE = $(BUILD_DIR)/p1-air-vendor-$(P1_AIR_VENDOR_VERSION)/stock/p1-air.c
OPEN8030_DEPENDENCIES += p1-air-vendor
else
OPEN8030_PROFILE = $(call qstrip,$(BR2_PACKAGE_OPEN8030_PROFILE))
endif
OPEN8030_IMAGE = open8030.img
OPEN8030_CFLAGS =
ifeq ($(BR2_PACKAGE_OPEN8030_PINS_BEFORE_FACTORY),y)
OPEN8030_CFLAGS += -DAR_PINS_BEFORE_FACTORY
endif
ifeq ($(BR2_PACKAGE_OPEN8030_EXPLICIT_IO_DOMAINS),y)
OPEN8030_CFLAGS += -DAR_EXPLICIT_IO_DOMAINS
endif
ifeq ($(BR2_PACKAGE_OPEN8030_SDIO_BLOCK_TRAILER),y)
OPEN8030_CFLAGS += -DAR_SDIO_P1_TRAILER
endif

ifeq ($(BR2_PACKAGE_OPEN8030_TRANSPORT_USB),y)
OPEN8030_CFLAGS += -DAR_FORCE_USB
endif
# SDIO retains upstream active-bus detection, matching the existing images.
ifeq ($(BR2_PACKAGE_OPEN8030_ROLE_AP),y)
OPEN8030_CFLAGS += -DAR_ROLE_AP
ifeq ($(BR2_PACKAGE_KESTREL_AIR_AR9311),y)
OPEN8030_DEST = /lib/firmware
else
OPEN8030_DEST = /usrdata/fpv/air/open8030
endif
else
OPEN8030_DEST = /lib/firmware
endif
ifeq ($(BR2_PACKAGE_OPEN8030_FACTORY_OPTIONAL),y)
OPEN8030_CFLAGS += -DAR_FACTORY_OPTIONAL
endif

# Zephyr's kernel and the compiler's runtime are compiled into the image.
OPEN8030_LICENSE = MIT, Apache-2.0 (Zephyr), GPL-3.0+ with GCC runtime exception (libgcc)
OPEN8030_LICENSE_FILES = LICENSE THIRD_PARTY.md
# Firmware for the radio chip: the target's toolchain is not used.
OPEN8030_ADD_TOOLCHAIN_DEPENDENCY = NO
OPEN8030_DEPENDENCIES += \
	host-riscv64-zephyr-elf-toolchain host-zephyr host-zephyr-python \
	host-ninja $(BR2_CMAKE_HOST_DEPENDENCY)

# More ground images from the same source and flags (P1 ground units):
# NAME:PROFILE:CONFIG each, installed as open8030-NAME.img and .json.
OPEN8030_EXTRA_PROFILES = $(call qstrip,$(BR2_PACKAGE_OPEN8030_EXTRA_PROFILES))
OPEN8030_EXTRA = $(word $(2),$(subst :, ,$(1)))

# The --cflags= form accepts flag values starting with -D.
define OPEN8030_IMAGE_CMD
	cd $(@D) && $(HOST_MAKE_ENV) USER_CACHE_DIR=$(@D)/build/cache \
		$(HOST_DIR)/bin/python3 ./open8030 image \
		--profile "$(1)" \
		--output $(2) \
		--cflags="$(OPEN8030_CFLAGS)" \
		--zephyr $(HOST_ZEPHYR_WORKSPACE)/zephyr \
		--toolchain $(HOST_RISCV64_ZEPHYR_ELF_TOOLCHAIN_INSTALL_DIR) \
		--python $(HOST_DIR)/bin/python3 \
		--build-dir $(3)
endef

define OPEN8030_BUILD_EXTRA
	test -f "$(@D)/profiles/$(call OPEN8030_EXTRA,$(1),2)" && test -f "$(call OPEN8030_EXTRA,$(1),3)" || \
		{ echo "Missing Open8030 extra profile or config: $(1)" >&2; exit 1; }
	$(call OPEN8030_IMAGE_CMD,$(@D)/profiles/$(call OPEN8030_EXTRA,$(1),2),$(@D)/open8030-$(call OPEN8030_EXTRA,$(1),1).img,$(@D)/build-$(call OPEN8030_EXTRA,$(1),1))
endef

define OPEN8030_INSTALL_EXTRA
	$(INSTALL) -D -m 0644 $(@D)/open8030-$(call OPEN8030_EXTRA,$(1),1).img $(TARGET_DIR)$(OPEN8030_DEST)/open8030-$(call OPEN8030_EXTRA,$(1),1).img
	$(HOST_DIR)/bin/python3 $(OPEN8030_PKGDIR)/link-profiles.py "$(call OPEN8030_EXTRA,$(1),3)" $(TARGET_DIR)$(OPEN8030_DEST)/open8030-$(call OPEN8030_EXTRA,$(1),1).json
endef

define OPEN8030_BUILD_CMDS
	test -n "$(OPEN8030_PROFILE)" && test -f "$(OPEN8030_PROFILE_SOURCE)" || \
		{ echo "Missing Open8030 profile: $(OPEN8030_PROFILE_SOURCE); set BR2_PACKAGE_OPEN8030_PROFILE or OPEN8030_PRIVATE_DIR" >&2; exit 1; }
	$(if $(OPEN8030_MAKE_CONFIG),\
		$(HOST_DIR)/bin/python3 $(OPEN8030_PKGDIR)/gnd-config.py \
			"$(OPEN8030_STOCK_GND_CONFIG)" "$(OPEN8030_CONFIG_SOURCE)")
	$(if $(BR2_PACKAGE_OPEN8030_ROLE_AP),,test -f "$(OPEN8030_CONFIG_SOURCE)" || \
		{ echo "Missing Open8030 radio config: $(OPEN8030_CONFIG_SOURCE); set BR2_PACKAGE_OPEN8030_CONFIG or OPEN8030_CONFIG_DIR" >&2; exit 1; })
	$(call OPEN8030_IMAGE_CMD,$(OPEN8030_PROFILE_SOURCE),$(@D)/$(OPEN8030_IMAGE),$(@D)/build)
	$(foreach e,$(OPEN8030_EXTRA_PROFILES),$(call OPEN8030_BUILD_EXTRA,$(e))$(sep))
endef

OPEN8030_VERSION_TEXT = $(if $(OPEN8030_OVERRIDE_SRCDIR),$(shell git -C $(OPEN8030_OVERRIDE_SRCDIR) describe --always --dirty 2>/dev/null),$(OPEN8030_VERSION))

# All loaders use the same basename. Preserve the published firmware paths
# for existing applications (Kestrel probes the old USB name directly).
ifeq ($(BR2_PACKAGE_OPEN8030_ROLE_AP),y)
define OPEN8030_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0644 $(@D)/$(OPEN8030_IMAGE) $(TARGET_DIR)$(OPEN8030_DEST)/$(OPEN8030_IMAGE)
	ln -sf $(OPEN8030_IMAGE) $(TARGET_DIR)$(OPEN8030_DEST)/open8030-ap.img
	echo "$(OPEN8030_VERSION_TEXT)" > $(TARGET_DIR)$(OPEN8030_DEST)/version
	$(if $(BR2_PACKAGE_OPEN8030_AIR_DEFAULT),touch,rm -f) $(TARGET_DIR)$(OPEN8030_DEST)/always
endef
else
define OPEN8030_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0644 $(@D)/$(OPEN8030_IMAGE) $(TARGET_DIR)$(OPEN8030_DEST)/$(OPEN8030_IMAGE)
	$(INSTALL) -D -m 0644 "$(OPEN8030_CONFIG_SOURCE)" $(TARGET_DIR)$(OPEN8030_DEST)/open8030.json
	# RADIO > Link Profile: the three profiles in the config, switched live.
	$(HOST_DIR)/bin/python3 $(OPEN8030_PKGDIR)/link-profiles.py "$(OPEN8030_CONFIG_SOURCE)" $(TARGET_DIR)$(OPEN8030_DEST)/open8030.json
	ln -sf open8030.json $(TARGET_DIR)$(OPEN8030_DEST)/bb_config_gnd_open8030.json
	$(if $(BR2_PACKAGE_OPEN8030_TRANSPORT_USB),ln -sf $(OPEN8030_IMAGE),rm -f) $(TARGET_DIR)$(OPEN8030_DEST)/open8030-vrxpro-usb.img
	echo "$(OPEN8030_VERSION_TEXT)" > $(TARGET_DIR)$(OPEN8030_DEST)/open8030.version
	$(foreach e,$(OPEN8030_EXTRA_PROFILES),$(call OPEN8030_INSTALL_EXTRA,$(e))$(sep))
endef
endif

$(eval $(generic-package))
