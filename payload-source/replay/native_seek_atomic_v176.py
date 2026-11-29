"""v176: do not update or draw a partially rebuilt RPV world during batched seeks.

The v149 PumpSeek function is deliberately bounded (2048 packets / 12ms), so
ResetSnapshot and intermediate packets span multiple GameController frames.
Original GameController kept invoking Scene.Update and Scene.Draw while this
was in progress, exposing mobiles that will be hidden at the seek endpoint.

Keep input, docked playback controls, audio/video host, status reporting and
PumpSeek running; defer world updates, conditional poses, world drawing and
world-text drawing until PumpSeek has applied the last packet AND v174 has
called AdvanceReplayClockV174 for the exact target millisecond.

No packet, position, field timer or visibility rule is changed by this patch.
"""
from pathlib import Path


def once(s, old, new, label):
    n=s.count(old)
    if n!=1:
        raise ValueError(f'v176 {label}: expected exactly one controller anchor, found {n}: {old[:110]!r}')
    return s.replace(old,new,1)


def patch_controller(s):
    # Scene.Update and conditional render pose run after Tick has started or
    # advanced a seek batch. Neither may consume partial replay state.
    s=once(s,
           '                Scene.Update();',
           '''                if (_offlineClip == null || !_offlineClip.IsSeeking)
                    Scene.Update();''',
           'suspend native world Update while seeking')
    s=once(s,
           '''                    _offlineClip.ApplyConditionalRenderPose();''',
           '''                    if (!_offlineClip.IsSeeking) _offlineClip.ApplyConditionalRenderPose();''',
           'suspend conditional pose during partial reconstruction')
    # The renderer otherwise draws the incomplete snapshot after *every* seek
    # batch, including sprites that are hidden by the final exact-frame sweep.
    s=once(s,
           '''                Scene.Draw(_uoSpriteBatch, _renderTargets);''',
           '''                // Do not expose partially reconstructed frames. The last
                // completed world target remains available while seeking.
                if (_offlineClip == null || !_offlineClip.IsSeeking)
                    Scene.Draw(_uoSpriteBatch, _renderTargets);''',
           'gate world render during partial seek')
    s=once(s,
           '''                Scene.DrawUI(_uoSpriteBatch);''',
           '''                // World text and health-line overlays also reference the
                // mutable seek world. UIManager draws the playback controls.
                if (_offlineClip == null || !_offlineClip.IsSeeking)
                    Scene.DrawUI(_uoSpriteBatch);''',
           'gate transient world overlays during partial seek')
    return s


def apply(fork):
    p=Path(fork)/'src/ClassicUO.Client/GameController.cs'
    source=p.read_text(encoding='utf-8-sig')
    revised=patch_controller(source)
    p.write_text(revised,encoding='utf-8',newline='\n')
    return {'atomic_seek_frame_presentation':True,
            'intermediate_native_world_updates':False,
            'intermediate_native_world_draws':False,
            'seek_controls_continue':True,
            'final_lifecycle_clock':'v174-exact-target',
            'packets_positions_or_visibility_inference_modified':False}
