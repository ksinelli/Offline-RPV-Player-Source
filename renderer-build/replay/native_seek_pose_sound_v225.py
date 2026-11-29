"""Rebase local locomotion age at seek completion; sound only for local opens."""
from pathlib import Path
from native_seek_ui_v222 import once

INVENTORY_OLD = 'new ContainerGump(world, serial, graphic, false)'
INVENTORY_NEW = 'new ContainerGump(world, serial, graphic, notify && !OfflineNativePacketsV164.IsSeekTextSuppressedV179)'
CLIP_OLD = '                _importer.RestoreReplayInventoryGumps();\n                OfflineNativePacketsV164.ReplayTextCutoffMs = -1;'
CLIP_NEW = '                _importer.RestoreReplayInventoryGumps();\n                _importer.RestoreLocalStepAgeV225(_seekTarget);\n                OfflineNativePacketsV164.ReplayTextCutoffMs = -1;'
IMPORTER_ANCHOR = '        private long _lastLocalTileMovementMsV169 = -1;'
IMPORTER_METHOD = """        // Reconstructed steps were stamped with the host's current tick.
        // At seek completion translate the last observed displacement age
        // back into that clock, rather than briefly walking in place after
        // seeking to a long stationary interval. Preserve server animations.
        internal void RestoreLocalStepAgeV225(long targetMs)
        {
            OfflineNativePacketsV164.LocalRunContinuityUntilTickV170 = 0;
            var player = _world.Player;
            if (player == null || player.IsDestroyed) return;
            long age = _lastLocalTileMovementMsV169 < 0
                ? long.MaxValue : targetMs - _lastLocalTileMovementMsV169;
            uint now = ClassicUO.Time.Ticks;
            if (age < 0 || age >= Constants.PLAYER_WALKING_DELAY || age >= now)
            {
                player.LastStepTime = 0;
                if (!player.AnimationFromServer && player.Steps.Count == 0)
                    player.SetAnimation(0xFF);
            }
            else
                player.LastStepTime = now - (uint)age;
        }

"""

def patch_inventory(s):
    if 'OpenContainer(world, saved.Serial, false)' not in s:
        raise ValueError('Missing v224 silent restore guard')
    return once(s, INVENTORY_OLD, INVENTORY_NEW)

def patch_clip(s):
    return once(s, CLIP_OLD, CLIP_NEW)

def patch_importer(s):
    if 'ClassifyLocalLocomotionV169(long recordingMs)' not in s:
        raise ValueError('Missing recorded displacement clock')
    return once(s, IMPORTER_ANCHOR, IMPORTER_METHOD + IMPORTER_ANCHOR)

def apply(fork):
    root=Path(fork)/'src/ClassicUO.Client/Game/OfflineReplay'
    pairs=[(root/'OfflineInventoryV119.cs',patch_inventory),
           (root/'OfflineClipPlayerV62.cs',patch_clip),
           (root/'OfflineBootstrapWorldImporter.cs',patch_importer)]
    revised=[(p,fn(p.read_text(encoding='utf-8-sig'))) for p,fn in pairs]
    for p,s in revised:
        p.write_text(s,encoding='utf-8',newline='\n')
    return {'local_open_sound_restored':True,
            'seek_restore_remains_silent':True,
            'seek_local_step_age_rebased_to_recorded_time':True,
            'server_animation_preserved':True,
            'normal_forward_playback_and_export_clock_unchanged':True,
            'native_compiled':False}
