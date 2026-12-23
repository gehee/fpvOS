# Ascent Goggles CX10 (Gnd401) NAND layout and stock-runtime policy.
define FPVOS_UPDATE_BUILD_BACKEND_CMDS
	$(TARGET_CC) $(TARGET_CFLAGS) -Wall -Wextra -Werror -I$(@D)/src \
		-Dmain=fpvos_nand_main -c $(@D)/backends/ascent-f401/nand.c -o $(@D)/nand.o
endef

define FPVOS_UPDATE_INSTALL_BACKEND_CMDS
	ln -sf fpvos-update $(TARGET_DIR)/usr/sbin/ar9311-nandctl
	$(INSTALL) -D -m 0755 $(@D)/backends/ascent-f401/update-helper $(TARGET_DIR)/usr/libexec/fpvos-update-backend
endef
