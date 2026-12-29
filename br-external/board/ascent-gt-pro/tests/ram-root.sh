#!/bin/sh
# The move into RAM for an update (ram-root, rcS, app-volume, flash-guard),
# with a real init as process 1 on a read-only root of its own, and stand-ins
# for the flash tools. Both banks.
#   docker run --rm --privileged -v "$PWD":/s:ro alpine sh /s/br-external/board/ascent-gt-pro/tests/ram-root.sh
O=/s/br-external/board/ascent-gt-pro/rootfs-overlay
[ -f /etc/alpine-release ] || { echo "run it in a throwaway Alpine container"; exit 2; }
# Init's shutdown remounts read-only what it cannot unmount, whole filesystems at
# a time: everything the test's init sees is a tmpfs of its own, never the
# container's disk or the computer's /dev.
if [ "$1" = init ]; then
	mount --make-rprivate /
	mount --bind /img /mnt && mount -o remount,ro,bind /mnt && mount --bind /console /mnt/dev
	cd /mnt && pivot_root . old && umount -l old
	exec chroot . /sbin/init < /dev/null > /dev/null 2>&1
fi
F=0
mkdir -p /img /console
for bank in 1 0; do
	umount -l /img /console 2>/dev/null
	mount -t tmpfs tmpfs /img; mount -t tmpfs tmpfs /console
	mkfifo /console/console; mknod /console/null c 1 3; : > /log
	cat 0<> /console/console >> /log &
	for d in bin sbin lib etc usr; do cp -a /$d /img/; done
	mkdir -p /img/proc /img/sys /img/dev /img/run /img/tmp /img/usrdata /img/factory /img/old /img/root
	cp -a $O/. /img/ && chmod 755 /img/usr/sbin/* /img/etc/init.d/rcS
	echo test > /img/etc/fpvos-version
	echo '::sysinit:/etc/init.d/rcS
::shutdown:/bin/umount -a -r
::restart:/usr/sbin/ram-root' > /img/etc/inittab
	sed -i '/c \/dev\/console/d' /img/etc/init.d/rcS
	sed -i 's#mount -t devtmpfs devtmpfs#mount -t tmpfs no-dev#; s#mount -t configfs none#: #' /img/usr/sbin/ram-root
	# stand-ins: they log what they are asked, and mark the RAM system
	stub() { rm -f /img/$1; printf '#!/bin/sh\n%s\n' "$2" > /img/$1; chmod 755 /img/$1; }
	stub usr/sbin/usb-up 'echo "usb-up $* root=$(grep " / " /proc/mounts | tail -n 1 | cut -d" " -f3) init=$(readlink /proc/1/exe) old=$(grep -c " /old" /proc/mounts) tmp=$(df -m /tmp | tail -n 1 | awk "{print \$2}") dev=$(: > /dev/new && echo rw) sys=$(grep " /sys " /proc/mounts | tail -n 1 | cut -d" " -f4 | cut -c1-2)" > /dev/console'
	stub usr/sbin/ubiattach 'echo "ubiattach $*" > /dev/console'
	stub usr/sbin/ubidetach 'echo "ubidetach $*" > /dev/console'
	stub usr/sbin/gtpro-app 'echo "gtpro-app $*" > /dev/console'
	stub usr/sbin/gtpro-settings :
	sed -i "s#/proc/cmdline#/etc/cmdline#; s#mount -t ubifs [^ ]*#mount -t tmpfs vol#; s#touch /run/usrdata#touch /run/usrdata#" /img/etc/init.d/rcS /img/usr/sbin/app-volume
	sed -i "s#/proc/mtd#/etc/mtd#; s#mknod /dev/mtd#echo mknod /dev/mtd#" /img/usr/sbin/app-volume /img/usr/sbin/flash-guard
	sed -i 's#^if \[ -e /usrdata/update-mode \]#[ ! -e /etc/want-update ] || : > /usrdata/update-mode\n&#' /img/usr/sbin/app-volume
	: > /img/etc/want-update
	echo "root=ubi0:ubifs fpvbsel=$bank ubi.mtd=6 " > /img/etc/cmdline
	i=0; : > /img/etc/mtd
	for p in boot env sel kernel0 kernel1 factory rootfs0 rootfs1 usrdata0 usrdata1; do echo "mtd$i: 00080000 00020000 \"$p\"" >> /img/etc/mtd; i=$((i + 1)); done
	timeout 25 unshare -m -p -f -- sh "$0" init 2>/dev/null &
	n=0; while [ $n -lt 20 ] && ! grep -q "usb-up serial-only" /log; do n=$((n + 1)); sleep 1; done
	sleep 1
	want=$((8 + bank))
	ok() { if eval "$2"; then echo "ok   bank $bank: $1"; else echo "FAIL bank $bank: $1"; F=1; fi; }
	ok "its own app volume attached" 'grep -q "ubiattach -m $want -d 8" /log'
	ok "the app volume let go, the apps not started" 'grep -q "ubidetach -d 8" /log && ! grep -q gtpro-app /log'
	ok "the update system runs from RAM, nothing of the old root left" 'grep "usb-up serial-only" /log | grep -q "root=tmpfs init=/bin/busybox old=0"'
	ok "room for an image in /tmp" '[ "$(sed -n "s/.*serial-only.*tmp=\([0-9]*\).*/\1/p" /log)" -ge 60 ]'
	ok "/dev and /sys writable: the serial port can appear" 'grep -q "serial-only.*dev=rw sys=rw" /log'
	ok "the flash's root let go" 'grep -q "ubidetach -d 0" /log'
	[ $F = 0 ] || sed 's/^/     /' /log
done
exit $F
