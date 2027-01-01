#!/usr/bin/env python3
"""The TinkerGlass mod's host tests, as its own CI runs them.

    host-tests.py MOD_CHECKOUT SDK_CHECKOUT

Reads the step "Run host C unit tests" of the mod's .github/workflows/ci.yml
and runs every test in it, several at a time: the list stays the mod's own.
Each test is a "cc" line, what it needs before it (a folder, a library, the
loop around it) and what follows, up to the next one, in a folder of its own;
variables set between them hold for all. Fails if one fails, or if the step holds none.
"""
import concurrent.futures
import os
import re
import subprocess
import sys
import tempfile

import yaml

STEP = "Run host C unit tests"


def split(script):
    """(variable lines, [(name, commands)]) of the step's script."""
    variables, tests = [], []
    depth = 0           # inside a for, while or if
    preparing = False   # the last test has no program yet: a folder, a loop's head, a library
    for line in script.replace("\\\n", " ").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if not depth and re.match(r"[A-Za-z_]+=", line):
            variables.append(line)
            continue
        opens = re.match(r"(for|while|if)\b", line)
        compiles = line.startswith("cc ")
        if not depth and not preparing and (opens or compiles or line.startswith("mkdir ")):
            tests.append(["", []])
            preparing = True
        if not tests:
            sys.exit(f"host-tests: a command before the first test: {line}")
        tests[-1][1].append(line)
        if compiles and " -shared " not in line:
            tests[-1][0] = os.path.basename(re.search(r" -o (\S+)", line).group(1))
            preparing = False
        if opens:
            depth += 1
        if re.match(r"(done|fi)\b", line) or (opens and re.search(r";\s*(done|fi)$", line)):
            depth -= 1
    return variables, tests


def main():
    mod, sdk = (os.path.abspath(p) for p in sys.argv[1:3])
    with open(os.path.join(mod, ".github/workflows/ci.yml"), encoding="utf-8") as f:
        jobs = yaml.safe_load(f)["jobs"].values()
    scripts = [s["run"] for j in jobs for s in j.get("steps", []) if s.get("name") == STEP]
    if len(scripts) != 1:
        sys.exit(f'host-tests: {len(scripts)} steps named "{STEP}" in the mod\'s CI, not one')
    variables, tests = split(scripts[0])
    if not tests:
        sys.exit("host-tests: the step holds no tests")

    with tempfile.TemporaryDirectory() as tmp:
        def run(test):
            name, commands = test
            own = tempfile.mkdtemp(dir=tmp)
            text = "\n".join(variables + commands)
            text = text.replace("-Itinkerglass/", f"-I{sdk}/").replace("/tmp/", own + "/")
            done = subprocess.run(["bash", "-euo", "pipefail", "-c", text], cwd=mod, text=True, errors="replace",
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            return name, done.returncode, done.stdout

        failed = 0
        with concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as pool:
            for done in concurrent.futures.as_completed([pool.submit(run, t) for t in tests]):
                name, code, output = done.result()
                print(f"{'ok  ' if code == 0 else 'FAIL'}  {name}", flush=True)
                if code:
                    failed += 1
                    print("\n".join(output.splitlines()[-30:]))
    print(f"host tests: {len(tests) - failed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
