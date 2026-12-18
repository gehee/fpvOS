#!/bin/sh
# The SteadyDigital's flashable image, through the shared AR9311 NAND
# receiver packaging (board/common/ar9311/nand-post-image.sh).
exec "$(dirname -- "$0")/../common/ar9311/nand-post-image.sh" "$1" \
    skyzone-steadydigital skyzone-steadydigital-flash SteadyDigital fpvos-steadydigital
