#!/bin/sh
# The Draco's flashable image, through the shared AR9311 NAND receiver
# packaging (board/common/ar9311/nand-post-image.sh).
exec "$(dirname -- "$0")/../common/ar9311/nand-post-image.sh" "$1" \
    draco draco Draco fpvos-draco
