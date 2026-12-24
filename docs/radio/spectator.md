# Building spectator support

Receive-only spectator mode requires compatible Open8030 firmware and the
native Kestrel ground spectator UI. It needs no new kernel driver or updater
format. The integration covers native Ascent VRX and P1 goggles; the legacy
VRX Pro frontend is outside its scope. Pilot remains the default mode.

## Source compatibility

Upstream fpvOS `next` already pins
[Open8030 82d8018](https://github.com/gehee/Open8030/commit/82d80182f708f48d380d43695358f3217d62117e),
which implements the LST1 revision-2 reply expected by the ground UI.
Capability and state requests are `0x0c5a0040` and `0x0c5a0041` respectively.
Earlier experimental request IDs are not probed. A newer UI alone cannot add
spectator support to incompatible radio firmware.

The ground UI is tracked in
[kestrel-gnd PR #14](https://github.com/gehee/kestrel-gnd/pull/14).
This documentation does not change the upstream package pins or enable that
pending UI in the default build. Once the ground changes are merged and
validated, update the Kestrel pin to the corresponding upstream commit.
No spectator-specific Kestrel Air patch or fork pin is required.

For local integration, use Buildroot's `OPEN8030_OVERRIDE_SRCDIR` when testing
a different radio checkout and `KESTREL_NATIVE_IMAGE` for a matching native
ground runtime built for the selected board. Keep local overrides outside
tracked board profiles. Release builds should use immutable upstream revisions
and matching download hashes. See the [AR9311 build guide](../AR9311.md).

## Operation and recovery

Keep a normal pilot receiver paired with the air unit. On the spectator,
manually select the frequency, bandwidth and stream ID shown by the pilot's
**RADIO → Spectator Info** page. Subsequent announced channel and bandwidth
changes can be followed without transmitting; automatic initial discovery is
not implemented. A missed announcement can require manual retuning.

For late joining or picture recovery, use **Request Keyframe** on the pilot's
**Spectator Info** page. This uses Kestrel Air's existing keyframe command.
The spectator sends no request, and spectator support adds no periodic forced
keyframes. Intra refresh and GOP settings remain unchanged.

Kestrel owns the radio session and uses normal receiver settings storage for
mode and manual tuning. No board-specific spectator startup script is needed.
See the [ground integration guide](https://github.com/mh1412/kestrel-gnd/blob/fab6a9d1134ed6bfc672deeaae4201d487fcbf56/docs/spectator.md)
for setup and limitations of the reviewed implementation.

## Integration validation

Earlier experimental builds were exercised with P1 Air, P1 goggles as pilot,
and Ascent VRX as spectator. That does not establish acceptance of the current
upstream combination. Before release, test the ground changes with upstream
Open8030 82d8018 or a compatible successor:

- The pilot's Request Keyframe action restores a spectator picture.
- Switching Spectator → Pilot restores transmission and binding.
- The spectator follows channel changes and 40 → 20 → 40 MHz transitions.

Channel transitions can lose pictures; seamless handover is not guaranteed.
Register and counter checks do not replace an independent RF emission check.
