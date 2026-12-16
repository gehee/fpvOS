#!/bin/sh
# Runs kestrel-air, and gets the unit back to video if it dies.
#
# The camera pipeline cannot be started a second time until the unit reboots
# (OT_MPI_ISP_MemInit fails), so a crashed kestrel-air cannot just be run again:
# the unit reboots instead. At most 3 times in a row, so that a kestrel-air that
# crashes at once cannot make the unit reboot forever, which would also keep the
# Caddx PC tool from reflashing it. After that it stays up and idle, for ssh.
# A minute of running well resets the count. Stopping it on purpose (exit 0,
# SIGINT, SIGTERM, which is also how a reboot or a reflash ends it) does not
# reboot. What happened is also kept in $air/crash.log, which a reboot does not
# wipe, unlike /tmp/air.log.
#
# Heat protection's radio stage (kestrel-air's docs/architecture.md): a
# kestrel-air that exits with status 75 has written to $KA_THERMAL_HOLD the
# temperature to wait for. The radio's reset is held (arlink.ko out, GPIO7_3
# low, as fpvOS_usb's chip-load pulses it; the board has no switch for its
# supply), kestrel-air --thermal-wait reads the SoC until it is below that,
# keeping the 110 C reboot, and the unit reboots: its camera cannot start in
# a second kestrel-air. Not a crash, so not counted.
#
# `run-kestrel-air.sh no-radio` (start.sh, when /dev/arlink0 did not appear
# even after arlink.ko was loaded again): kestrel-air is not run, and the unit
# reboots as if it had crashed, under the same count.
air=/usrdata/fpv/air
count=$air/crashes
log=$air/crash.log
max=3
hold=/tmp/air-thermal-hold
rst=59     # the AR8030's reset, GPIO7_3 (fpvOS_usb's boards/ascent-lite/chip-load)

note() {
	echo "air: $*" >> /tmp/air.log
	echo "up $(cut -d. -f1 /proc/uptime) s: $*" >> $log
}

cd $air
[ -f $log ] && [ "$(wc -c < $log)" -gt 20000 ] && tail -n 50 $log > $log.new && mv $log.new $log

if [ "$1" = no-radio ]; then
	note "no /dev/arlink0, even after loading arlink.ko again: no radio, so no kestrel-air"
else
	# "Running well" is a minute without exiting; the timer is dropped when it
	# exits.
	( sleep 60; echo 0 > $count ) &
	timer=$!

	start=$(cut -d. -f1 /proc/uptime)
	rm -f $hold
	# --imu wakes the unit's IMU and carries its samples in the video as SEI
	KA_THERMAL_HOLD=$hold LD_LIBRARY_PATH=$air/lib ./kestrel-air --imu
	rc=$?
	kill $timer 2>/dev/null
	up=$(( $(cut -d. -f1 /proc/uptime) - start ))
	note "kestrel-air exited, status $rc, after ${up} s"

	case $rc in 0|130|143) exit 0 ;; esac
	if [ $rc = 75 ] && [ -s $hold ]; then
		resume=$(cat $hold)
		note "heat: the radio held in reset until the SoC is below $resume C"
		! grep -q '^arlink ' /proc/modules || rmmod arlink || note "heat: arlink.ko would not unload"
		[ -d /sys/class/gpio/gpio$rst ] || echo $rst > /sys/class/gpio/export
		echo out > /sys/class/gpio/gpio$rst/direction && echo 0 > /sys/class/gpio/gpio$rst/value
		LD_LIBRARY_PATH=$air/lib ./kestrel-air --thermal-wait "$resume"
		note "heat: cool again: rebooting for the camera and the radio"
		echo 0 > $count
		sync
		reboot
		exit 0
	fi
fi

n=$(cat $count 2>/dev/null || echo 0)
if [ $n -ge $max ]; then
	note "$n reboots in a row without a good run: staying up, not rebooting again"
	sync
	exit 1
fi
echo $((n + 1)) > $count
note "rebooting ($((n + 1)) of $max)"
sync
reboot
