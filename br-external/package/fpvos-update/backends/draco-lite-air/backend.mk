# Static libfdt is built from Buildroot's pinned host-dtc source. The target dtc
# package excludes static-only toolchains; the RAM recovery agent needs no loader.
FPVOS_UPDATE_BACKEND_LINK = $(@D)/draco_lite_air-storage.o $(@D)/draco_lite_air-flash.o \
	-I$(HOST_DTC_DIR)/libfdt $(@D)/draco_lite_air-libfdt-*.o

define FPVOS_UPDATE_BUILD_BACKEND_CMDS
	for source in $(HOST_DTC_DIR)/libfdt/*.c; do \
		$(TARGET_CC) $(TARGET_CFLAGS) -I$(HOST_DTC_DIR)/libfdt -c "$$source" \
		-o "$(@D)/draco_lite_air-libfdt-$$(basename "$$source" .c).o" || exit 1; \
	done
	$(TARGET_CC) $(TARGET_CFLAGS) -Wall -Wextra -Werror -I$(@D)/src \
		-Dmain=fpvos_nand_main -c $(@D)/backends/$(FPVOS_UPDATE_BOARD)/nand.c -o $(@D)/nand.o
	$(TARGET_CC) $(TARGET_CFLAGS) -Wall -Wextra -Werror -I$(@D)/src \
		-c $(@D)/backends/$(FPVOS_UPDATE_BOARD)/storage.c -o $(@D)/draco_lite_air-storage.o
	$(TARGET_CC) $(TARGET_CFLAGS) -Wall -Wextra -Werror -I$(@D)/src \
		-c $(@D)/backends/$(FPVOS_UPDATE_BOARD)/flash.c -o $(@D)/draco_lite_air-flash.o
endef

define FPVOS_UPDATE_INSTALL_BACKEND_CMDS
	$(INSTALL) -D -m 0755 $(@D)/backends/$(FPVOS_UPDATE_BOARD)/update-helper $(TARGET_DIR)/usr/libexec/fpvos-update-backend
	rm -f $(TARGET_DIR)/etc/init.d/S70draco-lite-air-boot
	ln -sf fpvos-update $(TARGET_DIR)/usr/sbin/ar9311-nandctl
endef
