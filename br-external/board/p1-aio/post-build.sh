#!/bin/sh
# P1 AIO: the root is a read-only squashfs, so mount points must be in it:
# /factory, and /ram, where /sbin/init copies the root to run from RAM.
set -eu
mkdir -p "$TARGET_DIR/factory" "$TARGET_DIR/ram"
