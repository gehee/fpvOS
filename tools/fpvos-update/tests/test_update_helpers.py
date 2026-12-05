# SPDX-License-Identifier: GPL-2.0-or-later
"""The AR9311 update helpers' "stock" and installed-system "clean" requests:
when the NAND command refuses, the services stopped for it start again (in
reverse order), so the unit is not left dark until a power cycle, and the
helper still fails with the command's status."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

BACKENDS = Path(__file__).resolve().parents[3] / 'br-external/package/fpvos-update/backends'

# backend -> (the services stopped, in order, the NAND command, the requests that stop them)
HELPERS = {
    'p1-gnd': (['S60kestrel-gnd', 'S46kestrel-state', 'S45ar9311-sd', 'S43factory'], 'fpvos-update', ('stock', 'clean')),
    'p1-goggle': (['S60kestrel-gnd', 'S46kestrel-state', 'S45ar9311-sd', 'S43factory'], 'fpvos-update', ('stock', 'clean')),
    'p1-air': (['S60kestrel-air', 'S45settings', 'S43factory'], 'fpvos-update', ('stock', 'clean')),
    'skyzone-steadydigital': (['S60kestrel-gnd', 'S46kestrel-state', 'S45ar9311-sd'], 'fpvos-update', ('stock', 'clean')),
    'ascent-vrx': (['S60kestrel-gnd', 'S46kestrel-state', 'S45ar9311-sd'], 'ar9311-nandctl', ('clean',)),
    'p1-aio': (['S60kestrel-air', 'S45settings', 'S43factory'], 'fpvos-update', ('stock', 'loader')),
}


class RestartAfterRefusal(unittest.TestCase):
    @staticmethod
    def call(nand, request):
        return f'{nand} nand {request}' if nand == 'fpvos-update' else f'{nand} {request}'

    def helper(self, backend, request, nand_rc, missing=()):
        """Run BACKEND's helper for REQUEST on an installed fpvOS, its NAND
        command exiting NAND_RC; init scripts in MISSING are absent. Returns
        the exit status and the calls made, in order."""
        services, nand, _ = HELPERS[backend]
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        calls = root / 'calls'
        (root / 'init.d').mkdir()
        for s in services:
            if s in missing: continue
            script = root / 'init.d' / s
            script.write_text(f'#!/bin/sh\necho "{s} $1" >> "{calls}"\necho "{s}: $1 said something"\n')
            script.chmod(0o755)
        tool = root / nand
        tool.write_text(f'#!/bin/sh\necho "{nand} $*" >> "{calls}"\necho "refused for a reason" >&2\nexit {nand_rc}\n')
        tool.chmod(0o755)
        (root / 'installed').write_text('0' * 64 + '\n')
        (root / 'nand-boot').touch()
        (root / 'proc/device-tree').mkdir(parents=True)
        (root / 'proc/device-tree/model').write_bytes(b'Caddx Ascent Gnd485 (AR9311)\0')
        (root / 'proc/mounts').write_text('rootfs / rootfs rw 0 0\n')
        text = (BACKENDS / backend / 'update-helper').read_text()
        for old, new in (('/etc/init.d/', f'{root}/init.d/'),
                         (f'/usr/sbin/{nand}', str(tool)),
                         ('/etc/fpvos-installed-sha256', str(root / 'installed')),
                         ('/etc/fpvos-nand-boot', str(root / 'nand-boot')),
                         ('/etc/fpvos-stock-bootstrap', str(root / 'no-stock-bootstrap')),
                         ('/run/fpvos-clean-boot', str(root / 'no-clean-boot')),
                         ('/run/fpvos-update', str(root / 'work')),
                         ('/proc/', f'{root}/proc/'),
                         ('/opt/kestrel', str(root / 'no-runtime'))):
            text = text.replace(old, new)
        text = text.replace('#!/bin/sh', '#!/bin/sh\nid() { echo 0; }\nmountpoint() { return 1; }', 1)
        script = root / 'helper'; script.write_text(text)
        r = subprocess.run(['sh', str(script), request], capture_output=True, text=True, timeout=30)
        made = calls.read_text().splitlines() if calls.exists() else []
        return r, made

    def test_a_refusal_restarts_what_was_stopped(self):
        for backend, (services, nand, requests) in HELPERS.items():
            for request in requests:
                with self.subTest(backend=backend, request=request):
                    r, made = self.helper(backend, request, 3)
                    self.assertEqual(r.returncode, 3, r.stderr)
                    self.assertEqual(made, [f'{s} stop' for s in services] + [self.call(nand, request)] +
                                     [f'{s} start' for s in reversed(services)])
                    # the refusal is the first (and only) thing said
                    self.assertEqual(r.stderr.strip().splitlines(), ['refused for a reason'])

    def test_success_leaves_them_stopped(self):
        for backend, (services, nand, requests) in HELPERS.items():
            for request in requests:
                with self.subTest(backend=backend, request=request):
                    r, made = self.helper(backend, request, 0)
                    # clean on an installed system restarts into clean mode (10)
                    self.assertEqual(r.returncode, 10 if request == 'clean' else 0, r.stderr)
                    self.assertEqual(made, [f'{s} stop' for s in services] + [self.call(nand, request)])

    def test_a_missing_or_failing_service_does_not_stop_the_restart(self):
        for backend, (services, nand, requests) in HELPERS.items():
            with self.subTest(backend=backend):
                gone = services[-1] if backend != 'ascent-vrx' else 'S46kestrel-state'
                # only the "stock" request (and ascent-vrx's clean) tolerates a missing script
                request = 'stock' if 'stock' in requests else 'clean'
                r, made = self.helper(backend, request, 4, missing=(gone,))
                self.assertEqual(r.returncode, 4, r.stderr)
                kept = [s for s in services if s != gone]
                self.assertEqual(made, [f'{s} stop' for s in kept] + [self.call(nand, request)] +
                                 [f'{s} start' for s in reversed(kept)])


if __name__ == '__main__':
    unittest.main()
