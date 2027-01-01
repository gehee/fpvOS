#!/bin/bash
# The TinkerGlass mod that receives fpvOS video on DJI goggles, from the pins
# in scripts/tinkerglass-mod/pins.mk:
#   scripts/tinkerglass-mod.sh dji-goggles-3 [config|all|publish]
#                       # DJI Goggles 3 (zv902, DJI firmware 01.00.1600)
# config only fetches the sources; all (the default) builds kestrel-gnd's UI
# for the goggles and the mod with it, runs their host tests and TinkerGlass's
# own check, and only then puts the ZIP in place and commits it to a local
# clone of the mod's repository, on the branch "builds" (nothing but builds is
# there). publish pushes that commit: nothing else here writes to a server.
# Everything runs in scripts/tinkerglass-mod/Dockerfile. The mod and
# TinkerGlass are AGPL-3.0-or-later and stay sources of their own: nothing of
# them is in this tree, and their licences go beside the ZIP.
#
# TINKERGLASS_MOD_SITE, TINKERGLASS_MOD_PIN, KESTREL_GOGGLES_SITE,
# KESTREL_GOGGLES_PIN, TINKERGLASS_SITE and TINKERGLASS_PIN in the
# environment build something else (which publish then refuses): a repository's URL
# or path, and a commit, tag or branch in it (what is committed there; edits
# that are not are left out).
#
# Out, in output/<device>/images/:
#   fpvos-<device>-<mod version>-g<mod commit>.zip  and its .sha256
#   fpvos-<device>.zip       a link to it
#   fpvos-<device>.pins      what it was built from, and the SDK it needs
#   licenses/                the mod's, kestrel-gnd's and TinkerGlass's
# Needs Docker (and binfmt/QEMU for x86-64 on another architecture: the
# Android compiler). It never touches the goggles.
set -euo pipefail

usage() { echo "usage: $0 dji-goggles-3 [config|all|publish]" >&2; exit 2; }
DEVICE=${1:-}
case "$DEVICE" in
	dji-goggles-3) PLATFORM=zv902 TARGET=g3 ;;
	*) usage ;;
esac
STEP=${2:-all}
case "$STEP" in config|all|publish) ;; *) usage ;; esac

ROOT=$(cd "$(dirname "$0")/.." && pwd)
HERE=$ROOT/scripts/tinkerglass-mod
# A pin: from the environment, else as pins.mk sets it.
PKG=$ROOT/br-external/package
pin() { [ -n "${!1:-}" ] && echo "${!1}" || sed -nE "s/^$1 *\??= *([^ ]+) *$/\1/p" "$HERE/pins.mk"; }
MOD_SITE=$(pin TINKERGLASS_MOD_SITE) MOD_REV=$(pin TINKERGLASS_MOD_PIN)
TG_SITE=$(pin TINKERGLASS_SITE) TG_REV=$(pin TINKERGLASS_PIN)
KG_SITE=$(pin KESTREL_GOGGLES_SITE) KG_REV=$(pin KESTREL_GOGGLES_PIN)
[ -n "$KG_REV" ] || KG_REV=$(sed -nE 's/^KESTREL_PIN *= *([^ ]+) *$/\1/p' "$PKG/kestrel/kestrel.mk")
[ -n "$KG_SITE" ] || KG_SITE=$(sed -nE 's/^KESTREL_SITE *\??= *([^ ]+) *$/\1/p' "$PKG/kestrel/kestrel.mk")
# The URL of a site: ../name.git is beside this tree's origin.
url() {
	case "$1" in ../*) ;; *) echo "$1"; return ;; esac
	local origin
	origin=$(git -C "$ROOT" remote get-url origin) || { echo "$0: $1 is beside this tree's origin, and it has none" >&2; exit 1; }
	echo "${origin%/*}/${1#../}"
}
[ -n "$MOD_SITE" ] && [ -n "$MOD_REV" ] && [ -n "$TG_SITE" ] && [ -n "$TG_REV" ] && [ -n "$KG_SITE" ] && [ -n "$KG_REV" ] ||
	{ echo "$0: a site or pin is missing in $HERE/pins.mk" >&2; exit 1; }

WORK=$ROOT/output/$DEVICE/work
IMAGES=$ROOT/output/$DEVICE/images
BUILDS=$ROOT/output/$DEVICE/builds
STEM=fpvos-$DEVICE
if [ "$STEP" = publish ]; then
	[ -d "$BUILDS/.git" ] || { echo "$0: nothing is built yet: ./build.sh $DEVICE" >&2; exit 1; }
	# Whoever gets the ZIP must get its source: only what is on the servers.
	if grep -q ' (local)$' "$BUILDS/$STEM.pins"; then
		echo "$0: this build is not from the pinned sites (see $BUILDS/$STEM.pins): not published" >&2; exit 1
	fi
	exec git -C "$BUILDS" push origin builds
fi
mkdir -p "$WORK"

# The sources at their pins, with nothing left from an earlier build.
fetch() {  # DIR SITE REV
	local commit=$3
	[ -d "$1/.git" ] || git init -q "$1"
	if ! [[ $3 =~ ^[0-9a-f]{40}$ ]] || ! git -C "$1" cat-file -e "$3^{commit}" 2>/dev/null; then
		git -C "$1" fetch -q --no-tags "$2" "$3"
		commit=$(git -C "$1" rev-parse "FETCH_HEAD^{commit}")
	fi
	git -C "$1" -c advice.detachedHead=false checkout -q -f --detach "$commit"
	git -C "$1" clean -q -ffdx
}
fetch "$WORK/mod" "$(url "$MOD_SITE")" "$MOD_REV"
fetch "$WORK/kestrel-gnd" "$(url "$KG_SITE")" "$KG_REV"
fetch "$WORK/tinkerglass" "$(url "$TG_SITE")" "$TG_REV"
MOD_REV=$(git -C "$WORK/mod" rev-parse HEAD)
TG_REV=$(git -C "$WORK/tinkerglass" rev-parse HEAD)
KG_REV=$(git -C "$WORK/kestrel-gnd" rev-parse HEAD)
LABEL=$(sed -n '1{s/[[:space:]]*$//;p;}' "$ROOT/VERSION")
[ -n "$LABEL" ] || { echo "$0: $ROOT/VERSION is empty" >&2; exit 1; }
EPOCH=$(git -C "$WORK/mod" log -1 --format=%ct HEAD)

# A mod that transmits must hold its transmit power limits: the solver in the
# service, and the limits in the contract the radio programs are compiled with.
for f in include/fpvos_tx_pwr.h service/fpvos_tx_cal.c; do
	[ -f "$WORK/mod/$f" ] || { echo "$0: $MOD_SITE at $MOD_REV has no $f: it transmits without power limits, not building it" >&2; exit 1; }
done
grep -q '"tx_pwr_max_cap_hdb"' "$WORK/mod/contract.json" ||
	{ echo "$0: no tx_pwr_max_cap_hdb in the mod's contract.json: it transmits without power limits, not building it" >&2; exit 1; }

echo "mod         $MOD_REV  ($MOD_SITE)"
echo "kestrel-gnd $KG_REV  ($KG_SITE)"
echo "tinkerglass $TG_REV  ($TG_SITE)"
[ "$STEP" = all ] || exit 0

ENV_ID=$(cat "$HERE/Dockerfile" | sha256sum | cut -c1-12)
IMAGE=fpvos-tinkerglass-mod:$ENV_ID
docker build -q -t "$IMAGE" \
	--build-arg UID="$(id -u)" --build-arg GID="$(id -g)" "$HERE" > /dev/null
mkdir -p "$WORK/pnpm-store" "$WORK/art"
# The idle screen's font and background are the VRX Pro's.
ART=$ROOT/br-external/board/ascent-vrx-pro/rootfs-overlay
cp "$ART/usr/share/fonts/truetype/chakra-petch/ChakraPetch-SemiBold.ttf" \
	"$ART/usr/share/fonts/truetype/chakra-petch/OFL.txt" "$ART/etc/kestrel/background.png" "$WORK/art/"
# The pack first: it brings the mod's generated header up to date with its
# contract.json, and the tests then run on what is in the ZIP.
docker run --rm -v "$WORK:/w" -v "$HERE:/fpvos:ro" -e SOURCE_DATE_EPOCH="$EPOCH" -e CI=1 \
	-e PLATFORM="$PLATFORM" -e TARGET="$TARGET" -e KG_REV="$KG_REV" -e KG_LABEL="$LABEL" ${TINKERGLASS_MOD_DOCKER_ARGS:-} "$IMAGE" bash -euo pipefail -c '
	cd /w/tinkerglass
	pnpm install --frozen-lockfile --store-dir /w/pnpm-store > /w/install.log 2>&1 ||
		{ tail -30 /w/install.log >&2; exit 1; }
	/fpvos/kestrel.sh /w/kestrel-gnd /w/art /w/kestrel-build /w/mod/kestrel
	# where mod.json looks for the library (its -L is relative to here)
	mkdir -p mods-external && ln -sfn /w/mod mods-external/fpvos
	rm -rf out
	pnpm --silent tg dev pack --dir=/w/mod --platform="$PLATFORM" > /w/pack.log 2>&1 ||
		{ tail -30 /w/pack.log >&2; exit 1; }
	zips=(out/tinkerglass-mod*.zip)
	[ ${#zips[@]} = 1 ] && [ -f "${zips[0]}" ] || { echo "the pack made ${#zips[@]} archives, not one" >&2; exit 1; }
	mv "${zips[0]}" /w/mod.zip
	/w/mod/test/fpvos_kestrel_test.sh /w/tinkerglass /w/kestrel-build/host/libkestrel_goggles.a /w/kestrel-build/assets & ours=$!
	python3 /fpvos/host-tests.py /w/mod /w/tinkerglass
	wait $ours
	pnpm --silent tg dev check --release=/w/mod.zip --target="$TARGET"
'

json() { python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$@"; }
VERSION=$(json "$WORK/mod/mod.json" version)
SDK=$(json "$WORK/tinkerglass/contract/device.json" sdk)
rm -rf "$IMAGES"
mkdir -p "$IMAGES/licenses/mod" "$IMAGES/licenses/kestrel-gnd" "$IMAGES/licenses/tinkerglass"
cp "$WORK/kestrel-gnd/LICENSE" "$IMAGES/licenses/kestrel-gnd/"
for f in LICENSE NOTICE THIRD-PARTY-NOTICES; do
	cp "$WORK/mod/$f" "$IMAGES/licenses/mod/"
	cp "$WORK/tinkerglass/$f" "$IMAGES/licenses/tinkerglass/"
done
mv "$WORK/mod.zip" "$IMAGES/$STEM.zip"
ZIP=$("$ROOT/boot/versioned-name.sh" "$IMAGES/$STEM.zip" "$VERSION-g${MOD_REV:0:8}")
SUM=$(sha256sum "$ZIP" | cut -d' ' -f1)
printf '%s  %s\n' "$SUM" "$(basename "$ZIP")" > "$ZIP.sha256"
local_site() { case "$1" in ../*|https://*) echo "$1" ;; *) echo "(local)" ;; esac; }   # never a path or an address of ours
printf 'fpvos %s\nmod %s %s\nkestrel-gnd %s %s\ntinkerglass %s %s\nsdk %s\nplatform %s\nenvironment %s\nsha256 %s\n' \
	"$LABEL" "$MOD_REV" "$(local_site "$MOD_SITE")" "$KG_REV" "$(local_site "$KG_SITE")" "$TG_REV" "$(local_site "$TG_SITE")" "$SDK" "$PLATFORM" "$ENV_ID" "$SUM" > "$IMAGES/$STEM.pins"
printf '%s  %s\n(mod %s, tinkerglass %s; for a TinkerGlass app with mod SDK %s or newer)\n' \
	"$SUM" "$ZIP" "${MOD_REV:0:8}" "${TG_REV:0:8}" "$SDK"

# The build in the mod's repository: a branch of its own, so the sources' history
# stays small. Each build is one commit, made here and pushed only by publish.
if [ ! -d "$BUILDS/.git" ]; then
	git init -q "$BUILDS"
	git -C "$BUILDS" remote add origin "$(url "$(sed -nE 's/^TINKERGLASS_MOD_SITE *\??= *([^ ]+) *$/\1/p' "$HERE/pins.mk")")"
	git -C "$BUILDS" symbolic-ref HEAD refs/heads/builds
fi
if git -C "$BUILDS" fetch -q --no-tags --depth 1 origin builds 2>/dev/null; then
	# On top of what is there: a build nobody published makes way for this one.
	git -C "$BUILDS" reset -q --hard FETCH_HEAD
fi
git -C "$BUILDS" rm -rq --ignore-unmatch . > /dev/null
cp "$ZIP" "$ZIP.sha256" "$IMAGES/$STEM.pins" "$BUILDS/"
cp -R "$IMAGES/licenses" "$BUILDS/"
cat > "$BUILDS/README.md" <<EOF
# fpvOS for the DJI Goggles 3: builds

\`$(basename "$ZIP")\` is fpvOS $LABEL as a mod for
[TinkerGlass](https://github.com/tinkerglass-org/tinkerglass), for DJI firmware
01.00.1600 only. \`$STEM.pins\` names the commits it was built from: that is its
source. Built by fpvOS's \`./build.sh $DEVICE\`; earlier builds are in this branch's
history.
EOF
git -C "$BUILDS" add -A
if git -C "$BUILDS" diff --cached --quiet; then
	echo "builds: the same as the last one"
else
	git -C "$BUILDS" -c user.name="$(git -C "$ROOT" config user.name)" -c user.email="$(git -C "$ROOT" config user.email)" \
		commit -q -m "fpvOS $LABEL for the DJI Goggles 3: mod ${MOD_REV:0:8}, kestrel-gnd ${KG_REV:0:8}"
	echo "builds: committed in $BUILDS; ./build.sh $DEVICE publish pushes it"
fi
