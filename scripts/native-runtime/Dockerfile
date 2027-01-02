# The AArch64 build environment of the AR9311 receivers' kestrel-gnd runtime
# (scripts/native-runtime.sh). Pinned so the same pins give the same runtime,
# byte for byte, wherever and whenever it is built: the Debian image by
# digest, its packages from snapshot.debian.org as they were on SNAPSHOT.
# Changing either changes the runtime: rebuild it and update the pins in
# br-external/package/kestrel-native/runtime.hash.
FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0

ARG SNAPSHOT=20261124T000000Z
RUN rm -f /etc/apt/sources.list.d/debian.sources && \
    printf 'deb [check-valid-until=no] http://snapshot.debian.org/archive/debian/%s trixie main\n' "$SNAPSHOT" > /etc/apt/sources.list && \
    printf 'deb [check-valid-until=no] http://snapshot.debian.org/archive/debian/%s trixie-updates main\n' "$SNAPSHOT" >> /etc/apt/sources.list && \
    printf 'deb [check-valid-until=no] http://snapshot.debian.org/archive/debian-security/%s trixie-security main\n' "$SNAPSHOT" >> /etc/apt/sources.list && \
    apt-get -o Acquire::Retries=5 update && \
    apt-get -o Acquire::Retries=5 install -y --no-install-recommends \
        build-essential cmake ninja-build pkg-config python3 git ca-certificates \
        libcairo2-dev libfontconfig1-dev linux-libc-dev squashfs-tools file python3-pil && \
    rm -rf /var/lib/apt/lists/*

# libopus, static: the encoder of the recordings' audio track (DVR > Audio
# Record), which kestrel-gnd's CMake looks for and, without it, leaves out.
# The release Buildroot's package opus builds for the VRX Pro, the same file
# (its sha256, from buildroot/package/opus/opus.hash), with its default
# options: Debian's libopus.a is built with the neural extras and makes the
# runtime megabytes larger. Fetched with python3, the image has no curl.
ARG OPUS=1.5.2
ARG OPUS_SHA256=65c1d2f78b9f2fb20082c38cbe47c951ad5839345876e46941612ee87f9a7ce1
RUN cd /tmp && \
    python3 -c "import urllib.request; urllib.request.urlretrieve('https://downloads.xiph.org/releases/opus/opus-$OPUS.tar.gz', 'opus.tar.gz')" && \
    echo "$OPUS_SHA256  opus.tar.gz" | sha256sum -c - && \
    tar xf opus.tar.gz && cd opus-$OPUS && \
    ./configure --prefix=/usr/local --enable-static --disable-shared --with-pic \
        --disable-doc --disable-extra-programs CFLAGS=-O2 > /dev/null && \
    make -j"$(nproc)" > /dev/null && make install > /dev/null && \
    cd /tmp && rm -rf opus.tar.gz opus-$OPUS

ARG UID=1000
ARG GID=1000
RUN groupadd -o -g $GID builder && useradd -o -m -u $UID -g $GID builder
USER builder
RUN git config --global --add safe.directory '*'
