"""v168 narrowly scoped native replay display fixes.

Suppresses duplicate normalized speech when raw packet handlers are authoritative,
indicates local movement to the existing ClassicUO sprite animator, and disables
modern movement pixel-offset interpolation in the isolated offline native fork.
Never fabricates coordinates, expiry events, or replacement equipment.
"""
from pathlib import Path


def once(src, old, new, label):
    count=src.count(old)
    if count!=1:
        raise ValueError(f'v168 {label}: expected one source anchor, found {count}: {old[:115]!r}')
    return src.replace(old, new, 1)


def patch_transport(text):
    if "Native packet handlers already display recorded speech" in text:
        raise ValueError("v168 speech patch already applied")
    old='''                        _importer.PlayRecordedMessage(_events[_next]);'''
    new='''                        // Native packet handlers already display recorded speech and
                        // system text. Do not also feed the normalized text manager.
                        // Preserve the previous path for non-native experiments.
                        if (!OfflineNativePacketsV164.Enabled)
                            _importer.PlayRecordedMessage(_events[_next]);'''
    return once(text, old, new, 'duplicate normalized speech path')


def patch_importer(text):
    if "Mark native movement activity so ClassicUO" in text:
        raise ValueError("v168 local movement patch already applied")
    old='''            bool landmark = OfflineLandmarksV120.TryApply(_world, index, t, 0x97, direction & 7);
            if (!landmark && !TryApplyAcknowledgedPreview(delta, t))
                ApplyForcedStep(direction, t);'''
    new='''            int formerX = _world.Player.X, formerY = _world.Player.Y;
            sbyte formerZ = _world.Player.Z;
            bool landmark = OfflineLandmarksV120.TryApply(_world, index, t, 0x97, direction & 7);
            if (!landmark && !TryApplyAcknowledgedPreview(delta, t))
                ApplyForcedStep(direction, t);
            if (_world.Player.X != formerX || _world.Player.Y != formerY || _world.Player.Z != formerZ)
            {
                // Preserve the recorded/conditionally reconstructed endpoint.
                // The adapter previously cleared Steps and snapped XYZ, causing
                // the client to select its idle sprite while Bjarne moved.
                // Mark native movement activity so ClassicUO chooses a walk
                // animation group, without inventing intermediary coordinates.
                long now = ClassicUO.Time.Ticks;
                if (_world.Player.LastStepTime == 0 ||
                    now - _world.Player.LastStepTime > Constants.WALKING_DELAY)
                {
                    if (!_world.Player.AnimationFromServer)
                        _world.Player.SetAnimation(0xFF);
                }
                _world.Player.LastStepTime = (uint)now;
                // 0x97 on this recording has no run bit; do not guess a run.
                _world.Player.IsRunning = (direction & 0x80) != 0;
            }'''
    return once(text, old, new, 'native local activity pose')


def patch_mobile(text):
    if "Historical RPV: no modern fractional-pixel glide" in text:
        raise ValueError("v168 mobile interpolation patch already applied")
    # This block belongs to original ClassicUO Mobile.ProcessSteps. Its
    # floating-point offset makes every remote move slide through pixels.
    old='''                            float steps = maxDelay / (float)Constants.CHARACTER_ANIMATION_DELAY;
                            float x = delay / (float)Constants.CHARACTER_ANIMATION_DELAY;
                            float y = x;
                            Offset.Z = (sbyte)((step.Z - Z) * x * (4.0f / steps));
                            MovementSpeed.GetPixelOffset(step.Direction, ref x, ref y, steps);
                            Offset.X = (sbyte)x;
                            Offset.Y = (sbyte)y;'''
    new='''                            if (ClassicUO.Game.OfflineReplay.OfflineNativePacketsV164.Enabled)
                            {
                                // Historical RPV: no modern fractional-pixel glide.
                                // The native step queue still owns sprite group,
                                // step completion and direction; never change XYZ.
                                Offset.X = Offset.Y = Offset.Z = 0;
                            }
                            else
                            {
                                float steps = maxDelay / (float)Constants.CHARACTER_ANIMATION_DELAY;
                                float x = delay / (float)Constants.CHARACTER_ANIMATION_DELAY;
                                float y = x;
                                Offset.Z = (sbyte)((step.Z - Z) * x * (4.0f / steps));
                                MovementSpeed.GetPixelOffset(step.Direction, ref x, ref y, steps);
                                Offset.X = (sbyte)x;
                                Offset.Y = (sbyte)y;
                            }'''
    return once(text, old, new, 'pixel interpolation path')


def apply(fork):
    root=Path(fork)/'src/ClassicUO.Client'
    targets=[
        (root/'Game/OfflineReplay/OfflineClipPlayerV62.cs',patch_transport),
        (root/'Game/OfflineReplay/OfflineBootstrapWorldImporter.cs',patch_importer),
        (root/'Game/GameObjects/Mobile.cs',patch_mobile),
    ]
    # Verify all before writing any source: no half-applied patch.
    result=[(p,fn(p.read_text(encoding='utf-8-sig'))) for p,fn in targets]
    for p,txt in result:p.write_text(txt,encoding='utf-8',newline='\n')
    return {'normalized_text_double_render':False,'native_movement_activity_from_observed_displacement':True,
            'remote_pixel_interpolation':False,'coordinates_reconstructed':False,'expiry_invented':False}
