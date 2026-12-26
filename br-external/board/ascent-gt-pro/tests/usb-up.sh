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

fresh; echo 5 > /fake/class/net/usb0/statistics/rx_packets; run
ok "a computer uses the network: NCM alone, SSH and DHCP up" '[ "$(has)" = "ncm.usb0 " ] && [ -n "$(cat $G/UDC)" ] && grep -q dropbear /calls && grep -q udhcpd /calls'
ok "nothing asked for more endpoints than there are" '! grep -q ENODEV /calls'
fresh; run
ok "a silent computer: the serial port instead" '[ "$(has)" = "acm.gs0 " ] && [ -n "$(cat $G/UDC)" ] && grep -q "no computer used" /log'
ok "nothing was busy when taken down" '! grep -q EBUSY /calls'
fresh; echo "not attached" > /fake/class/udc/u0/state; PATH=$S:$PATH $B timeout 3 $B sh /usb-up > /log 2>&1
ok "no computer at all: the network waits" '[ "$(has)" = "ncm.usb0 " ]'
fresh; rm /ncm; echo 5 > /fake/class/net/usb0/statistics/rx_packets; run
ok "no NCM module: RNDIS" '[ "$(has)" = "rndis.usb0 " ]'
fresh; echo 5 > /fake/class/net/usb0/statistics/rx_packets; run; run serial
ok "usb-up serial" '[ "$(has)" = "acm.gs0 " ] && [ -n "$(cat $G/UDC)" ]'
touch /dev/ttyGS0; $B sleep 60 < /dev/ttyGS0 & holder=$!
echo 0 > /fake/class/net/usb0/statistics/rx_packets; run net
ok "usb-up net, and it stays though silent" '[ "$(has)" = "ncm.usb0 " ] && ! grep -q EBUSY /calls'
ok "whatever had the serial port open was stopped first" '! kill -0 $holder 2>/dev/null && [ ! -e /run/usb-up.busy ]'
fresh; run nonsense; ok "anything else: usage, nothing touched" 'grep -q usage /log && [ ! -d $G ]'
fresh; rm -r /fake/class/udc/u0; run; ok "no controller: gives up" 'grep -q "no controller" /log'
exit $F
