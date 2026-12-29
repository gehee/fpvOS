#!/bin/sh
# Initial entry, sourced by stock's consumed one-shot clean flag.
set -eu
[ "${upgrade_mode:-}" = web ]
[ "${flagfile:-}" = /usrdata/sirius-clean-system-flag ]
[ ! -e "$flagfile" ]
case "$(tr '\000' ' ' </proc/$$/cmdline)" in */etc/init.d/start_clean_system.sh*) ;; *) exit 1;; esac
packed=/usrdata/fpvos-update.xz
if [ -f "$packed" ]; then
    # /usrdata is 6 MB, and stock with its logs can leave less than the whole
    # installer needs: packed, it is unpacked in RAM, where it runs from anyway.
    umask 077
    work=$(mktemp -d /tmp/fpvos-bootstrap.XXXXXX)
    xz -dc "$packed" >"$work/fpvos-update"
    chmod 700 "$work/fpvos-update"
    rm -f "$packed" /usrdata/fpvos-bootstrap.sh
    sync
    cd "$work"
    exec "$work/fpvos-update" bootstrap --ram "$work" update
fi
chmod 700 /usrdata/fpvos-update
export FPVOS_BOOTSTRAP_HOOK=stock-clean
exec /usrdata/fpvos-update bootstrap
