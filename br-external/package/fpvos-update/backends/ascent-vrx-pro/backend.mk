# The VRX Pro runs fpvOS from its SD card: the receiver, and card.c, which
# updates the card's spare copy of the system and then switches to it. No NAND
# tool and no embedded bootstrap (stubs.c): stock, on the unit's own flash, is
# never written.
FPVOS_UPDATE_BOARD_SRCS = $(@D)/backends/ascent-vrx-pro/card.c $(@D)/backends/ascent-vrx-pro/stubs.c
FPVOS_UPDATE_EMBED_CMDS =
FPVOS_UPDATE_INSTALL_BOOTSTRAP_CMDS =

define FPVOS_UPDATE_INSTALL_BACKEND_CMDS
	$(INSTALL) -D -m 0755 $(@D)/backends/ascent-vrx-pro/update-helper $(TARGET_DIR)/usr/libexec/fpvos-update-backend
	$(INSTALL) -D -m 0755 $(@D)/backends/ascent-vrx-pro/keep-settings $(TARGET_DIR)/usr/libexec/fpvos-update-keep
	$(INSTALL) -D -m 0644 $(@D)/backends/ascent-vrx-pro/keep.list $(TARGET_DIR)/etc/fpvos-update-keep
endef
