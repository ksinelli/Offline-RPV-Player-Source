"""Suppress redundant native local running-animation resets, not sprite interpolation.
Applies after v193. Preserve the old reset for all ambiguous transitions.
"""
from pathlib import Path

OLD = '''                long now = ClassicUO.Time.Ticks;
                if (_world.Player.LastStepTime == 0 ||
                    now - _world.Player.LastStepTime > Constants.WALKING_DELAY)
                {
                    if (!_world.Player.AnimationFromServer)
                        _world.Player.SetAnimation(0xFF);
                }
                _world.Player.LastStepTime = (uint)now;
                // Razor's 0x97 only stores the requested heading. It deliberately
                // does not encode whether the player was running. Use the recorded
                // temporal cadence of *actual tile changes*, not missing bit 0x80.
                // This is an evidence-based candidate mode, not an asserted fact.
                bool runningV169 = ClassifyLocalLocomotionV169(t);
                _world.Player.IsRunning = runningV169;
            }'''
NEW = '''                long now = ClassicUO.Time.Ticks;
                long gapV194 = _lastLocalTileMovementMsV169 < 0 ? -1 : t - _lastLocalTileMovementMsV169;
                bool wasRunningV194 = _world.Player.IsRunning;
                int headingV194 = direction & 7;
                bool unitStepV194 = Math.Max(Math.Abs(_world.Player.X - formerX), Math.Abs(_world.Player.Y - formerY)) == 1;
                bool runningV169 = ClassifyLocalLocomotionV169(t);
                bool oldResetV194 = _world.Player.LastStepTime == 0 ||
                    now - _world.Player.LastStepTime > Constants.WALKING_DELAY;
                // Only suppress the adapter's own redundant reset in an observed
                // continuous running bout. ClassicUO still selects and advances frames.
                bool continuousV194 = OfflineNativePacketsV164.AnimationContinuityV194
                    && OfflineNativePacketsV164.ReplayTextCutoffMs < 0
                    && unitStepV194 && wasRunningV194 && runningV169
                    && _lastRunHeadingV194 == headingV194
                    && gapV194 > 0 && gapV194 <= 320
                    && _world.Player.LastStepTime != 0
                    && now >= _world.Player.LastStepTime && now - _world.Player.LastStepTime <= 500
                    && !_world.Player.AnimationFromServer;
                if (oldResetV194 && !_world.Player.AnimationFromServer)
                {
                    if (!continuousV194)
                        _world.Player.SetAnimation(0xFF);
                    else if (OfflineNativePacketsV164.AnimationEvidenceV193)
                        Console.WriteLine($"RPV ANIM194 CONTINUE t={t} index={index} gap={gapV194} heading={headingV194} xy={_world.Player.X},{_world.Player.Y}");
                }
                _world.Player.LastStepTime = (uint)now;
                _world.Player.IsRunning = runningV169;
                _lastRunHeadingV194 = unitStepV194 && runningV169 && !_world.Player.AnimationFromServer
                    ? headingV194 : -1;
            }
            else InvalidateRunPhaseV194();'''
FIELD = '''        private int _lastRunHeadingV194 = -1;
        internal void InvalidateRunPhaseV194() { _lastRunHeadingV194 = -1; }
'''
BEFORE = '''            bool animationMountedV193 = observeAnimationV193 && animationPlayerV193.IsMounted;'''
AFTER = '''                bool hasMode = TryAnimationModeV193(record.Packet, out bool run);'''
INVALIDATE = '''                // Position anchors and server-animation boundaries terminate our
                // optional continuity evidence, never alter native animation state.
                if (AnimationContinuityV194 && (boundary || record.Packet[0] == 0x20
                    || animationServerV194 || p.AnimationFromServer
                    || (record.Packet[0] != 0x97 && (p.X != animationXV193 || p.Y != animationYV193))
                    || (hasMode && !run)))
                    _importer.InvalidateRunPhaseV194();'''

def once(s,a,b):
    if s.count(a)!=1: raise ValueError(f'v194 expected one source anchor, found {s.count(a)}: {a[:100]}')
    return s.replace(a,b,1)

def patch_importer(s):
    # Exact entire old reset block, not the similarly named v182 experimental path.
    s=once(s,OLD,NEW)
    s=once(s,'        private long _lastLocalTileMovementMsV169 = -1;',FIELD+'        private long _lastLocalTileMovementMsV169 = -1;')
    s=once(s,'            _lastLocalTileMovementMsV169 = -1;\n            foreach (JsonElement mobile', '            _lastLocalTileMovementMsV169 = -1;\n            InvalidateRunPhaseV194();\n            foreach (JsonElement mobile')
    return s

def patch_native(s):
    s=once(s,'        internal static bool AnimationEvidenceV193 => Enabled &&', '        internal static bool AnimationContinuityV194 => Enabled &&\n            Environment.GetEnvironmentVariable("CUO_RPV_ANIMATION_CONTINUITY_V194") == "1";\n        internal static bool AnimationEvidenceV193 => Enabled &&')
    s=once(s,BEFORE,BEFORE+'\n            bool animationServerV194 = observeAnimationV193 && animationPlayerV193.AnimationFromServer;')
    s=once(s,AFTER,AFTER+'\n'+INVALIDATE)
    return s

def apply(fork):
    root=Path(fork)/'src/ClassicUO.Client/Game/OfflineReplay'
    targets=[(root/'OfflineBootstrapWorldImporter.cs',patch_importer),(root/'OfflineNativePacketsV164.cs',patch_native)]
    output=[(p,f(p.read_text(encoding='utf-8-sig'))) for p,f in targets]
    for p,s in output:p.write_text(s,encoding='utf-8',newline='\n')
    return {'redundant_running_reset_suppression':True,'same_heading_max_recorded_gap_ms':320,'max_runtime_gap_ms':500,'coordinates_or_frame_clock_changed':False,'opt_in_environment':'CUO_RPV_ANIMATION_CONTINUITY_V194'}
