# The build environment of the DJI goggles' TinkerGlass mod
# (scripts/tinkerglass-mod.sh): Node and pnpm for TinkerGlass's packer, the
# Android NDK for the code that runs on the goggles, a C compiler for the
# mod's host tests, and what kestrel-gnd is built with. Pinned so the same pins give the same mod, byte for byte:
# the Debian image by digest, its packages from snapshot.debian.org as they
# were on SNAPSHOT, Node and the NDK by SHA-256.
# It runs natively on x86-64 and arm64 (an Apple Silicon Mac), so Node and the
# tests do. Google publishes the NDK's Linux host tools for x86-64 only: on
# arm64 those alone are emulated (binfmt/QEMU, which Docker Desktop and Colima
# set up), with the x86-64 libraries they need beside the native one.
FROM debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0 AS base

ARG SNAPSHOT=20261124T000000Z
RUN rm -f /etc/apt/sources.list.d/debian.sources && \
    printf 'deb [check-valid-until=no] http://snapshot.debian.org/archive/debian/%s trixie main\n' "$SNAPSHOT" > /etc/apt/sources.list && \
    printf 'deb [check-valid-until=no] http://snapshot.debian.org/archive/debian/%s trixie-updates main\n' "$SNAPSHOT" >> /etc/apt/sources.list && \
    printf 'deb [check-valid-until=no] http://snapshot.debian.org/archive/debian-security/%s trixie-security main\n' "$SNAPSHOT" >> /etc/apt/sources.list && \
    { [ "$(dpkg --print-architecture)" = amd64 ] || dpkg --add-architecture amd64; } && \
    apt-get -o Acquire::Retries=5 update && \
    apt-get -o Acquire::Retries=5 install -y --no-install-recommends \
        build-essential python3 python3-yaml git ca-certificates xz-utils unzip \
        cmake ninja-build pkg-config python3-pil libcairo2-dev libfontconfig1-dev \
        libc6:amd64 zlib1g:amd64 && \
    rm -rf /var/lib/apt/lists/*

# The downloads, in a stage of their own: the image keeps only what they hold.
FROM base AS downloads
# Node 24, which TinkerGlass's tools need (24 or newer).
ADD --checksum=sha256:1d72b6c0f94bed300f455af7a57c373b1b899cf6768c51176b336a200db5de31 \
    https://nodejs.org/dist/v24.24.0/node-v24.24.0-linux-arm64.tar.xz /tmp/node-arm64.tar.xz
ADD --checksum=sha256:e18f625c59096773a08eabc889e41a9b44a265478ca3ad36441b66f8216dde17 \
    https://nodejs.org/dist/v24.24.0/node-v24.24.0-linux-x64.tar.xz /tmp/node-amd64.tar.xz
RUN tar -xJf "/tmp/node-$(dpkg --print-architecture).tar.xz" -C /opt --no-same-owner && \
    mv /opt/node-v24.24.0-linux-* /opt/node

# NDK r27b (27.1.12297006), the one TinkerGlass itself is built with.
ADD --checksum=sha256:33e16af1a6bbabe12cad54b2117085c07eab7e4fa67cdd831805f0e94fd826c1 \
    https://dl.google.com/android/repository/android-ndk-r27b-linux.zip /tmp/ndk.zip
RUN unzip -q /tmp/ndk.zip -d /opt && mv /opt/android-ndk-r27b /opt/ndk

FROM base
COPY --from=downloads /opt/node /opt/node
COPY --from=downloads /opt/ndk /opt/ndk
# For the program that runs the AR mods' scripts on the goggles (kestrel.sh); on arm64 build-essential has it.
RUN [ "$(dpkg --print-architecture)" = arm64 ] || { apt-get -o Acquire::Retries=5 update && \
    apt-get -o Acquire::Retries=5 install -y --no-install-recommends g++-aarch64-linux-gnu && rm -rf /var/lib/apt/lists/*; }
ENV ANDROID_NDK_HOME=/opt/ndk PATH=/opt/node/bin:$PATH

# The pnpm TinkerGlass's package.json names (packageManager).
ARG PNPM=12.23.0
RUN npm install --global --no-fund --no-audit "pnpm@$PNPM"

ARG UID=1000
ARG GID=1000
RUN groupadd -o -g $GID builder && useradd -o -m -u $UID -g $GID builder
USER builder
RUN git config --global --add safe.directory '*'
