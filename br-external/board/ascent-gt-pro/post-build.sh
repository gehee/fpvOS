#!/bin/sh
# Leaves one way to start things: our inittab and rcS. The packages' own start
# scripts would run a second SSH server and bring up networks that are not there.
set -eu
TARGET=$1
BOARD=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$BOARD/../../.." && pwd)
rm -f "$TARGET"/etc/init.d/S[0-9][0-9]* "$TARGET/etc/init.d/rcK"
"$ROOT/scripts/fpvos-version" "$ROOT" > "$TARGET/etc/fpvos-version"
# kestrel-air reads these two; the version is that of the stock set its MPP
# libraries, modules and tuning come from.
printf 'APP_VERSION=18.21.10\nBOARD_TYPE=Sky486\n' > "$TARGET/etc/app.version"
mkdir -p "$TARGET/usrdata" "$TARGET/factory"
