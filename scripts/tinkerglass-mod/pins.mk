# What the DJI goggles' TinkerGlass mod is built from (scripts/tinkerglass-mod.sh,
# ./build.sh dji-goggles-3): full commit hashes, so the same tree gives the
# same ZIP. Each can be set in the environment instead, to build a fork or a
# local checkout:
#   TINKERGLASS_MOD_SITE=~/src/fpvOS_tinkerglass_mod TINKERGLASS_MOD_PIN=my-branch \
#       ./build.sh dji-goggles-3
#
# The mod: fpvOS's own copy of bkleiner's, with its radio (Open8030), video and
# transmit power limits (docs/tx_power_and_cal.md in it). Never pin a tree
# without them.
TINKERGLASS_MOD_SITE ?= https://github.com/gehee/fpvOS_tinkerglass_mod.git
TINKERGLASS_MOD_PIN ?= 34fbf1d74b75fe4c25fe57a62ad82c7e0e646df9
# Its HUD, menus and pages: kestrel-gnd, as on every receiver. A pin of its own
# until KESTREL_PIN (br-external/package/kestrel/kestrel.mk) has the goggles3
# build; take both lines out then, and that one is used.
KESTREL_GOGGLES_SITE ?= https://github.com/gehee/kestrel-gnd.git
KESTREL_GOGGLES_PIN ?= c53b23266feedbeefda3b24fe9a55abc61c3c51f
# TinkerGlass: the packer, the checker and the mod SDK compiled into the ZIP.
# An app installs a ZIP only if its own SDK is the same major version and not
# older than this one's.
TINKERGLASS_SITE ?= https://github.com/tinkerglass-org/tinkerglass.git
TINKERGLASS_PIN ?= 3fd5816adea624a132c8455a1fed4e136aa2dac2
