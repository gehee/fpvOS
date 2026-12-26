# The Ascent GT Pro: the Lite's updater (stock's bank is never written) and the
# USB serial port shared with a root shell. One program, gtpro-serial.
FPVOS_UPDATE_BOARD_SRCS = $(@D)/backends/ascent-gt-pro/gt.c
FPVOS_UPDATE_EMBED_CMDS =
FPVOS_UPDATE_INSTALL_BOOTSTRAP_CMDS =

define FPVOS_UPDATE_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0755 $(@D)/fpvos-update $(TARGET_DIR)/usr/sbin/gtpro-serial
endef
