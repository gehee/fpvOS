#!/bin/sh
# usb-up against a stand-in for configfs and the USB controller, which refuses a
# gadget that needs more than the three IN endpoints the GT Pro's has.
#   docker run --rm -v "$PWD":/s:ro alpine sh /s/br-external/board/ascent-gt-pro/tests/usb-up.sh [usb-up]
script=${1:-$(cd "$(dirname "$0")" && pwd)/../rootfs-overlay/usr/sbin/usb-up}
B=/bin/busybox; F=0; S=/stub; G=/sys/kernel/config/usb_gadget/fpvos
[ -w /run ] && [ -f /etc/alpine-release ] || { echo "run it in a throwaway Alpine container"; exit 2; }
sed 's#/sys/#/fake/#g' "$script" > /usb-up; G=/fake/kernel/config/usb_gadget/fpvos
stub() { printf '#!/bin/busybox sh\n%s\n' "$2" > $S/$1; chmod 755 $S/$1; }
fresh() {
	$B rm -rf $S /fake /run/* /calls /ncm; $B mkdir -p $S /fake/class/udc/u0 /fake/kernel/config/usb_gadget /fake/class/net/usb0/statistics
	echo configured > /fake/class/udc/u0/state; echo 0 > /fake/class/net/usb0/statistics/rx_packets; : > /calls; touch /run/app-volume.done
	stub mount :; stub uname 'echo 5.10.221'; stub sleep 'exec /bin/busybox sleep 0.01'
	stub modprobe '[ -e /ncm ]'; stub ifconfig 'echo "ifconfig $*" >> /calls'; stub udhcpd 'echo "udhcpd $*" >> /calls'
	stub dropbear 'echo dropbear >> /calls; while [ $# -gt 0 ]; do [ "$1" = -P ] && echo 1 > $2; shift; done'
	stub dropbearkey 'while [ $# -gt 0 ]; do [ "$1" = -f ] && echo k > $2; shift; done'
	stub mkdir 'b=/bin/busybox; $b mkdir "$@" || exit 1; for a; do case $a in
	*/usb_gadget/fpvos) $b mkdir -p $a/functions $a/configs $a/strings $a/os_desc; : >> $a/UDC;;
	functions/ncm*|functions/rndis*) n=${a#functions/}; $b mkdir -p $a/os_desc/interface.${n%%.*};; esac; done'
	stub rmdir 'for a; do [ -z "$(/bin/busybox find $a -maxdepth 1 -type l)" ] || { echo "EBUSY $a" >> /calls; exit 1; }; done; exec /bin/busybox rm -rf "$@"'
	# Reading UDC back is where the controller has taken the gadget, or not.
	stub cat 'case "$*" in *UDC) f=$1; d=$(/bin/busybox dirname $f); [ "$d" = . ] || cd $d
	n=0; for l in configs/c.1/*.*; do case $l in *ncm*|*rndis*|*acm*) n=$((n + 2));; esac; done
	[ $n -le 3 ] || { echo "ENODEV $n IN endpoints" >> /calls; : > UDC; }; exec /bin/busybox cat UDC;; esac; exec /bin/busybox cat "$@"'
	touch /ncm
}
run() { PATH=$S:$PATH $B timeout 20 $B sh /usb-up "$@" > /log 2>&1; }
has() { $B ls $G/configs/c.1 | $B grep -E 'ncm|rndis|acm' | $B tr '\n' ' '; }
ok() { if eval "$2"; then echo "ok   $1"; else echo "FAIL $1"; $B sed 's/^/     /' /log /calls; F=1; fi; }

talk() { echo 5 > /fake/class/net/usb0/statistics/rx_packets; }
hush() { echo 0 > /fake/class/net/usb0/statistics/rx_packets; }
bound() { [ -n "$(cat $G/UDC)" ]; }

fresh; run
ok "at boot: the serial port alone" '[ "$(has)" = "acm.gs0 " ] && bound && ! grep -q dropbear /calls'
talk; run net
ok "usb-up net, in use: NCM alone, SSH and DHCP up" '[ "$(has)" = "ncm.usb0 " ] && bound && grep -q dropbear /calls && grep -q udhcpd /calls'
hush; run net
ok "usb-up net, nobody using it: the serial port again" '[ "$(has)" = "acm.gs0 " ] && bound && grep -q "no computer used" /run/usb-up.log'
ok "nothing was busy when taken down" '! grep -q EBUSY /calls'
ok "nothing asked for more endpoints than there are" '! grep -q ENODEV /calls'
echo "not attached" > /fake/class/udc/u0/state; PATH=$S:$PATH $B timeout 3 $B sh /usb-up net > /log 2>&1
ok "usb-up net, no computer: the network waits" '[ "$(has)" = "ncm.usb0 " ]'
fresh; rm /ncm; talk; run net
ok "no NCM module: RNDIS" '[ "$(has)" = "rndis.usb0 " ]'
run serial
ok "usb-up serial" '[ "$(has)" = "acm.gs0 " ] && bound'
fresh; run default net; ok "default net needs the app volume" 'grep -q "not mounted" /log'
touch /run/usrdata.mounted; $B mkdir -p /usrdata/fpv/air; run default net; talk; run
ok "default net: the network at boot" '[ "$(has)" = "ncm.usb0 " ] && ! grep -q EBUSY /calls'
hush; run; ok "default net, nobody using it: the serial port" '[ "$(has)" = "acm.gs0 " ]'
run default serial; talk; run; ok "default serial: undone" '[ "$(has)" = "acm.gs0 " ] && [ ! -e /usrdata/fpv/air/usb_net ]'
fresh; rm /run/app-volume.done; run; ok "no app volume: the serial port stays" '[ "$(has)" = "acm.gs0 " ]'
touch /dev/ttyGS0; $B sleep 60 < /dev/ttyGS0 & holder=$!
talk; run net
ok "whatever had the serial port open was stopped first" '! kill -0 $holder 2>/dev/null && [ ! -e /run/usb-up.busy ]'
# Bridge mode has the serial port's gadget, with the radio added to it: never
# taken apart under the bridge.
fresh; run; echo bridge > /mode
stub fpvos-usb 'case "$*" in mode) cat /mode;; "mode normal") echo "fpvos-usb $*" >> /calls; echo normal > /mode;; esac'
talk; run net
ok "usb-up net in bridge mode: normal mode first, then the network" 'grep -q "fpvos-usb mode normal" /calls && [ "$(has)" = "ncm.usb0 " ] && grep -q "back to normal mode first" /run/usb-up.log'
fresh; run; echo bridge > /mode; : > $G/configs/c.1/ffs.arlink
stub fpvos-usb 'case "$*" in mode) cat /mode;; *) echo "fpvos-usb $*" >> /calls;; esac'
run serial
ok "bridge mode that does not end: the gadget left as it is" 'grep -q "fpvos-usb mode normal" /calls && [ -e $G/configs/c.1/ffs.arlink ] && bound && grep -q "still in bridge mode" /run/usb-up.log'
$B rm -f /mode
fresh; run nonsense; ok "anything else: usage, nothing touched" 'grep -q usage /log && [ ! -d $G ]'
fresh; rm -r /fake/class/udc/u0; run; ok "no controller: gives up" 'grep -q "no controller" /log'
exit $F
