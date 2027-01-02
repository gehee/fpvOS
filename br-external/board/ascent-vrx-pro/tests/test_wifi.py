#!/usr/bin/env python3
"""fpvos-wifi keeps the access point's clients off SSH and the USB link."""
from pathlib import Path
import ipaddress
import os
import re
import subprocess
import tempfile
import time
import unittest

BOARD = Path(__file__).resolve().parents[1]
WIFI = BOARD / 'rootfs-overlay/usr/sbin/fpvos-wifi'

# A stand-in iptables: -C answers from the rules inserted so far, -I records
# one (or fails, with FAIL_INSERT set); every call is logged.
FAKE = r'''#!/bin/sh
echo "$*" >> "$LOG"
op=$1; shift
case $op in
    -C) grep -qxF -- "$*" "$RULES" 2>/dev/null ;;
    -I) [ -z "$FAIL_INSERT" ] || exit 1; echo "$*" >> "$RULES" ;;
    *) exit 2 ;;
esac
'''


class Guard(unittest.TestCase):
    def setUp(self):
        self.text = WIFI.read_text()
        rules = re.search(r"^GUARD_RULES='.*?'\n", self.text, re.S | re.M).group(0)
        guard = re.search(r'^guard\(\) \{\n.*?^\}\n', self.text, re.S | re.M).group(0)
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup); self.d = Path(temp.name)
        # wlan0's IPv6 switch, a file here instead of the host's own.
        self.v6 = self.d / 'disable_ipv6'
        v6 = '/proc/sys/net/ipv6/conf/wlan0/disable_ipv6'
        self.assertIn(v6, guard)
        guard = guard.replace(v6, str(self.v6))
        (self.d / 'bin').mkdir()
        (self.d / 'guard.sh').write_text(rules + guard + 'guard\n')

    def run_guard(self, iptables=True, **env):
        fake = self.d / 'bin/iptables'
        if iptables:
            fake.write_text(FAKE); fake.chmod(0o755)
        else:
            fake.unlink(missing_ok=True)
        e = dict(os.environ, PATH=f'{self.d}/bin:/usr/bin:/bin', LOG=str(self.d / 'log'), RULES=str(self.d / 'rules'), **env)
        return subprocess.run(['sh', str(self.d / 'guard.sh')], env=e).returncode

    def rules(self):
        path = self.d / 'rules'
        return path.read_text().splitlines() if path.exists() else []

    def test_drops_ssh_and_the_usb_link_from_wlan0(self):
        self.assertEqual(self.run_guard(), 0)
        self.assertEqual(self.rules(), ['INPUT -i wlan0 -d 192.168.3.0/24 -j DROP',
                                        'INPUT -i wlan0 -p tcp --dport 22 -j DROP'])

    def test_a_second_start_adds_nothing(self):
        self.assertEqual(self.run_guard(), 0)
        self.assertEqual(self.run_guard(), 0)
        self.assertEqual(len(self.rules()), 2)

    def test_failure_is_reported(self):
        self.assertNotEqual(self.run_guard(FAIL_INSERT='1'), 0)
        self.assertNotEqual(self.run_guard(iptables=False), 0)

    def test_turns_ipv6_off_on_wlan0(self):
        # The rules are IPv4 only (no ip6tables in this kernel).
        self.v6.write_text('0\n')
        self.assertEqual(self.run_guard(), 0)
        self.assertEqual(self.v6.read_text().strip(), '1')

    def test_a_kernel_without_ipv6_needs_nothing_turned_off(self):
        self.assertEqual(self.run_guard(), 0)
        self.assertFalse(self.v6.exists())

    @unittest.skipIf(os.geteuid() == 0, 'root writes a read-only file anyway')
    def test_ipv6_that_cannot_be_turned_off_is_a_failure(self):
        self.v6.write_text('0\n'); self.v6.chmod(0o444)
        self.assertNotEqual(self.run_guard(), 0)

    def test_the_rules_cover_the_address_dropbear_listens_on(self):
        args = re.search(r'^DROPBEAR_ARGS="-p ([0-9.]+):22"$',
                         (BOARD / 'rootfs-overlay/etc/default/dropbear').read_text(), re.M).group(1)
        usb = re.search(r'-d ([0-9./]+) -j DROP', self.text).group(1)
        self.assertIn(ipaddress.ip_address(args), ipaddress.ip_network(usb))
        self.assertIn('192.168.3.1', (BOARD / 'rootfs-overlay/etc/init.d/S30usbgadget').read_text())


class Start(unittest.TestCase):
    def test_guard_comes_before_the_ap_and_stops_it_on_failure(self):
        text = WIFI.read_text()
        radio, start = function(text, 'radio_on'), function(text, 'start')
        # Both ways bring the chip up in radio_on, guarded, before anything else of theirs.
        self.assertLess(start.index('radio_on ||'), start.index('ifconfig wlan0 $ADDR'))
        self.assertLess(start.index('radio_on ||'), start.index('hostapd -B'))
        join = function(text, 'join')
        self.assertLess(join.index('radio_on ||'), join.index('wpa_supplicant -B'))
        guard = radio.index('guard ||')
        # Before wlan0 first comes up, which gives it its IPv6 link-local address.
        self.assertLess(guard, radio.index('ifconfig wlan0 up'))
        self.assertIn('stop; return 1', radio[guard:radio.index('\n', guard)])


def function(text, name):
    """A function of the script: a one-liner, or up to its closing brace."""
    n = re.escape(name)
    return re.search(rf'^{n}\(\) \{{ [^\n]*\}}\n|^{n}\(\) \{{\n.*?^\}}\n', text, re.S | re.M).group(0)


class Identity(unittest.TestCase):
    """/etc/fpvos/wifi-ap is read as text, as kestrel reads it, never run."""

    def setUp(self):
        text = WIFI.read_text()
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup); self.d = Path(temp.name)
        (self.d / 'bin').mkdir()
        (self.d / 'address').write_text('00:11:22:33:ee:ff\n')
        body = ''.join(function(text, n) for n in
                       ('log', 'ident_key', 'ssid_ok', 'passphrase_ok', 'identity'))
        body = body.replace('/sys/class/net/wlan0/address', str(self.d / 'address'))
        (self.d / 'identity.sh').write_text(
            f'IDENT="$1"\n{body}identity\nprintf "%s\\n%s\\n" "$SSID" "$PASSPHRASE" > "$2"\n')
        # A command named after a word that must never run.
        for name in ('Goggle', 'touch'):
            p = self.d / 'bin' / name
            p.write_text(f'#!/bin/sh\necho ran > "{self.d}/ran-{name}"\n'); p.chmod(0o755)
        self.ident = self.d / 'etc/fpvos/wifi-ap'

    def identity(self, content=None):
        if content is not None:
            self.ident.parent.mkdir(parents=True, exist_ok=True)
            self.ident.write_bytes(content.encode() if isinstance(content, str) else content)
        out = self.d / 'out'
        r = subprocess.run(['sh', str(self.d / 'identity.sh'), str(self.ident), str(out)],
                           env=dict(os.environ, PATH=f'{self.d}/bin:/usr/bin:/bin', LC_ALL='C'),
                           capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.log = r.stdout.decode()
        self.assertEqual(list(self.d.glob('ran-*')), [], 'the file was run as shell')
        ssid, passphrase = out.read_bytes().decode().split('\n')[:2]
        return ssid, passphrase

    def test_first_start_writes_the_default(self):
        self.assertEqual(self.identity(), ('fpvOS-EEFF', '12345678'))
        self.assertEqual(self.ident.read_text(), 'SSID=fpvOS-EEFF\nPASSPHRASE=12345678\n')
        self.assertEqual(self.ident.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.log, '')

    def test_an_edited_file_is_taken_as_written(self):
        content = 'SSID=My Goggle\nPASSPHRASE=a $HOME `touch x` $(touch y) ;|&\\"\'\n'
        self.assertEqual(self.identity(content),
                         ('My Goggle', 'a $HOME `touch x` $(touch y) ;|&\\"\''))
        self.assertEqual(self.ident.read_text(), content)        # left alone
        self.assertEqual(self.log, '')

    def test_the_first_line_of_each_wins_as_in_kestrel(self):
        self.assertEqual(self.identity('# x\nSSID=one\nSSID=two\nPASSPHRASE=abcdefgh\n'),
                         ('one', 'abcdefgh'))

    def test_an_empty_file_is_written_afresh(self):
        self.assertEqual(self.identity(''), ('fpvOS-EEFF', '12345678'))
        self.assertEqual(self.ident.read_text(), 'SSID=fpvOS-EEFF\nPASSPHRASE=12345678\n')
        self.assertIn('no usable SSID', self.log)
        self.assertIn('no usable PASSPHRASE', self.log)

    def test_a_damaged_file_is_written_afresh(self):
        self.assertEqual(self.identity(b'\x00\xff\x13garbage'), ('fpvOS-EEFF', '12345678'))

    def test_only_the_unusable_value_is_replaced(self):
        self.assertEqual(self.identity('SSID=Mine\nPASSPHRASE=1234567\n'), ('Mine', '12345678'))
        self.assertEqual(self.ident.read_text(), 'SSID=Mine\nPASSPHRASE=12345678\n')
        self.assertNotIn('SSID (', self.log)
        self.assertIn('no usable PASSPHRASE', self.log)

    def test_ssid_length_in_bytes(self):
        self.assertEqual(self.identity(f'SSID={"x" * 32}\nPASSPHRASE=12345678\n')[0], 'x' * 32)
        self.assertEqual(self.identity(f'SSID={"x" * 33}\nPASSPHRASE=12345678\n')[0], 'fpvOS-EEFF')
        self.assertEqual(self.identity('SSID=Gögglé\nPASSPHRASE=12345678\n')[0], 'Gögglé')
        self.assertEqual(self.identity(f'SSID={"é" * 17}\nPASSPHRASE=12345678\n')[0], 'fpvOS-EEFF')
        self.assertEqual(self.identity('SSID=\nPASSPHRASE=12345678\n')[0], 'fpvOS-EEFF')
        self.assertEqual(self.identity('SSID=a\tb\nPASSPHRASE=12345678\n')[0], 'fpvOS-EEFF')

    def test_passphrase_is_8_to_63_printable_ascii(self):
        p63, p64 = '~' * 63, ' ' * 64
        self.assertEqual(self.identity(f'SSID=s\nPASSPHRASE={p63}\n')[1], p63)
        self.assertEqual(self.identity(f'SSID=s\nPASSPHRASE={p64}\n')[1], '12345678')
        self.assertEqual(self.identity('SSID=s\nPASSPHRASE=pässwörd\n')[1], '12345678')
        self.assertEqual(self.identity('SSID=s\r\nPASSPHRASE=12345678\r\n'), ('fpvOS-EEFF', '12345678'))

    def test_nothing_sources_the_file(self):
        self.assertNotRegex(WIFI.read_text(), r'(^|[;&|]\s*)\.\s+"?\$IDENT|source\s')

    def test_hostapd_conf_carries_the_values_verbatim(self):
        start = function(WIFI.read_text(), 'start')
        heredoc = re.search(r'^    cat > "\$RUN/hostapd.conf" <<EOF\n.*?^EOF\n', start, re.S | re.M).group(0)
        (self.d / 'run').mkdir()
        script = self.d / 'conf.sh'
        script.write_text('RUN="$1"; SSID="$2"; PASSPHRASE="$3"; ch=11\n' + heredoc)
        ssid, passphrase = 'My `touch a` Goggle', 'x$(touch b)$HOME;#'
        subprocess.run(['sh', str(script), str(self.d / 'run'), ssid, passphrase], check=True,
                       env=dict(os.environ, PATH=f'{self.d}/bin:/usr/bin:/bin'))
        conf = (self.d / 'run/hostapd.conf').read_text().splitlines()
        self.assertIn(f'ssid={ssid}', conf)
        self.assertIn(f'wpa_passphrase={passphrase}', conf)
        self.assertIn('channel=11', conf)
        self.assertIn('ap_isolate=1', conf)   # phones reach the goggle, not one another
        self.assertEqual(list(self.d.glob('ran-*')), [])


class Join(unittest.TestCase):
    """fpvos-wifi join, whole, over stand-ins for the chip, wpa_supplicant and udhcpc."""

    # Runs until told to stop, its command line where the script looks for it.
    DAEMON = r"""( trap 'rm -rf "$D/proc/$P"; exit' TERM
  P=$(sh -c 'echo $PPID'); mkdir -p "$D/proc/$P"; echo "$NAME $ARGS" > "$D/proc/$P/cmdline"
  echo $P > "$D/ready"
  while [ -d "$D/proc" ]; do sleep 0.05; done ) > /dev/null 2>&1 &
i=0; while [ ! -e "$D/ready" ] && [ $i -lt 100 ]; do sleep 0.02; i=$((i + 1)); done; rm -f "$D/ready"
"""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup); self.d = Path(temp.name)
        self.addCleanup(self.stop_all)
        for d in ('bin', 'proc', 'run', 'etc', 'net', 'gpio/gpio105'):
            (self.d / d).mkdir(parents=True)
        (self.d / 'proc/modules').write_text('')
        text = WIFI.read_text()
        for a, b in (('/sys/class/net/wlan0', f'{self.d}/net/wlan0'), ('/sys/class/gpio', f'{self.d}/gpio'),
                     ('/proc/sys/net', f'{self.d}/none'), ('/proc/', f'{self.d}/proc/'), ('/etc/fpvos', f'{self.d}/etc'),
                     ('/run/fpvos-wifi', f'{self.d}/run'), ('/usr/sbin/fpvos-wifi-lease', f'{self.d}/bin/fpvos-wifi-lease')):
            self.assertIn(a, text)
            text = text.replace(a, b)
        (self.d / 'wifi').write_text(text)
        lease = (WIFI.parent / 'fpvos-wifi-lease').read_text()
        self.command('fpvos-wifi-lease', lease.replace('/run/fpvos-wifi', f'{self.d}/run').replace('/usr/sbin/fpvos-wifi ', f'sh {self.d}/wifi '))
        self.command('usleep', '#!/bin/sh\nsleep 0.005\n')
        # Keeps the rules in order, as INPUT has them.
        self.command('iptables', f'''#!/bin/sh
R="{self.d}/rules"; touch "$R"; op=$1; shift
case $op in
    -C) grep -qxF -- "$*" "$R" ;;
    -I) [ -z "$NO_ACCEPT" ] || [ "${{*%ACCEPT}}" = "$*" ] || exit 1; {{ echo "$*"; cat "$R"; }} > "$R.n" && mv "$R.n" "$R" ;;
    -D) grep -qxF -- "$*" "$R" || exit 1; grep -vxF -- "$*" "$R" > "$R.n"; mv "$R.n" "$R" ;;
esac
''')
        self.command('ifconfig', f'#!/bin/sh\necho "$*" >> "{self.d}/ifconfig.log"\n')
        self.command('modprobe', f'#!/bin/sh\nmkdir -p "{self.d}/net/wlan0"; echo "$1 1 0" > "{self.d}/proc/modules"\n')
        self.command('rmmod', f'#!/bin/sh\nrm -rf "{self.d}/net/wlan0"; : > "{self.d}/proc/modules"\n')
        self.command('pidof', f'#!/bin/sh\ncd "{self.d}/proc" && grep -l "^$1 " */cmdline 2>/dev/null | cut -d / -f 1\n')
        head = f'#!/bin/sh\nD="{self.d}"; ARGS="$*"\n'
        self.command('wpa_supplicant', head + 'NAME=wpa_supplicant\n[ -z "$WPA_FAILS" ] || exit 1\n'
                     'while [ "$1" != -f ]; do shift; done; printf "%b\\n" "$WPA_SAYS" > "$2"\n' + self.DAEMON)
        # Writes the pid file it is given, as dropbear does, and leaves it when killed.
        self.command('dropbear', head + 'NAME=dropbear\n[ -z "$SSH_FAILS" ] || exit 1\n'
                     'p=; for a; do [ "$p" != -P ] || echo 1 > "$a"; p=$a; done\n' + self.DAEMON)
        self.command('udhcpc', head + 'NAME=udhcpc\nexport interface=wlan0\n"$D/bin/fpvos-wifi-lease" deconfig\n'
                     '[ -n "$ip" ] || exit 1\n"$D/bin/fpvos-wifi-lease" bound\n' + self.DAEMON)

    def command(self, name, text):
        p = self.d / 'bin' / name
        p.write_text(text); p.chmod(0o755)

    def stop_all(self):
        for p in self.running():
            try:
                os.kill(int(p), 15)
            except ProcessLookupError:
                pass

    def running(self):
        return [p.name for p in (self.d / 'proc').iterdir() if p.is_dir()]

    def wifi(self, what, says='CTRL-EVENT-CONNECTED', ip='10.1.2.3', **env):
        e = dict(os.environ, PATH=f'{self.d}/bin:/usr/bin:/bin', LC_ALL='C', WPA_SAYS=says, ip=ip, subnet='255.255.255.0', **env)
        return subprocess.run(['sh', str(self.d / 'wifi'), what], env=e, capture_output=True, text=True, timeout=30)

    def network(self, text='SSID=Field\nPASSPHRASE=made up one\n'):
        (self.d / 'etc/wifi-join').write_text(text)

    def said(self):
        p = self.d / 'run/join'
        return p.read_text().strip() if p.exists() else None

    def off(self):
        self.assertEqual(self.running(), [])
        self.assertFalse((self.d / 'net/wlan0').exists())
        self.assertEqual((self.d / 'gpio/gpio105/value').read_text().strip(), '0')
        self.assertFalse((self.d / 'run/wpa.conf').exists())    # it holds the password
        self.assertFalse((self.d / 'run/wpa.log').exists())     # it names the network

    def test_joins_and_leaves(self):
        self.network()
        r = self.wifi('join')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.said(), 'joined 10.1.2.3')
        self.assertEqual(self.wifi('status').stdout.strip(), 'joined 10.1.2.3')
        self.assertEqual(len(self.running()), 2)
        self.assertIn('wlan0 10.1.2.3 netmask 255.255.255.0 up', (self.d / 'ifconfig.log').read_text())
        conf = self.d / 'run/wpa.conf'
        self.assertEqual(conf.stat().st_mode & 0o777, 0o600)
        # wpa_supplicant's log names the network: root's alone, as the password's file is
        self.assertEqual((self.d / 'run/wpa.log').stat().st_mode & 0o777, 0o600)
        self.assertNotIn('made up one', r.stdout + r.stderr)
        self.assertEqual(self.wifi('stop').returncode, 0)
        self.off()
        self.assertIsNone(self.said())
        self.assertEqual(self.wifi('status').stdout.strip(), 'off')

    def chip_fails(self, times):
        """The driver goes in, but the chip's firmware does not start: no wlan0, that many times."""
        (self.d / 'fails').write_text('x' * times)
        self.command('modprobe', f'''#!/bin/sh
echo "$1 1 0" > "{self.d}/proc/modules"; echo "$(cat "{self.d}/gpio/gpio105/value")" >> "{self.d}/tries"
f=$(cat "{self.d}/fails"); [ -z "$f" ] || {{ printf %s "${{f#x}}" > "{self.d}/fails"; exit 0; }}
mkdir -p "{self.d}/net/wlan0"
''')
        self.command('rmmod', f'''#!/bin/sh
echo out >> "{self.d}/tries"; rm -rf "{self.d}/net/wlan0"; : > "{self.d}/proc/modules"
''')

    def test_a_chip_that_does_not_start_is_switched_on_again(self):
        self.network()
        self.chip_fails(2)
        r = self.wifi('join')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.said(), 'joined 10.1.2.3')
        self.assertEqual((self.d / 'tries').read_text().split(), ['1', 'out', '1', 'out', '1'])

    def test_a_chip_that_never_starts_is_given_up(self):
        self.network()
        self.chip_fails(9)
        self.assertNotEqual(self.wifi('join').returncode, 0)
        self.assertEqual(self.said(), 'no-radio')
        self.assertEqual((self.d / 'tries').read_text().split(), ['1', 'out'] * 3)
        self.off()

    def test_joining_again_replaces_the_first(self):
        self.network(); self.wifi('join')
        first = set(self.running())
        self.network('SSID=Other\nOPEN=1\n')
        self.assertEqual(self.wifi('join', ip='10.9.9.9').returncode, 0)
        self.assertEqual(len(self.running()), 2)
        self.assertFalse(first & set(self.running()))
        self.assertEqual(self.said(), 'joined 10.9.9.9')

    KEY = 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIMadeUpMadeUpMadeUpMadeUpMadeUpMadeUpMadeUpMade'

    def rules(self):
        p = self.d / 'rules'
        return p.read_text().splitlines() if p.exists() else []

    def sshd(self):
        return [t for t in ((self.d / 'proc' / p / 'cmdline').read_text().strip() for p in self.running()) if t.startswith('dropbear')]

    def ssh_set(self, text):
        (self.d / 'etc/wifi-ssh').write_text(text)

    def no_ssh(self):
        self.assertEqual(self.sshd(), [])
        self.assertFalse([r for r in self.rules() if 'ACCEPT' in r])
        self.assertFalse((self.d / 'run/ssh').exists() or (self.d / 'run/ssh-keys').exists())
        self.assertFalse((self.d / 'run/dropbear.pid').exists())

    def test_ssh_is_off_unless_asked_for(self):
        self.network()
        for text in (None, '', f'KEY={self.KEY}\n', f'ON=0\nKEY={self.KEY}\n'):
            with self.subTest(text):
                if text is not None:
                    self.ssh_set(text)
                self.assertEqual(self.wifi('join').returncode, 0)
                self.no_ssh()

    def test_ssh_takes_one_key_on_the_joined_address_alone(self):
        self.network(); self.ssh_set(f'ON=1\nKEY={self.KEY}\n')
        self.assertEqual(self.wifi('join').returncode, 0)
        keys = self.d / 'run/ssh-keys'
        # -P: a pid file of its own, not the USB link's server's /var/run/dropbear.pid
        self.assertEqual(self.sshd(), [f'dropbear -R -s -D {keys} -P {self.d}/run/dropbear.pid -p 10.1.2.3:22'])
        self.assertEqual((keys / 'authorized_keys').read_text(), self.KEY + '\n')
        self.assertEqual((keys.stat().st_mode & 0o777, (keys / 'authorized_keys').stat().st_mode & 0o777), (0o700, 0o600))
        self.assertTrue((self.d / 'run/dropbear.pid').exists())
        # Before the rule that drops port 22, and for this address only; both drops still there.
        self.assertEqual(self.rules()[0], 'INPUT -i wlan0 -d 10.1.2.3 -p tcp --dport 22 -j ACCEPT')
        self.assertEqual(sorted(self.rules()[1:]), ['INPUT -i wlan0 -d 192.168.3.0/24 -j DROP', 'INPUT -i wlan0 -p tcp --dport 22 -j DROP'])
        # Asked again: nothing started twice, and whoever is logged in stays.
        before = set(self.running())
        self.assertEqual(self.wifi('ssh').returncode, 0)
        self.assertEqual((set(self.running()), len(self.rules())), (before, 3))
        # Switched off while joined: gone, the network stays. And on again.
        self.ssh_set(f'KEY={self.KEY}\n')
        self.wifi('ssh'); self.wait_ssh(0); self.no_ssh()
        self.assertEqual(self.said(), 'joined 10.1.2.3')
        self.ssh_set(f'ON=1\nKEY={self.KEY}\n'); self.wifi('ssh')
        self.assertEqual(len(self.sshd()), 1)
        self.wifi('stop'); self.wait_ssh(0); self.no_ssh()

    def wait_ssh(self, n):
        for _ in range(100):
            if len(self.sshd()) == n:
                return
            time.sleep(0.02)

    def test_ssh_follows_the_address(self):
        self.network(); self.ssh_set(f'ON=1\nKEY={self.KEY}\n'); self.wifi('join')
        def lease(what, ip):
            e = dict(os.environ, PATH=f'{self.d}/bin:/usr/bin:/bin', interface='wlan0', ip=ip)
            subprocess.run([str(self.d / 'bin/fpvos-wifi-lease'), what], env=e, check=True, capture_output=True)
        lease('renew', '10.1.2.9'); self.wait_ssh(1)
        self.assertTrue(self.sshd()[0].endswith(' -p 10.1.2.9:22'))
        self.assertEqual([r for r in self.rules() if 'ACCEPT' in r], ['INPUT -i wlan0 -d 10.1.2.9 -p tcp --dport 22 -j ACCEPT'])
        lease('deconfig', ''); self.wait_ssh(0); self.no_ssh()

    def test_ssh_not_without_a_key_that_is_one(self):
        self.network()
        for key in ('', 'made up', 'ssh-ed25519', f'command="x" {self.KEY}', f'{self.KEY} a note', self.KEY + '$(id)',
                    '-----BEGIN OPENSSH PRIVATE KEY-----'):
            with self.subTest(key):
                self.ssh_set(f'ON=1\nKEY={key}\n')
                self.assertEqual(self.wifi('join').returncode, 0)   # the network all the same
                self.no_ssh()

    def test_ssh_that_cannot_be_had_leaves_nothing_open(self):
        self.network(); self.ssh_set(f'ON=1\nKEY={self.KEY}\n')
        for given in (dict(SSH_FAILS='1'), dict(NO_ACCEPT='1')):
            with self.subTest(given):
                self.assertEqual(self.wifi('join', **given).returncode, 0)
                self.wait_ssh(0); self.no_ssh()

    def test_the_access_point_never_has_ssh(self):
        start = function(WIFI.read_text(), 'start')
        self.assertIn('ssh_close', start)
        self.assertNotIn('ssh_wifi', start)

    def test_what_went_wrong_is_said_and_wifi_is_off(self):
        cases = (('wrong-password', dict(says='CTRL-EVENT-SSID-TEMP-DISABLED id=0 ssid="Field" auth_failures=1 duration=10 reason=WRONG_KEY')),
                 ('wrong-password', dict(says='WPA: 4-Way Handshake failed - pre-shared key may be incorrect')),
                 ('not-found', dict(says='CTRL-EVENT-NETWORK-NOT-FOUND ')), ('no-address', dict(ip='')),
                 ('usb-address', dict(ip='192.168.3.40')), ('no-radio', dict(WPA_FAILS='1')))
        self.network()
        for word, given in cases:
            with self.subTest(word):
                self.assertNotEqual(self.wifi('join', **given).returncode, 0)
                self.assertEqual(self.said(), word)
                self.off()

    def test_a_network_that_cannot_be_one_is_not_tried(self):
        for text, word in (('', 'no-name'), ('SSID=\nPASSPHRASE=12345678\n', 'no-name'), (f'SSID={"x" * 33}\nOPEN=1\n', 'no-name'),
                           ('SSID=Field\n', 'no-password'), ('SSID=Field\nPASSPHRASE=short\n', 'no-password')):
            with self.subTest(text):
                self.network(text)
                self.assertNotEqual(self.wifi('join').returncode, 0)
                self.assertEqual(self.said(), word)
                self.assertEqual(self.running(), [])

    def test_the_usb_links_addresses_are_never_set(self):
        self.network(); self.wifi('join', ip='192.168.3.1')
        self.assertNotIn('192.168.3.', (self.d / 'ifconfig.log').read_text())

    def test_the_lease_script_sets_no_route_and_no_dns(self):
        lease = (WIFI.parent / 'fpvos-wifi-lease').read_text()
        code = '\n'.join(l for l in lease.splitlines() if not l.lstrip().startswith('#'))
        for word in ('route', 'resolv', '$router', '$dns'):
            self.assertNotIn(word, code)
        self.assertTrue(os.access(WIFI.parent / 'fpvos-wifi-lease', os.X_OK))

    def test_wpa_conf_takes_any_name_and_password_as_written(self):
        body = function(WIFI.read_text(), 'wpa_conf')
        script = self.d / 'conf.sh'
        script.write_text(body + 'wpa_conf "$1" "$2" "$3"\n')
        def conf(*args):
            return subprocess.run(['sh', str(script), *args], capture_output=True, check=True).stdout.decode().split('\n')
        name, password = 'Gögg "x" `id` $(id)', '%s "q" \\n $HOME `id`#'
        c = conf(name, password, '')
        self.assertIn('    ssid=' + name.encode().hex(), c)
        self.assertIn(f'    psk="{password}"', c)
        self.assertIn('    key_mgmt=WPA-PSK', c)
        c = conf('Open', 'ignored here', '1')
        self.assertIn('    key_mgmt=NONE', c)
        self.assertFalse([l for l in c if 'psk' in l])


if __name__ == '__main__':
    unittest.main()
