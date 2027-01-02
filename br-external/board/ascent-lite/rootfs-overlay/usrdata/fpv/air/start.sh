#!/bin/sh
# The fpvOS air app, started by the hook in the stock fpv_run_cx482.sh once the
# USB gadget, the PC tool's updater and the MPP modules are up, in place of the
# stock radio driver, daemon and air app. Output goes to /tmp/air.log.
#
#   $1 board_type  $2 board_ver  $3 HW_VER  $4 rf_board
#
# It never touches the updater, and never blocks the caller.

board_type=$1
board_ver=$2
HW_VER=$3
rf_board=$4
air=/usrdata/fpv/air

echo "air: fpvOS $(cat $air/VERSION) board_type=$board_type board_ver=$board_ver hw=$HW_VER rf=$rf_board"

# /tmp/air.log is in RAM (an unsized tmpfs, on a unit with 64 MB), and
# kestrel-air adds a status line every second: past 1 MiB it is moved to
# air.log.1 (the one before goes) and starts again, checked once a minute. The
# hook opens it for appending, so every writer goes on at the new end.
log=/tmp/air.log
(
	while sleep 60; do
		[ "$(wc -c < $log 2>/dev/null || echo 0)" -gt 1048576 ] || continue
		cp $log $log.1 && : > $log
	done
) < /dev/null > /dev/null 2>&1 &

# The USB network (192.168.2.1 and a DHCP server) is set up by our
# usb_ip.sh, which our config_ether.sh (CDC-NCM) runs when the link is
# switched to network.

# SSH when the image carries keys (FPVOS_AIR_SSH_KEYS at build time) or a root
# password (FPVOS_AIR_ROOT_PASSWORD, root by default); reachable once the USB
# link is switched to network (the PC tool's or the fpvOS Flasher's network
# switch, or /factory/run_rndis_flag at boot). The password goes in a copy of /etc/shadow
# mounted over the stock one, in RAM: the stock rootfs is never written. The
# host key is made on the first boot, in the writable app volume. First, so a
# stuck air app cannot keep you out.
ssh=$air/ssh
pwopt="-s -g"                     # no password login
if [ -s $ssh/root.hash ]; then
	awk -F: -v OFS=: -v h="$(cat $ssh/root.hash)" '$1 == "root" { $2 = h } { print }' \
		/etc/shadow > /tmp/shadow && chmod 0600 /tmp/shadow &&
		mount --bind /tmp/shadow /etc/shadow && pwopt="" &&
		echo "air: root password set"
fi
if [ -s $ssh/authorized_keys ] || [ -z "$pwopt" ]; then
	[ -s $ssh/dropbear_ed25519_host_key ] ||
		$air/bin/dropbearkey -t ed25519 -f $ssh/dropbear_ed25519_host_key
	$air/bin/dropbear -r $ssh/dropbear_ed25519_host_key -D $ssh $pwopt -P /tmp/dropbear.pid &&
		echo "air: ssh on port 22"
fi

# The stock radio start, with ar_libre's arlink.ko in place of artosyn_sdio.ko
# and no daemon: the same chip firmware and config, picked the same way as
# boot_ar8030/boot_ar8030.sh does (rf_board 17 is the cx472 v1.1 board). The
# Nexus X5 (4722) has the Lite+'s chip firmware with its own config, both RF
# paths (the build adds it, as stock 18.21.17 has it).
if [ "$board_type" = 472 ]; then
	if [ "$rf_board" = 17 ]; then bb_cfg=bb_config_sky_cx472_v11.json; else bb_cfg=bb_config_sky_cx472.json; fi
	bb_fw=bb_demo_sky_cx472.img
elif [ "$board_type" = 4722 ]; then
	bb_cfg=bb_config_sky_cx4722.json
	bb_fw=bb_demo_sky_cx472.img
else
	bb_fw=bb_demo_sky_3v3.img
	bb_cfg=bb_config_sky.json
fi
echo -n /usrdata/fpv/boot_ar8030 > /sys/module/firmware_class/parameters/path

# Open8030, the open radio firmware, when open8030/always says so, with the
# board's own stock radio config ($bb_cfg): both are copied to one directory for
# the firmware loader. One image serves the Lite, the Lite+ and the Nexus X5 -
# their radio chips boot the same way (pins, pads, I/O domains), so their
# profiles are the same; the Nexus X5's two paths come from its config. If the
# copy fails the boot stays on stock's firmware. Remove the flag to go back.
if [ -e $air/open8030/always ] && { [ "$board_type" = 472 ] || [ "$board_type" = 482 ] || [ "$board_type" = 4722 ]; } &&
   [ -s $air/open8030/open8030.img ]; then
	mkdir -p /tmp/o8030 && cp $air/open8030/open8030.img /usrdata/fpv/boot_ar8030/$bb_cfg /tmp/o8030/ &&
		echo -n /tmp/o8030 > /sys/module/firmware_class/parameters/path && bb_fw=open8030.img &&
		echo "air: Open8030 radio firmware $(cat $air/open8030/version 2>/dev/null) ($bb_cfg)"
fi

# kestrel-air runs the Lite (482), the Lite+ (472) and the Nexus X5 (4722), as
# told apart by the stock board script (fpv_run_by_type.sh); any other board
# keeps stock. The board version says where a Nexus X5's camera is wired.
export KA_BOARD_TYPE=$board_type
export KA_BOARD_VER=$board_ver
case $board_type in
482|472|4722) ours=1 ;;
*) ours=0; echo "air: board type $board_type is not a Lite, Lite+ or Nexus X5" ;;
esac

# What the radio is loaded with, for fpvOS_usb's way back from bridge mode
# (usb/radio-start loads it again) and its board id (air/fpvos-usb).
printf 'board_type=%s\nradio_dir=%s\nradio_fw=%s\nradio_cfg=%s\n' "$board_type" \
	"$(cat /sys/module/firmware_class/parameters/path)" "$bb_fw" "$bb_cfg" > /tmp/air-radio

if [ $ours = 1 ] && [ -x $air/kestrel-air ] && insmod $air/arlink.ko fw_name=$bb_fw cfg_name=$bb_cfg; then
	echo "air: arlink $(cat $air/ar-libre.version 2>/dev/null)"
	arlink_up() {
		for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
			[ -e /dev/arlink0 ] && return 0
			sleep 1
		done
		return 1
	}
	if arlink_up; then
		echo "air: /dev/arlink0 after $i s"
	else
		# Once more, as fpvOS_usb's chip-load loads it: arlink.ko out, the
		# chip reset (when chip-load is there) and arlink.ko in again with the
		# same firmware and config.
		echo "air: NO /dev/arlink0 after 15 s: loading arlink.ko again"
		dmesg | grep -iE 'arlink|mmc0' | tail -n 8
		if [ -x $air/usb/chip-load ]; then
			$air/usb/chip-load "$(cat /sys/module/firmware_class/parameters/path)" $bb_fw $bb_cfg
		else
			rmmod arlink
			insmod $air/arlink.ko fw_name=$bb_fw cfg_name=$bb_cfg
		fi
		arlink_up && echo "air: /dev/arlink0 after loading arlink.ko again" ||
			echo "air: NO /dev/arlink0 after loading arlink.ko again"
	fi
	# Bridge mode, kept by fpvOS_usb until switched back to normal: the radio
	# is the USB host's, so no kestrel-air; the same switch as the updater's
	# (from a loaded chip, as verified live).
	if [ "$($air/fpvos-usb saved 2>/dev/null)" = bridge ]; then
		echo "air: bridge mode (saved): the AR8030 is on USB"
		$air/fpvos-usb mode bridge
		exit 0
	fi
	if [ ! -e /dev/arlink0 ]; then
		# No radio: kestrel-air would wait for it forever, with no link and
		# never exiting. The runner takes it as a crash: a reboot (which
		# resets the chip) under its count of reboots in a row, then up and
		# idle for ssh and the PC tool. Not stock's radio: arlink.ko has had
		# the chip, which stock's driver only takes from its boot ROM.
		$air/run-kestrel-air.sh no-radio &
		exit 0
	fi
	echo "air: kestrel-air $(cat $air/kestrel-air.version 2>/dev/null)"
	$air/run-kestrel-air.sh &
else
	# Not a Lite, Lite+ or Nexus X5, arlink.ko did not load (before it touches the chip),
	# or there is no kestrel-air: the stock radio driver, daemon and air app.
	echo "air: running the stock radio and air app"
	cd /usrdata/fpv/boot_ar8030 && ./boot_ar8030.sh $board_type $rf_board
	sleep 3
	telnetd &
	cd /usrdata/fpv
	./daemon_sdiov12 -i 1 &
	sleep 0.1
	./ar_ldyhs_sky --board_type $board_type --board_ver $board_ver &
	./ar_fpvhs_mp_service --hwver $HW_VER --board_type $board_type &
fi
