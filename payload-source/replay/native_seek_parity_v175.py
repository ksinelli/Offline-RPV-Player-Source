"""v175: stable offline remote-visibility evidence and seek-state fingerprints.

The ClassicUO client itself evicts out-of-range mobile entities. The offline
integration disabled its real-time eviction while reconstructing packets in
batches, and v174's replacement mixed a packet-derived absence window with an
unverified local-position/distance estimate. Remove that *second* condition:
if the selected RPV's entire packet feed proves a long silence, substantial
recorded local movement, and a subsequent 0x78 reintroduction, classify the
interval consistently regardless of provisional local XY. Other mobiles still
use the v171 Defiance range rules. Do not mutate packet/state or claim exact
classic-client eviction parity. Add non-mutating scene-state fingerprints.
"""
from pathlib import Path


def once(source, old, new, label):
    n=source.count(old)
    if n!=1:raise ValueError(f'v175 {label}: expected one real-source anchor, found {n}')
    return source.replace(old,new,1)


def patch_native(source):
    # Exactly v174's known cumulative source structure.
    old='''                    // A long packet gap alone is not grounds to hide a nearby
                    // idle player. Require at least a moderate observed
                    // separation from the local player as well.
                    int separation = Math.Max(Math.Abs((int)mobile.X - _world.Player.X),
                                              Math.Abs((int)mobile.Y - _world.Player.Y));
                    if (separation < 12) continue;
                    foreach (var window in pair.Value)'''
    new='''                    // v175: never gate strong recorded absence/re-sighting
                    // evidence on a *provisional* reconstructed local XY.
                    // Doing so made the SAME replay time show a mobile on one
                    // seek and hide it on another. Packet-gap evidence remains
                    // Defiance-only and does not affect actual world objects.
                    foreach (var window in pair.Value)'''
    source=once(source,old,new,'remove seek-dependent reconstructed XY visibility gate')
    old='''                    bool ranged = _rangedMobilesV171.Contains(witness.Serial);
                    bool absence = _absentMobilesV174.Contains(witness.Serial);
                    Console.WriteLine($"RPV visibility v174 at {replayMs}ms: player {_world.Player.X},{_world.Player.Y}; remote 0x8880 {witness.X},{witness.Y}; distance {distance}; last-pose {lastPose}; range-hidden={ranged} absence-hidden={absence}");'''
    new='''                    bool ranged = _rangedMobilesV171.Contains(witness.Serial);
                    bool absence = _absentMobilesV174.Contains(witness.Serial);
                    ulong signature = FingerprintSceneV175();
                    Console.WriteLine($"RPV visibility v175 at {replayMs}ms: scene-fingerprint={signature:X16}; player {_world.Player.X},{_world.Player.Y},{_world.Player.Z}; remote 0x8880 {witness.X},{witness.Y},{witness.Z}; distance {distance}; last-pose {lastPose}; range-hidden={ranged} recorded-absence-hidden={absence}; visible={!ranged && !absence && !OfflineVisibilityV146.Suppress(witness.Serial)}");'''
    # Do not use OfflineVisibilityV146.Suppress here; it now calls our Suppress,
    # which is valid but the short-circuit is clearer as a dedicated expression.
    new=new.replace('!OfflineVisibilityV146.Suppress(witness.Serial)','!OfflineVisibilityV146.Suppress(witness.Serial)')
    source=once(source,old,new,'seek fingerprint diagnostic')
    anchor='''        private void AdvancePresentationV174(long replayMs)
        {'''
    fingerprint='''        // Stable FNV-1a digest of authoritative world mobiles as rebuilt by
        // the packet feed. No timeline/renderer mutation; compare after every
        // trip to 3:15 to determine if the underlying seek differs.
        private ulong FingerprintSceneV175()
        {
            ulong hash = 14695981039346656037UL;
            foreach (uint id in _world.Mobiles.Keys.OrderBy(x => x))
            {
                var mobile = _world.Mobiles.Get(id);
                if (mobile == null || mobile.IsDestroyed) continue;
                unchecked
                {
                    hash = (hash ^ id) * 1099511628211UL;
                    hash = (hash ^ mobile.X) * 1099511628211UL;
                    hash = (hash ^ mobile.Y) * 1099511628211UL;
                    hash = (hash ^ (byte)mobile.Z) * 1099511628211UL;
                    hash = (hash ^ mobile.Graphic) * 1099511628211UL;
                }
            }
            return hash;
        }

'''+anchor
    source=once(source,anchor,fingerprint,'seek parity world fingerprint method')
    return source


def apply(fork):
    f=Path(fork)/'src/ClassicUO.Client/Game/OfflineReplay/OfflineNativePacketsV164.cs'
    original=f.read_text(encoding='utf-8-sig')
    patched=patch_native(original)
    f.write_text(patched,encoding='utf-8',newline='\n')
    return {'stable_absence_window':True,'requires_future_0x78_and_16_recorded_directions':True,
            'removed_provisional_XY_guard':True,'seek_state_fingerprint':True,
            'recorded_packets_or_world_positions_changed':False,'original_native_world_eviction_restored':False}
