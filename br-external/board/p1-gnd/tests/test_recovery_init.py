#!/usr/bin/env python3
"""The embedded recovery's init (fpvos-recovery) on a NAND boot: the bundle the
NAND helper read is hashed and deleted before the root is unpacked beside it,
so a P1 ground unit never holds both in RAM, and the hash still names the
installed bundle."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

INIT = Path(__file__).resolve().parents[3] / 'package/fpvos-recovery/src/init'


class NandBoot(unittest.TestCase):
    def boot(self, root_name, helper_ok=True):
        """Run init's NAND-boot part against stubs: the helper leaves BUNDLE at
        /run/fpvos-update/boot.fwu and the root image ROOT_NAME, as p1-air's
        nand.c does. Returns the temporary root and the log."""
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        r = Path(temp.name)
        for d in ('run/fpvos-update', 'run/fpvos-root', 'etc', 'newroot'):
            (r / d).mkdir(parents=True)
        (r / 'etc/fpvos-recovery-root').write_text(root_name + '\n')
        self.bundle = b'FPVOSUP1 the installed bundle'
        image = (b'H' * 64 if root_name.endswith('.uboot') else b'') + b'compressed root'
        text = INIT.read_text()
        text = text[text.index('# The main root at /newroot'):]
        for old, new in (('/usr/sbin/ar9311-nandctl boot', 'nandctl'),
                         ('exec switch_root -c /dev/console /newroot /sbin/init', 'echo switched >> "$R/log"; exit 0'),
                         ('exec /sbin/init', 'echo recovery >> "$R/log"; exit 0'),
                         ('/newroot', '$R/newroot'), ('/run/', '$R/run/'),
                         ('/etc/fpvos-recovery-root', '$R/etc/fpvos-recovery-root'),
                         ('/lower', '$R/lower'), ('/overlay', '$R/overlay')):
            text = text.replace(old, new)
        stubs = f'''
R="{r}"
mount() {{ :; }}
umount() {{ :; }}
nandctl() {{
    {'' if helper_ok else 'return 1'}
    printf '%s' "{self.bundle.decode()}" > "$R/run/fpvos-update/boot.fwu"
    printf '%s' "{image.decode('latin-1')}" > "$R/run/fpvos-root/{root_name}"
}}
gzip() {{
    # what is still in RAM while the root is unpacked
    for f in "$R/run/fpvos-update/boot.fwu" "$R/run/fpvos-root/{root_name}"; do
        [ ! -e "$f" ] || echo "held ${{f#$R/}}" >> "$R/log"
    done
    cat "$2"
}}
cpio() {{
    cat > "$R/unpacked"
    mkdir -p sbin usr/sbin etc
    printf '#!/bin/sh\\n' > sbin/init; printf '#!/bin/sh\\n' > usr/sbin/fpvos-update-service
    chmod 755 sbin/init usr/sbin/fpvos-update-service
}}
'''
        if not shutil.which('sha256sum'):
            stubs += 'sha256sum() { shasum -a 256 "$@"; }\n'
        script = r / 'init'; script.write_text('#!/bin/sh\n' + stubs + text)
        shell = shutil.which('bash') or 'sh'     # busybox ash on the unit; pipefail
        p = subprocess.run([shell, str(script)], capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        log = (r / 'log').read_text().splitlines() if (r / 'log').exists() else []
        return r, log

    def test_the_bundle_is_gone_before_the_unpack_and_its_hash_kept(self):
        for name in ('rootfs.cpio.gz', 'rootfs.cpio.uboot'):
            with self.subTest(root=name):
                r, log = self.boot(name)
                self.assertEqual(log, ['switched'])
                self.assertEqual((r / 'unpacked').read_bytes(), b'compressed root')
                self.assertEqual((r / 'newroot/etc/fpvos-installed-sha256').read_text().strip(),
                                 hashlib.sha256(self.bundle).hexdigest())

    def test_a_refused_boot_still_enters_usb_recovery(self):
        r, log = self.boot('rootfs.cpio.gz', helper_ok=False)
        self.assertEqual(log, ['recovery'])
        self.assertTrue((r / 'run/fpvos-clean-boot').exists())


if __name__ == '__main__':
    unittest.main()
