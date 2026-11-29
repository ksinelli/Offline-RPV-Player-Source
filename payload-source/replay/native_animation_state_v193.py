"""Narrow local animation candidate resync and read-only native frame diagnostics.
No movement, equipment, packet timing, animation frames, or remote logic changed.
"""
from pathlib import Path

def once(s,a,b):
    if s.count(a)!=1: raise ValueError(f'v193 expected one anchor ({s.count(a)}): {a[:100]}')
    return s.replace(a,b,1)

IMPORTER = r'''        // Recorded direction is a state observation, not proof of a step's animation.
        // Seed only the candidate for subsequent displacements. The actual native
        // IsRunning field is still assigned by the existing locomotion routine.
        internal void ObserveAnimationModeV193(bool boundary, bool hasMode, bool run)
        {
            if (boundary) _lastLocalTileMovementMsV169 = -1;
            if (hasMode) _localRunCandidateV169 = run;
        }

'''

MEMBERS = r'''        internal static bool AnimationEvidenceV193 => Enabled &&
            Environment.GetEnvironmentVariable("CUO_RPV_ANIMATION_V193") == "1";
        internal static long AnimationPacketMsV193 = -1;
        internal static int AnimationPacketIndexV193 = -1;
        internal static int AnimationFrameLogsV193;
        // These are verified legacy self packet layouts. Do not use the flag
        // when the packet's pose does not match the applied native world state.
        private bool TryAnimationModeV193(byte[] b, out bool run)
        {
            run = false;
            var p = _world.Player;
            int serialOffset, xyOffset, dirOffset;
            if (b[0] == 0x20 && b.Length == 19) { serialOffset=1; xyOffset=11; dirOffset=17; }
            else if (b[0] == 0x77 && b.Length == 17) { serialOffset=1; xyOffset=7; dirOffset=12; }
            else if (b[0] == 0x78 && b.Length >= 16) { serialOffset=3; xyOffset=9; dirOffset=14; }
            else return false;
            if (BinaryPrimitives.ReadUInt32BigEndian(b.AsSpan(serialOffset,4)) != (uint)p.Serial) return false;
            int x=BinaryPrimitives.ReadUInt16BigEndian(b.AsSpan(xyOffset,2));
            int y=BinaryPrimitives.ReadUInt16BigEndian(b.AsSpan(xyOffset+2,2));
            if (x != p.X || y != p.Y || (b[dirOffset]&7) != ((int)p.Direction&7)) return false;
            run = (b[dirOffset]&128) != 0;
            return true;
        }

'''
BEFORE = r'''            bool observeAnimationV193 = AnimationEvidenceV193 && _world.Player != null && !_world.Player.IsDestroyed;
            var animationPlayerV193 = _world.Player;
            int animationXV193 = observeAnimationV193 ? animationPlayerV193.X : 0;
            int animationYV193 = observeAnimationV193 ? animationPlayerV193.Y : 0;
            int animationBodyV193 = observeAnimationV193 ? animationPlayerV193.Graphic : 0;
            bool animationDeadV193 = observeAnimationV193 && animationPlayerV193.IsDead;
            bool animationMountedV193 = observeAnimationV193 && animationPlayerV193.IsMounted;
            if (observeAnimationV193) { AnimationPacketMsV193=time; AnimationPacketIndexV193=index; }
'''
AFTER = r'''            if (observeAnimationV193 && _world.Player != null && !_world.Player.IsDestroyed)
            {
                var p = _world.Player;
                bool mapChange = record.Packet[0] == 0xBF && record.Packet.Length >= 6 && record.Packet[3] == 0 && record.Packet[4] == 8;
                bool discontinuity = record.Packet[0] != 0x97 &&
                    (Math.Abs(p.X-animationXV193)>1 || Math.Abs(p.Y-animationYV193)>1);
                bool boundary = mapChange || discontinuity || p.Graphic != animationBodyV193
                    || p.IsDead != animationDeadV193 || p.IsMounted != animationMountedV193;
                bool hasMode = TryAnimationModeV193(record.Packet, out bool run);
                if (boundary || hasMode)
                {
                    _importer.ObserveAnimationModeV193(boundary, hasMode, run);
                    if (boundary) LocalRunContinuityUntilTickV170=0;
                    Console.WriteLine($"RPV ANIM193 EVIDENCE index={index} t={time} op={record.Packet[0]:X2} boundary={(boundary?1:0)} sample={(hasMode?(run?1:0):-1)} native_run={(p.IsRunning?1:0)} xy={p.X},{p.Y} body={p.Graphic:X4} mounted={(p.IsMounted?1:0)} dead={(p.IsDead?1:0)}");
                }
            }
'''
FRAME = r'''                    // Log only actual native frame advancement for the local player.
                    // last_packet_ms is NOT the frame's original historical timestamp.
                    if (ClassicUO.Game.OfflineReplay.OfflineNativePacketsV164.AnimationEvidenceV193
                        && World.Player != null && Serial == World.Player.Serial
                        && ClassicUO.Game.OfflineReplay.OfflineNativePacketsV164.ReplayTextCutoffMs < 0
                        && ClassicUO.Game.OfflineReplay.OfflineNativePacketsV164.AnimationFrameLogsV193 < 20000)
                    {
                        ClassicUO.Game.OfflineReplay.OfflineNativePacketsV164.AnimationFrameLogsV193++;
                        Console.WriteLine($"RPV ANIM193 FRAME last_packet_ms={ClassicUO.Game.OfflineReplay.OfflineNativePacketsV164.AnimationPacketMsV193} index={ClassicUO.Game.OfflineReplay.OfflineNativePacketsV164.AnimationPacketIndexV193} tick={Time.Ticks} xy={X},{Y} z={Z} body={Graphic:X4} anim_body={id:X4} group={action} frame={AnimIndex} frames={frames.Length} run={(IsRunning?1:0)} walking={(IsWalking?1:0)} mounted={(IsMounted?1:0)} dead={(IsDead?1:0)} server={(AnimationFromServer?1:0)} queue={Steps.Count}");
                    }
'''

def patch_importer(s):
    return once(s,'        private long _lastLocalTileMovementMsV169 = -1;',IMPORTER+'        private long _lastLocalTileMovementMsV169 = -1;')

def patch_native(s):
    s=once(s,'        private readonly struct Record\n',MEMBERS+'        private readonly struct Record\n')
    # Existing pre-dispatch and post-dispatch anchors after all previous patches.
    s=once(s,'            int beforeEquipment = record.Packet[0] == 0x78 ? PlayerEquipmentCount() : -1;',BEFORE+'            int beforeEquipment = record.Packet[0] == 0x78 ? PlayerEquipmentCount() : -1;')
    s=once(s,'            TraceAfterV184(referenceTraceV184, time, index, record.Packet[0]);',AFTER+'            TraceAfterV184(referenceTraceV184, time, index, record.Packet[0]);')
    s=once(s,'            _referenceEpochV184++; _shadowReadyV184 = false;', '            AnimationPacketMsV193 = -1; AnimationPacketIndexV193 = -1;\n            _referenceEpochV184++; _shadowReadyV184 = false;')
    return s

def patch_mobile(s):
    a='                    AnimIndex = (byte)(frameIndex % frames.Length);'
    return once(s,a,a+'\n'+FRAME.rstrip())

def apply(fork):
    root=Path(fork)/'src/ClassicUO.Client/Game'
    targets=[(root/'OfflineReplay/OfflineBootstrapWorldImporter.cs',patch_importer), (root/'OfflineReplay/OfflineNativePacketsV164.cs',patch_native),(root/'GameObjects/Mobile.cs',patch_mobile)]
    output=[(p,f(p.read_text(encoding='utf-8-sig'))) for p,f in targets]
    for p,s in output:p.write_text(s,encoding='utf-8',newline='\n')
    return {'candidate_resync':True,'native_frame_trace':True,'positions_and_timing_changed':False}
