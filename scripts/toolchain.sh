#!/bin/bash
# Prebuilt cross toolchains. A board's binutils, gcc and C library are built
# once, with Buildroot's own recipes (`make sdk`), packed in a tarball and
# reused by every board that would build the very same toolchain, as an
# external toolchain - instead of each board building its own (2-4 minutes).
#
#   scripts/toolchain.sh use OUTPUT       switch a board output, just configured
#                                         by its defconfig, to its prebuilt toolchain
#   scripts/toolchain.sh spec OUTPUT      what its toolchain is made of
#   scripts/toolchain.sh name OUTPUT      the tarball's name
#   scripts/toolchain.sh build OUTPUT     build that tarball into $TOOLCHAIN_DIR
#   scripts/toolchain.sh publish [NAME..] release tarballs on GitHub ($TOOLCHAIN_REPO, with gh)
#                                         and list them in br-external/toolchains/toolchain.hash
#
# Nothing is kept by hand per toolchain: the spec is taken from the board's own
# configuration (Target options, the Toolchain menu, the build options the C
# library and libstdc++ are compiled with, and the kernel headers, with the
# board's header patches when they come from its kernel). The tarball is named
# ARCH-LIBC-KEY.tar.gz, KEY being the first 12 hex digits of the sha256 of the
# spec, the Buildroot commit and the uapi part of the header patches. Boards
# that would build the same toolchain share one tarball; any change to what a
# toolchain is made of gives a new name, so a stale one is never picked up.
#
# `use` finds the tarball in $TOOLCHAIN_DIR (default output/toolchains), or
# downloads it from $TOOLCHAIN_SITE when toolchain.hash lists it (and checks
# its sum), or else builds it there (once: boards building at the same time
# wait for each other). It then checks that the board's packages and toolchain
# capabilities came out the same as with the board's own toolchain.
#
# PREBUILT_TOOLCHAIN=0: the board builds its own toolchain, as before.
# An output already built with one toolchain keeps it: switching needs a clean
# output (rm -rf it).
set -e
ROOT=$(cd "$(dirname "$0")/.." && pwd)
BR=$ROOT/buildroot EXT=$ROOT/br-external
TOOLCHAIN_DIR=${TOOLCHAIN_DIR:-$ROOT/output/toolchains}
TOOLCHAIN_REPO=${TOOLCHAIN_REPO:-gehee/fpvOS_toolchains}
TOOLCHAIN_SITE=${TOOLCHAIN_SITE-https://github.com/$TOOLCHAIN_REPO/releases/download}
HASHES=$EXT/toolchains/toolchain.hash

die() { echo "toolchain.sh: $*" >&2; exit 1; }
val() { sed -n "s/^$1=\"\{0,1\}\([^\"]*\)\"\{0,1\}\$/\1/p" "$2"; }   # SYMBOL CONFIG
expand() { echo "${1//\$(BR2_EXTERNAL_FPVOS_PATH)/$EXT}"; }

# The spec of a configuration (its .config): on stdout, or nothing and status 2
# when its toolchain cannot be prebuilt (not one of Buildroot's own, uClibc,
# a global patch directory, headers from a kernel that is not a tarball).
spec() {
    local cfg=$1 loc= patch=
    grep -q '^BR2_TOOLCHAIN_BUILDROOT=y' "$cfg" || return 2
    grep -Eq '^BR2_TOOLCHAIN_BUILDROOT_(GLIBC|MUSL)=y' "$cfg" || return 2
    [ -z "$(val BR2_GLOBAL_PATCH_DIR "$cfg")" ] || return 2
    if grep -q '^BR2_KERNEL_HEADERS_AS_KERNEL=y' "$cfg"; then
        grep -q '^BR2_LINUX_KERNEL_CUSTOM_TARBALL=y' "$cfg" || return 2
        loc=$(val BR2_LINUX_KERNEL_CUSTOM_TARBALL_LOCATION "$cfg")
        patch=$(val BR2_LINUX_KERNEL_PATCH "$cfg")
    elif grep -q '^BR2_KERNEL_HEADERS_CUSTOM_TARBALL=y' "$cfg"; then
        loc=$(val BR2_KERNEL_HEADERS_CUSTOM_TARBALL_LOCATION "$cfg")
        patch=$(val BR2_FPVOS_TOOLCHAIN_HEADERS_PATCH "$cfg")
    fi
    # Target options and the Toolchain menu, as they are; the headers choice
    # in one form whichever way the board picks them.
    awk '/^# Target options$/ { on = 1 } /^# Build options$/ { exit }
         on && /^(BR2_|# BR2_.* is not set$)/' "$cfg" |
        grep -Ev '^(# )?BR2_(KERNEL_HEADERS_|DEFAULT_KERNEL_HEADERS)'
    if [ -n "$loc" ]; then
        echo 'BR2_KERNEL_HEADERS_CUSTOM_TARBALL=y'
        echo "BR2_KERNEL_HEADERS_CUSTOM_TARBALL_LOCATION=\"$loc\""
        [ -z "$patch" ] || echo "BR2_FPVOS_TOOLCHAIN_HEADERS_PATCH=\"$patch\""
    else
        grep -E '^BR2_(KERNEL_HEADERS_[0-9_]+=y|DEFAULT_KERNEL_HEADERS=)' "$cfg"
    fi
    # The build options the C library and libstdc++ are compiled with.
    awk '/^# Build options$/ { on = 1 } /^# System configuration$/ { exit } on' "$cfg" |
        grep -E '^(# )?BR2_(STATIC_LIBS|SHARED_LIBS|SHARED_STATIC_LIBS|PIC_PIE|SSP_[A-Z_]+|RELRO_[A-Z]+|FORTIFY_SOURCE_[0-9A-Z_]+|OPTIMIZE_[0-9A-Z]+|ENABLE_DEBUG|DEBUG_[0-9]|ENABLE_RUNTIME_DEBUG|ENABLE_LTO|TIME_BITS_64)[= ]'
}

# The headers' uapi part of the patches a spec applies to them: headers_install
# installs nothing else, so a patch to a driver alone keeps the tarball.
uapi_patches() {
    local p f
    for p in $(expand "$(sed -n 's/^BR2_FPVOS_TOOLCHAIN_HEADERS_PATCH="\(.*\)"$/\1/p' "$1")"); do
        if [ -d "$p" ]; then ls "$p"/*.patch 2>/dev/null; else echo "$p"; fi
    done | while read -r f; do
        awk '/^diff --git / { keep = ($3 ~ /\/uapi\//) } keep' "$f"
    done
}

name_of() {  # SPECFILE
    local brc arch libc
    brc=$(git -C "$BR" rev-parse HEAD 2>/dev/null) || die "no Buildroot checkout in $BR"
    arch=$(val BR2_ARCH "$1")
    libc=musl; grep -q '^BR2_TOOLCHAIN_BUILDROOT_GLIBC=y' "$1" && libc=glibc
    echo "$arch-$libc-$( { cat "$1"; echo "buildroot $brc"; uapi_patches "$1"; } | sha256sum | cut -c1-12).tar.gz"
}

# The external toolchain settings that stand for a spec's toolchain.
fragment() {  # SPECFILE URL
    local s=$1 libc=GLIBC tuple abi=
    grep -q '^BR2_TOOLCHAIN_BUILDROOT_MUSL=y' "$s" && libc=MUSL
    grep -q '^BR2_ARM_EABIHF=y' "$s" && abi=eabihf
    grep -q '^BR2_ARM_EABI=y' "$s" && abi=eabi
    tuple=$(val BR2_ARCH "$s")-$(val BR2_TOOLCHAIN_BUILDROOT_VENDOR "$s")-linux-$([ $libc = GLIBC ] && echo gnu || echo musl)$abi
    on() { if grep -q "^$1=y" "$s"; then echo "$2=y"; else echo "# $2 is not set"; fi; }
    cat <<EOF
# BR2_TOOLCHAIN_BUILDROOT is not set
BR2_TOOLCHAIN_EXTERNAL=y
BR2_TOOLCHAIN_EXTERNAL_CUSTOM=y
BR2_TOOLCHAIN_EXTERNAL_DOWNLOAD=y
BR2_TOOLCHAIN_EXTERNAL_URL="$2"
BR2_TOOLCHAIN_EXTERNAL_CUSTOM_PREFIX="$tuple"
BR2_TOOLCHAIN_EXTERNAL_GCC_$(val BR2_GCC_VERSION "$s" | cut -d. -f1)=y
BR2_TOOLCHAIN_EXTERNAL_HEADERS_$(val BR2_TOOLCHAIN_HEADERS_AT_LEAST "$s" | tr . _)=y
BR2_TOOLCHAIN_EXTERNAL_CUSTOM_$libc=y
# BR2_TOOLCHAIN_EXTERNAL_INET_RPC is not set
EOF
    on BR2_TOOLCHAIN_BUILDROOT_CXX BR2_TOOLCHAIN_EXTERNAL_CXX
    on BR2_TOOLCHAIN_BUILDROOT_FORTRAN BR2_TOOLCHAIN_EXTERNAL_FORTRAN
    on BR2_TOOLCHAIN_BUILDROOT_DLANG BR2_TOOLCHAIN_EXTERNAL_DLANG
    on BR2_GCC_ENABLE_OPENMP BR2_TOOLCHAIN_EXTERNAL_OPENMP
}

# What a board gets from its toolchain: its packages, and the capabilities
# packages depend on. The same with the prebuilt one as with its own.
outcome() {
    grep -E '^BR2_(PACKAGE_[0-9A-Z_]+|TOOLCHAIN_HAS_[0-9A-Z_]+|TOOLCHAIN_(GCC|HEADERS)_AT_LEAST[0-9_]*|TOOLCHAIN_USES_[A-Z]+|TOOLCHAIN_SUPPORTS_[0-9A-Z_]+|USE_WCHAR|ENABLE_LOCALE|INSTALL_LIBSTDCPP|USE_MMU)=' "$1" |
        grep -Ev '^BR2_PACKAGE_(GLIBC|MUSL|UCLIBC|LINUX_HEADERS|HOST_LINUX_HEADERS|HOST_BINUTILS|HOST_GCC|GCC_FINAL|HOST_GDB|PROVIDES_TOOLCHAIN|HAS_TOOLCHAIN)'
}

hash_of() { awk -v n="$1" '$1 == "sha256" && $3 == n { print $2 }' "$HASHES"; }

# Build the tarball NAME from SPECFILE into TOOLCHAIN_DIR. CONFIG lends its
# ccache, download and parallelism settings, which do not change the result.
build() {  # SPECFILE NAME CONFIG
    local s=$1 n=$2 base=${2%.tar.gz} out=$ROOT/output/toolchain-build/${2%.tar.gz}
    rm -rf "$out"; mkdir -p "$out" "$TOOLCHAIN_DIR"
    { cat "$s"
      grep -E '^(# )?BR2_(CCACHE[A-Z_]*|DL_DIR|JLEVEL|PRIMARY_SITE[A-Z_]*|BACKUP_SITE)[= ]' "$3"
      printf '%s\n' BR2_INIT_NONE=y BR2_SYSTEM_BIN_SH_NONE=y \
          '# BR2_PACKAGE_BUSYBOX is not set' '# BR2_TARGET_ROOTFS_TAR is not set'
    } > "$out/toolchain_defconfig"
    make -C "$BR" BR2_EXTERNAL="$EXT" O="$out" BR2_DEFCONFIG="$out/toolchain_defconfig" defconfig
    spec "$out/.config" | cmp -s - "$s" || {
        spec "$out/.config" | diff "$s" - >&2 || :
        die "the toolchain configuration did not take the board's spec (-board +toolchain)"; }
    # BR2_LOCALVERSION= : gcc's version string (--with-pkgversion) is
    # "Buildroot <version>" whatever git says about the submodule (a tagless
    # shallow clone gives "Buildroot -g<commit>").
    make -C "$out" sdk BR2_SDK_PREFIX="$base" BR2_LOCALVERSION=
    install -m 644 "$s" "$TOOLCHAIN_DIR/$base.spec"
    cp "$out/images/$n" "$TOOLCHAIN_DIR/$n.part" && mv "$TOOLCHAIN_DIR/$n.part" "$TOOLCHAIN_DIR/$n"
    rm -rf "$out"
}

# Have NAME in TOOLCHAIN_DIR: there already, downloaded, or built.
obtain() {  # SPECFILE NAME CONFIG
    local n=$2 sum got
    mkdir -p "$TOOLCHAIN_DIR"
    if command -v flock > /dev/null; then exec 9> "$TOOLCHAIN_DIR/$n.lock"; flock 9; fi
    sum=$(hash_of "$n")
    if [ -f "$TOOLCHAIN_DIR/$n" ]; then
        [ -z "$sum" ] || [ "$(sha256sum < "$TOOLCHAIN_DIR/$n" | cut -c1-64)" = "$sum" ] ||
            die "$TOOLCHAIN_DIR/$n is not the published $n (toolchain.hash): remove it"
    elif [ -n "$sum" ] && [ -n "$TOOLCHAIN_SITE" ] &&
         curl -fsSL --connect-timeout 5 -o "$TOOLCHAIN_DIR/$n.part" "$TOOLCHAIN_SITE/${n%.tar.gz}/$n"; then
        got=$(sha256sum < "$TOOLCHAIN_DIR/$n.part" | cut -c1-64)
        [ "$got" = "$sum" ] || { rm -f "$TOOLCHAIN_DIR/$n.part"; die "downloaded $n has sha256 $got, toolchain.hash says $sum"; }
        mv "$TOOLCHAIN_DIR/$n.part" "$TOOLCHAIN_DIR/$n"
        echo "toolchain.sh: downloaded $n" >&2
    else
        rm -f "$TOOLCHAIN_DIR/$n.part"
        echo "toolchain.sh: building $n (not published, or not reachable)" >&2
        build "$1" "$n" "$3"
    fi
    if command -v flock > /dev/null; then exec 9>&-; fi
}

use() {
    local out=$1 cfg=$1/.config s n want built=
    [ -f "$cfg" ] || die "$out is not configured"
    grep -q '^BR2_TOOLCHAIN_BUILDROOT=y' "$cfg" || die "$out: run its defconfig first"
    s=$(mktemp); trap 'rm -f "$s" "$s.before"' RETURN
    want=own
    if [ "${PREBUILT_TOOLCHAIN:-1}" != 0 ] && spec "$cfg" > "$s"; then
        n=$(name_of "$s"); want=$n
    fi
    # An output keeps the toolchain it was built with.
    ls -d "$out"/build/host-gcc-final-* > /dev/null 2>&1 && built=own
    [ -d "$out/build/toolchain-external-custom" ] && built=$(cat "$out/.fpvos-toolchain" 2>/dev/null || echo unknown)
    if [ -n "$built" ] && [ "$built" != "$want" ]; then
        [ "$built" = own ] || die "$out was built with the prebuilt toolchain $built, not $want: rm -rf $out first"
        echo "toolchain.sh: $out was built with its own toolchain and keeps it (rm -rf it to take $want)" >&2
        return 0
    fi
    [ "$want" != own ] || { echo own > "$out/.fpvos-toolchain"; return 0; }

    obtain "$s" "$n" "$cfg"
    # Buildroot keeps its own copy in the download directory, by name, and
    # would take that one; a tarball rebuilt here under the same name would be
    # ignored.
    local dl=${BR2_DL_DIR:-$(val BR2_DL_DIR "$cfg")}
    dl=${dl//\$(TOPDIR)/$BR}/toolchain-external-custom/$n
    [ ! -f "$dl" ] || cmp -s "$dl" "$TOOLCHAIN_DIR/$n" || rm -f "$dl"

    outcome "$cfg" > "$s.before"
    fragment "$s" "file://$TOOLCHAIN_DIR/$n" >> "$cfg"
    make -s -C "$out" olddefconfig > /dev/null 2>&1 || die "$out: olddefconfig failed"
    grep -q '^BR2_TOOLCHAIN_EXTERNAL_CUSTOM=y' "$cfg" || die "$out did not take the external toolchain settings"
    outcome "$cfg" | diff "$s.before" - >&2 || die "$out: packages or toolchain capabilities differ with $n (-own +prebuilt)"
    echo "$n" > "$out/.fpvos-toolchain"
    echo "toolchain.sh: $out uses $n" >&2
}

# One GitHub release per tarball, named like it (TOOLCHAIN_SITE/NAME/NAME.tar.gz),
# with its spec and sum; it takes gh, logged in to an account that may release there.
publish() {
    local n base sum names
    names=${*:-$(cd "$TOOLCHAIN_DIR" && ls *.tar.gz 2>/dev/null)}
    for n in $names; do
        n=$(basename "$n"); base=${n%.tar.gz}
        [ -n "$(hash_of "$n")" ] && { echo "$n: published already"; continue; }
        [ -f "$TOOLCHAIN_DIR/$n" ] && [ -f "$TOOLCHAIN_DIR/$base.spec" ] || die "no $n (and its .spec) in $TOOLCHAIN_DIR"
        sum=$(sha256sum < "$TOOLCHAIN_DIR/$n" | cut -c1-64)
        echo "$sum  $n" > "$TOOLCHAIN_DIR/$base.sha256"
        gh release create "$base" --repo "$TOOLCHAIN_REPO" --title "$base" --notes \
            "Prebuilt cross toolchain, built by fpvOS scripts/toolchain.sh from fpvOS $(git -C "$ROOT" rev-parse --short HEAD) (Buildroot $(git -C "$ROOT" rev-parse --short HEAD:buildroot), make sdk) from $base.spec, the toolchain configuration taken from the boards that use it." \
            "$TOOLCHAIN_DIR/$n" "$TOOLCHAIN_DIR/$base.spec" "$TOOLCHAIN_DIR/$base.sha256"
        echo "sha256  $sum  $n" >> "$HASHES"
        echo "published $n"
    done
}

case $1 in
use)     use "${2:?output directory}" ;;
spec)    spec "${2:?output directory}/.config" || die "$2: its toolchain cannot be prebuilt" ;;
name)    s=$(mktemp); spec "${2:?output directory}/.config" > "$s" || die "$2: its toolchain cannot be prebuilt"
         name_of "$s"; rm -f "$s" ;;
build)   s=$(mktemp); spec "${2:?output directory}/.config" > "$s" || die "$2: its toolchain cannot be prebuilt"
         n=$(name_of "$s"); build "$s" "$n" "$2/.config"; rm -f "$s"; echo "$TOOLCHAIN_DIR/$n" ;;
publish) shift; publish "$@" ;;
*)       sed -n '2,/^set -e/p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 1 ;;
esac
