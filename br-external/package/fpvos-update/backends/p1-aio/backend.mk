# The P1 AIO: the receiver, the verifier with its image checks (images.c,
# static libfdt from Buildroot's pinned host-dtc), and its NOR tool (nor.c, as
# "fpvos-update nand") with the boot record made from board/p1-aio's files.
# No stock-runtime bootstrap: stock reaches fpvOS through the install bundle.
FPVOS_UPDATE_BOARD_SRCS = $(@D)/backends/p1-aio/images.c $(@D)/backends/p1-aio/stubs.c \
	$(@D)/aio-gpt.c $(@D)/nor.o
FPVOS_UPDATE_BACKEND_LINK = -I$(HOST_DTC_DIR)/libfdt $(@D)/p1-libfdt-*.o
FPVOS_UPDATE_AIO_BOARD = $(BR2_EXTERNAL_FPVOS_PATH)/board/p1-aio

define FPVOS_UPDATE_BUILD_BACKEND_CMDS
	for source in $(HOST_DTC_DIR)/libfdt/*.c; do \
		$(TARGET_CC) $(TARGET_CFLAGS) -I$(HOST_DTC_DIR)/libfdt -c "$$source" \
		-o "$(@D)/p1-libfdt-$$(basename "$$source" .c).o" || exit 1; \
	done
	python3 $(@D)/backends/p1-aio/gen-gpt.py $(FPVOS_UPDATE_AIO_BOARD) $(@D)/aio-gpt.c
	$(TARGET_CC) $(TARGET_CFLAGS) -Wall -Wextra -Werror -I$(@D)/src \
		-Dmain=fpvos_nand_main -c $(@D)/backends/p1-aio/nor.c -o $(@D)/nor.o
endef

define FPVOS_UPDATE_INSTALL_BACKEND_CMDS
	$(INSTALL) -D -m 0755 $(@D)/backends/p1-aio/update-helper $(TARGET_DIR)/usr/libexec/fpvos-update-backend
endef
