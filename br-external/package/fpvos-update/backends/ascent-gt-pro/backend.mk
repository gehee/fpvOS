# The Ascent GT Pro (fpvOS on bank 1, stock always on bank 0): the Lite's
# answers and its switch back to stock, no install, and the USB serial port
# shared with a root shell. One program, gtpro-serial.
FPVOS_UPDATE_BOARD_SRCS = $(@D)/backends/ascent-gt-pro/gt.c
FPVOS_UPDATE_EMBED_CMDS =
FPVOS_UPDATE_INSTALL_BOOTSTRAP_CMDS =

define FPVOS_UPDATE_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0755 $(@D)/fpvos-update $(TARGET_DIR)/usr/sbin/gtpro-serial
endef
