include $(sort $(wildcard $(BR2_EXTERNAL_FPVOS_PATH)/package/*/*.mk))

# Mesa for Panfrost, without LLVM. Buildroot's recipe enables LLVM (and, via
# the shader precompiler, OpenCL with Clang and libclc) whenever Panfrost is
# selected, but Panfrost's compiler is Mesa's own, and the OpenCL-C shaders are
# compiled on the build host by host-mesa3d (-Dmesa-clc=system). Built this
# way libgallium does not link libLLVM, so post-build.sh can drop the ~220 MB
# of LLVM, Clang, libclc and SPIR-V tools Buildroot installs into the target.
ifeq ($(BR2_PACKAGE_MESA3D_GALLIUM_DRIVER_PANFROST),y)
MESA3D_CONF_OPTS += -Dllvm=disabled
endif

# The kernel against its board's linux.hash (board/ascent-vrx-pro for the goggle,
# board/ascent-lite for the air unit, common/ar9311 for Gnd485: the folder
# of the first kernel config fragment): its tarball, and its licence files for legal-info. Buildroot's own
# linux.hash only knows upstream's licence files, which Rockchip's tree does not
# match (legal-info fails), and Buildroot skips the tarball's check for any
# kernel but its own latest. A pin moved without a new hash fails the download.
ifeq ($(BR2_LINUX_KERNEL_CUSTOM_TARBALL),y)
LINUX_HASH_FILES = $(dir $(firstword $(call qstrip,$(BR2_LINUX_KERNEL_CONFIG_FRAGMENT_FILES))))linux.hash
BR_NO_CHECK_HASH_FOR := $(filter-out $(LINUX_SOURCE),$(BR_NO_CHECK_HASH_FOR))
# Headers built from the same tarball (the air unit's Buildroot toolchain) are
# the same file, so they are checked against the same hash file.
ifeq ($(BR2_KERNEL_HEADERS_AS_KERNEL),y)
LINUX_HEADERS_HASH_FILES = $(LINUX_HASH_FILES)
endif
endif

# The Gnd485 partition parser also needs its layout when recovery is disabled
# for a RAM-only build. This is board policy, not a shared AR9311 flash map.
ifeq ($(BR2_FPVOS_BOARD_ASCENT_VRX),y)
define ASCENT_VRX_LAYOUT_KERNEL_HEADER
	$(INSTALL) -m 0644 $(BR2_EXTERNAL_FPVOS_PATH)/package/fpvos-update/backends/ascent-vrx/layout.h $(LINUX_DIR)/drivers/mtd/parsers/fpvos_ar9311_layout.h
	$(INSTALL) -m 0644 $(BR2_EXTERNAL_FPVOS_PATH)/package/fpvos-update/src/fpvos-bytes.h $(LINUX_DIR)/drivers/mtd/parsers/fpvos-bytes.h
	$(INSTALL) -m 0644 $(BR2_EXTERNAL_FPVOS_PATH)/package/fpvos-update/src/ar9311-gpt.h $(LINUX_DIR)/drivers/mtd/parsers/ar9311-gpt.h
endef
LINUX_PRE_BUILD_HOOKS += ASCENT_VRX_LAYOUT_KERNEL_HEADER
endif

# CX10 (board 401) uses the same bank-aware partition parser (ascent-vrx
# linux-patches/0009, referenced from ascentf401_defconfig) and the same
# GPT layout; install its own backend layout header for the kernel parser.
ifeq ($(BR2_FPVOS_BOARD_ASCENT_F401),y)
define ASCENT_F401_LAYOUT_KERNEL_HEADER
	$(INSTALL) -m 0644 $(BR2_EXTERNAL_FPVOS_PATH)/package/fpvos-update/backends/ascent-f401/layout.h $(LINUX_DIR)/drivers/mtd/parsers/fpvos_ar9311_layout.h
	$(INSTALL) -m 0644 $(BR2_EXTERNAL_FPVOS_PATH)/package/fpvos-update/src/fpvos-bytes.h $(LINUX_DIR)/drivers/mtd/parsers/fpvos-bytes.h
	$(INSTALL) -m 0644 $(BR2_EXTERNAL_FPVOS_PATH)/package/fpvos-update/src/ar9311-gpt.h $(LINUX_DIR)/drivers/mtd/parsers/ar9311-gpt.h
endef
LINUX_PRE_BUILD_HOOKS += ASCENT_F401_LAYOUT_KERNEL_HEADER
endif

# The NAND kernel contains an independent recovery root, not the final rootfs
# (which includes match-built kernel modules and is packaged afterwards).
ifeq ($(BR2_PACKAGE_FPVOS_RECOVERY),y)
LINUX_DEPENDENCIES += fpvos-recovery
# linux.mk has already instantiated its generic package by this point.
$(LINUX_DIR)/.stamp_configured: $(FPVOS_RECOVERY_DIR)/.stamp_target_installed
define FPVOS_RECOVERY_KERNEL_CONFIG
	$(call KCONFIG_SET_OPT,CONFIG_INITRAMFS_SOURCE,"$(FPVOS_RECOVERY_DIR)/root $(FPVOS_RECOVERY_DIR)/nodes.list")
	$(call KCONFIG_SET_OPT,CONFIG_INITRAMFS_ROOT_UID,$(shell id -u))
	$(call KCONFIG_SET_OPT,CONFIG_INITRAMFS_ROOT_GID,$(shell id -g))
	$(call KCONFIG_ENABLE_OPT,CONFIG_INITRAMFS_COMPRESSION_GZIP)
endef
LINUX_KCONFIG_FIXUP_CMDS += $(FPVOS_RECOVERY_KERNEL_CONFIG)
# The recovery root is a copy of the image's updater, shell and SSH server and
# carries the fpvOS version, so it is built again when any of them is, or when
# the version moves (a commit, a tag, a change in the tree) - and the kernel
# after it, by the rule above. Buildroot orders packages but rebuilds nothing
# for a dependency built again: without this, an incremental build kept the
# first build's recovery root in the kernel - the updater that installs and
# boots every bundle, older than the image around it.
FPVOS_RECOVERY_VERSION_STAMP = $(BUILD_DIR)/.fpvos-recovery-version
.PHONY: fpvos-recovery-version-check
fpvos-recovery-version-check:
# Rewritten only when the version is another: a build that changes nothing
# leaves the recovery root and the kernel alone.
$(FPVOS_RECOVERY_VERSION_STAMP): fpvos-recovery-version-check
	@mkdir -p $(@D) && v=$$($(BR2_EXTERNAL_FPVOS_PATH)/../scripts/fpvos-version) && \
		{ [ "$$(cat $@ 2>/dev/null)" = "$$v" ] || echo "$$v" > $@; }
$(FPVOS_RECOVERY_DIR)/.stamp_built: $(FPVOS_RECOVERY_VERSION_STAMP) \
	$(FPVOS_UPDATE_DIR)/.stamp_target_installed $(BUSYBOX_DIR)/.stamp_target_installed \
	$(DROPBEAR_DIR)/.stamp_target_installed
endif

# Every image names its fpvOS version the same way (scripts/fpvos-version):
# /etc/fpvos-version, which fpvos-update reports to the Flasher. Written at
# every build, so it never lags behind the tree it was built from.
define FPVOS_VERSION_FILE
	$(BR2_EXTERNAL_FPVOS_PATH)/../scripts/fpvos-version > $(TARGET_DIR)/etc/fpvos-version
endef
TARGET_FINALIZE_HOOKS += FPVOS_VERSION_FILE
