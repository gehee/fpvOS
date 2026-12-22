#!/bin/sh
# All writable state is quiesced before touching the inactive UBI volume.
# One script for the AR9311 NAND receivers (the SteadyDigital, and the Draco
# through a link to this file). The board's own values - USB_*, STOCK_PROCESSES -
# are its bootstrap-ram.env, which embed-bootstrap.py puts right under the
# first line when it packs this as prepare.sh.
set -eu
work=${1:?}
mode=${2:?}
case "$work" in /tmp/fpvos-bootstrap.*) ;; *) exit 1;; esac
[ "$0" = "$work/prepare.sh" ]
[ "$mode" = update ]
root=$work/root
PATH=$root/bin:$root/usr/sbin:$root/usr/libexec
export PATH
exec >"$work/bootstrap.log" 2>&1
for process in $STOCK_PROCESSES; do
    ! pidof "$process" >/dev/null || { echo "Unexpected stock application: $process"; exit 1; }
done
# Only the normal early clean boot is supported, before stock starts media.
for binding in /sys/kernel/config/usb_gadget/*/UDC; do
    [ ! -e "$binding" ] || [ -z "$(cat "$binding")" ] || exit 1
done
# Stock mounts a card in the slot before the clean-mode hook (rcS's mdev -s):
# a busy card must stop preparation; never hide it with a lazy/forced unmount.
if mountpoint -q /tmp/sdcard; then
    umount /tmp/sdcard || { echo "SD card is busy; clean-mode preparation stopped"; exit 1; }
fi
for mount in /tmp/usrlog /factory /usrdata; do
    ! mountpoint -q "$mount" || umount "$mount"
done
sync
# An install holds the bundle three times (as sent, the installer's own, and
# its images or what it reads back from flash): 61 MB of a 20 MB bundle, over
# what stock's /tmp takes (half of its 148 MB, some 10 MB of it in use).
mount -t tmpfs -o remount,size=75% tmpfs /tmp || echo "/tmp keeps its size: a large bundle may not fit"
if [ ! -d /sys/kernel/config/usb_gadget ]; then mount -t configfs none /sys/kernel/config; fi
gadget=/sys/kernel/config/usb_gadget/fpvos-bootstrap
mkdir "$gadget"
echo 0x1d6b >"$gadget/idVendor"
echo 0x0104 >"$gadget/idProduct"
echo 0x0200 >"$gadget/bcdUSB"
echo 0xef >"$gadget/bDeviceClass"
echo 0x02 >"$gadget/bDeviceSubClass"
echo 0x01 >"$gadget/bDeviceProtocol"
mkdir -p "$gadget/strings/0x409" "$gadget/configs/c.1/strings/0x409"
echo "$USB_MANUFACTURER" >"$gadget/strings/0x409/manufacturer"
echo "$USB_PRODUCT" >"$gadget/strings/0x409/product"
echo "$USB_SERIAL" >"$gadget/strings/0x409/serialnumber"
echo 'RAM recovery' >"$gadget/configs/c.1/strings/0x409/configuration"
echo 250 >"$gadget/configs/c.1/MaxPower"
mkdir "$gadget/functions/rndis.usb0" "$gadget/functions/acm.usb0"
echo "$USB_DEVICE_MAC" >"$gadget/functions/rndis.usb0/dev_addr"
echo "$USB_HOST_MAC" >"$gadget/functions/rndis.usb0/host_addr"
ln -s "$gadget/functions/rndis.usb0" "$gadget/configs/c.1/rndis.usb0"
ln -s "$gadget/functions/acm.usb0" "$gadget/configs/c.1/acm.usb0"
echo 8000000.usb >"$gadget/UDC"
ip address add 192.168.3.1/24 dev usb0
ip link set usb0 up
# Stock SSH is retained for diagnostics with its existing credentials/host key;
# one stock already started is left as it is.
if ! pidof dropbear >/dev/null; then /bin/dropbear; fi
mount --bind /dev "$root/dev"
mount --bind /proc "$root/proc"
mount --bind /sys "$root/sys"
: >"$root/run/fpvos-clean-boot"
# Nothing else here respawns the receiver: a framing error, a stalled frame or
# a hangup ends one, and the next takes the port a second later.
exec chroot "$root" /bin/sh -c 'PATH=/bin:/usr/sbin:/usr/libexec; export PATH; while :; do /usr/sbin/fpvos-update receive /dev/ttyGS0 /run/fpvos-update /usr/libexec/fpvos-update-backend; sleep 1; done'
