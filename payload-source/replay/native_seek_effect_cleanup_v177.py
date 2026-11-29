"""v177: discard native transient graphical effects after batched RPV seeking.

The v149 bounded seek rebuilds packets over multiple host frames. PacketHandlers
creates true ClassicUO effects from 0x70/0xC0/0xC7 even while the v176 renderer
hides incomplete frames; World.Update is gated, so all those transient effects
can remain alive and paint simultaneously once the seek completes.

Reuse the established v102 World.ClearOfflineReplayEffects through
OfflineBootstrapWorldImporter.ClearRecordedEffects. Invoke it exactly once,
after the exact-target lifecycle sweep and before marking a seek complete.
This only empties World._effectManager, NOT persistent field items, mobiles,
recorded packets, corpse objects, movement, audio or native animation cues.
Normal forward playback and its effects are unchanged.
"""
from pathlib import Path

# This exact anchor is created by native_seek_visibility_v174.patch_clip
# after patch_product_v149 has generated the bounded PumpSeek method.
_BEFORE = '''                _position = _seekTarget;
                OfflineNativePacketsV164.AdvanceReplayClockV174(_seekTarget);
                _importer.RestoreReplayInventoryGumps();'''
_AFTER = '''                _position = _seekTarget;
                OfflineNativePacketsV164.AdvanceReplayClockV174(_seekTarget);
                // v177: transient native packet effects created during all
                // seek batches must not appear together on the first frame.
                // This is the existing v102 effect-manager cleanup, not item
                // removal (persistent spell fields retain their Defiance TTL).
                _importer.ClearRecordedEffects();
                _importer.RestoreReplayInventoryGumps();'''


def patch_clip(source):
    count=source.count(_BEFORE)
    if count!=1:
        raise ValueError(f'v177 seek graphical effect cleanup: expected one cumulative source anchor, found {count}')
    return source.replace(_BEFORE,_AFTER,1)


def apply(fork):
    file=Path(fork)/'src/ClassicUO.Client/Game/OfflineReplay/OfflineClipPlayerV62.cs'
    initial=file.read_text(encoding='utf-8-sig')
    changed=patch_clip(initial)
    file.write_text(changed,encoding='utf-8',newline='\n')
    return {'flush_stale_native_effects_after_seek':True,
            'runs_after_exact_target_lifecycle':True,
            'field_items_or_character_animations_changed':False,
            'normal_forward_playback_changed':False,
            'source_packets_or_world_positions_changed':False}
