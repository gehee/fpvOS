#!/bin/bash
# kestrel-gnd for the DJI goggles' mod, in scripts/tinkerglass-mod/Dockerfile:
#   kestrel.sh KESTREL_GND ASSETS BUILD OUT
# Its HUD, menus and pages as a static library (KESTREL_HAL=goggles3, C interface
# app/goggles.h) and the artwork they are drawn from, as the mod's mod.json
# expects them in kestrel/: libkestrel_goggles.a, goggles.h, assets/.
#   ASSETS  ChakraPetch-SemiBold.ttf and background.png, as for the other receivers
#   BUILD   kept between builds, for the objects that did not change
# KG_REV and KG_LABEL: the version it says it is. The same UI is first built for
# this computer, which makes the artwork, and driven through its simulator with
# that artwork: OUT is only written if that passes.
set -euo pipefail
K=$1 A=$2 B=$3 OUT=$4
VERSION=(-DKESTREL_GND_GIT_HASH_FALLBACK="${KG_REV:0:8}" -DKESTREL_GND_VERSION_LABEL="$KG_LABEL")
mkdir -p "$B/host" "$B/goggles"
quiet() { "$@" > "$B/$LOG.log" 2>&1 || { tail -40 "$B/$LOG.log" >&2; exit 1; }; }

# What runs the AR mods' scripts on the goggles: a static program for Linux, as Android's own C library cannot start in
# the box a script is kept in. On an arm64 computer the simulator runs the very same file.
MODHOST=() HOST_MODHOST=()
if grep -q KESTREL_MODHOST "$K/cmake/ar.cmake" 2>/dev/null; then
	LOG=modhost-cmake quiet cmake -S "$K" -B "$B/modhost" -G Ninja -DCMAKE_BUILD_TYPE=Release -DKESTREL_HAL=goggles3 \
		-DCMAKE_SYSTEM_NAME=Linux -DCMAKE_SYSTEM_PROCESSOR=aarch64 \
		-DCMAKE_C_COMPILER=aarch64-linux-gnu-gcc -DCMAKE_CXX_COMPILER=aarch64-linux-gnu-g++ \
		-DKESTREL_UI_FONT="$A/ChakraPetch-SemiBold.ttf" -DKESTREL_UI_BACKGROUND="$A/background.png" \
		${KESTREL_LVGL:+-DKESTREL_LVGL_SOURCE_DIR="$KESTREL_LVGL"} "${VERSION[@]}"
	LOG=modhost-build quiet ninja -C "$B/modhost" kestrel-modhost
	MODHOST=(-DKESTREL_MODHOST="$B/modhost/kestrel-modhost")
	[ "$(uname -m)" != aarch64 ] || HOST_MODHOST=("${MODHOST[@]}")
fi
LOG=host-cmake quiet cmake -S "$K" -B "$B/host" -G Ninja -DCMAKE_BUILD_TYPE=Release -DKESTREL_HAL=goggles3 \
	-DKESTREL_UI_FONT="$A/ChakraPetch-SemiBold.ttf" -DKESTREL_UI_BACKGROUND="$A/background.png" \
	${KESTREL_LVGL:+-DKESTREL_LVGL_SOURCE_DIR="$KESTREL_LVGL"} "${HOST_MODHOST[@]}" "${VERSION[@]}"
LVGL=${KESTREL_LVGL:-$B/host/_deps/lvgl-src}
# The NDK's compiler for the goggles' four Cortex-A55, with the C++ library in the archive's user.
LOG=goggles-cmake quiet cmake -S "$K" -B "$B/goggles" -G Ninja -DCMAKE_BUILD_TYPE=Release -DKESTREL_HAL=goggles3 \
	-DCMAKE_TOOLCHAIN_FILE="$ANDROID_NDK_HOME/build/cmake/android.toolchain.cmake" \
	-DANDROID_ABI=arm64-v8a -DANDROID_PLATFORM=android-28 -DANDROID_STL=c++_static \
	-DCMAKE_C_FLAGS="-mcpu=cortex-a55 -g0" -DCMAKE_CXX_FLAGS="-mcpu=cortex-a55 -g0" \
	-DCMAKE_C_FLAGS_RELEASE="-O3 -DNDEBUG" -DCMAKE_CXX_FLAGS_RELEASE="-O3 -DNDEBUG" \
	-DKESTREL_LVGL_SOURCE_DIR="$LVGL" "${MODHOST[@]}" "${VERSION[@]}"
LOG=host-build quiet ninja -C "$B/host" & host=$!
LOG=goggles-build quiet ninja -C "$B/goggles" kestrel_goggles & goggles=$!
wait $host; wait $goggles

rm -rf "$B/assets" "$B/shots"
mkdir -p "$B/shots"
python3 "$K/tools/goggles_assets.py" "$B/host/ui-assets" "$B/assets" > "$B/assets.log"
"$B/host/goggles-ui-sim" "$B/assets" "$B/shots" > "$B/sim.log" 2>&1 || { cat "$B/sim.log" >&2; exit 1; }
# AR: its menu, and a course flown with a made-up quad.
if [ -x "$B/host/goggles-ar-sim" ]; then
	for part in menus gates; do
		"$B/host/goggles-ar-sim" "$B/assets" "$B/shots/ar-$part" 3 "$part" > "$B/ar-$part.log" 2>&1 || { cat "$B/ar-$part.log" >&2; exit 1; }
	done
fi
rm -rf "$OUT"
mkdir -p "$OUT"
cp "$K/app/goggles.h" "$B/goggles/libkestrel_goggles.a" "$OUT/"
cp -r "$B/assets" "$OUT/assets"
# In the ZIP with what they belong to.
cp "$A/OFL.txt" "$OUT/assets/kestrel_font_OFL.txt"
echo "kestrel-gnd: $(find "$OUT/assets" -type f | wc -l) files of artwork, $(($(stat -c %s "$OUT/libkestrel_goggles.a") / 1024)) KB of library, its UI's simulator passed"
