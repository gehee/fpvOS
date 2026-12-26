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
# The kernel config builds every TV tuner driver; they are half of the root
# filesystem's modules, and stock's updater holds the whole image in memory.
for m in "$TARGET"/lib/modules/*/; do
	rm -rf "$m/kernel/drivers/media"
	sed -i '/^kernel\/drivers\/media\//d' "$m/modules.dep"
done
mkdir -p "$TARGET/usrdata" "$TARGET/factory"
# authorized_keys on the app volume, beside the host key (usb-up): / is read-only
mkdir -p "$TARGET/root" && chmod 0700 "$TARGET/root"
rm -rf "$TARGET/root/.ssh" && ln -s /usrdata/ssh "$TARGET/root/.ssh"
# The camera's driver (gehee/sensor_drivers, hi3516cv610/ps5280), built by hand
# until a release of the library archive has it.
PS5280=$ROOT/vendor/gt-pro/libsns_ps5280.so
[ -f "$PS5280" ] || { echo "post-build (gt-pro): no $PS5280" >&2; exit 1; }
install -D -m 0755 "$PS5280" "$TARGET/usrdata/fpv/air/lib/libsns_ps5280.so"
