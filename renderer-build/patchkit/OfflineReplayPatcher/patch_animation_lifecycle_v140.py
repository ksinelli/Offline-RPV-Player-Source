"""Source-only replay animation ownership, movement preemption and finite return.
Never alter coordinates, timing, packet fields, action mappings or live animation rules.
"""
import re
from patch_mounted_locomotion_v136 import apply as base_apply
from patch_presentation_v109 import once, sha

REPEAT_BLOCK='''                        if (_animationRepeat)
                        {
                            _animationRepeatModeCount = _animationRepeateMode;
                            _animationRepeat = false;
                        }
                        else
                        {
                            SetAnimation(0xFF);
                        }'''
REPEAT_PATCH='''                        if (OfflineRecordedAnimationV140)
                        {
                            // A finite legacy repeat flag requests a single return trip.
                            // The zero counter in the live branch otherwise loops forever.
                            int count = Math.Min(fc, frames.Length);
                            if (_animationRepeat && count > 1)
                            {
                                _animationRepeat = false;
                                _animationRepeateMode = 1;
                                _animationRepeatModeCount = 1;
                                _isAnimationForwardDirection = !_isAnimationForwardDirection;
                                frameIndex = _isAnimationForwardDirection ? 1 : count - 2;
                            }
                            else
                            {
                                SetAnimation(0xFF);
                                frameIndex = 0;
                            }
                        }
                        else '''+REPEAT_BLOCK.lstrip()

# Historically pinned ClassicUO code keeps this control flow but source formatting
# may differ from the older snapshot used to create the v140 literal anchor.
# Match every required statement in order and exactly one branch before writing.
_REPEAT_BRANCH = re.compile(
    r"(?m)^(?P<indent>[ \t]*)if\s*\(\s*_animationRepeat\s*\)\s*\{\s*"
    r"_animationRepeatModeCount\s*=\s*_animationRepeateMode\s*;\s*"
    r"_animationRepeat\s*=\s*false\s*;\s*\}\s*"
    r"else\s*\{\s*SetAnimation\s*\(\s*0xFF\s*\)\s*;\s*\}"
)

def patch_repeat_branch(s):
    hits=list(_REPEAT_BRANCH.finditer(s))
    if len(hits)!=1:
        # This is a hard failure by design. Include the actual source surroundings
        # so a screenshot or diagnostic log reveals why, without requesting a
        # separate 30-kB C# file on every unsuccessful run.
        lines=s.splitlines()
        candidates=[i for i,line in enumerate(lines) if '_animationRepeat)' in line]
        context=[]
        for i in candidates[:3]:
            context.extend(f'{j+1}: {lines[j]}' for j in range(max(0,i-3),min(len(lines),i+15)))
        raise ValueError('v140 animation repeat branch: expected one semantic match, found '
                         +str(len(hits))+'; matching if-lines='+str(len(candidates))
                         +'\n'+ '\n'.join(context[:70]))
    hit=hits[0]
    original=hit.group(0)
    # Keep the matched existing branch. In native mode, only the recorded finite
    # animation needs adjusted repeat handling; normal client flow is unchanged.
    indent=hit.group('indent')
    guard="""if (OfflineRecordedAnimationV140)
                        {
                            // Recorded finite animation: perform a single return leg.
                            int count = Math.Min(fc, frames.Length);
                            if (_animationRepeat && count > 1)
                            {
                                _animationRepeat = false;
                                _animationRepeateMode = 1;
                                _animationRepeatModeCount = 1;
                                _isAnimationForwardDirection = !_isAnimationForwardDirection;
                                frameIndex = _isAnimationForwardDirection ? 1 : count - 2;
                            }
                            else
                            {
                                SetAnimation(0xFF);
                                frameIndex = 0;
                            }
                        }
                        else """
    # The branch is at the exact original indentation and cannot change native
    # animation conditions outside our recorded-replay guard.
    replacement=indent+guard+original.lstrip()
    return s[:hit.start()]+replacement+s[hit.end():]

def patch_mobile(s):
    s=once(s,'        public bool AnimationFromServer;','        public bool AnimationFromServer;\n        internal bool OfflineRecordedAnimationV140;')
    s=once(s,'            _animationGroup = id;','            OfflineRecordedAnimationV140 = false;\n            _animationGroup = id;')
    s=once(s,'            if (!IsMounted && !InWarMode && ExecuteAnimation)\n            {','            if (!IsMounted && !InWarMode && ExecuteAnimation)\n            {\n                OfflineRecordedAnimationV140 = false;')
    return patch_repeat_branch(s)

REMOTE_CALL='''                UpsertMobile(mob, packetId == 0x20 || packetId == 0x77 || packetId == 0x78);'''
PLAYER_STEP='''            if (packetId == 0x97 && !landmarkApplied && !TryApplyAcknowledgedPreview(delta, t)) ApplyForcedStep(delta.GetProperty("forced_direction").GetByte(), t);'''

def patch_importer(s):
    s=once(s,'                if (forward && count != 0) mobile.AnimationFrameCount = count;', '                mobile.OfflineRecordedAnimationV140 = true;\n                if (forward && count != 0) mobile.AnimationFrameCount = count;')
    s=once(s,'&& mobile.AnimationFromServer)\n                mobile.SetAnimation(0xFF);','&& mobile.AnimationFromServer && mobile.OfflineRecordedAnimationV140)\n                mobile.SetAnimation(0xFF);')
    s=once(s,'            int packetId = delta.GetProperty("packet_id").GetInt32();','''            int packetId = delta.GetProperty("packet_id").GetInt32();
            var beforePlayer = _world.Player;
            int beforeX = beforePlayer.X, beforeY = beforePlayer.Y, beforeZ = beforePlayer.Z;
            int beforeFacing = (int)beforePlayer.Direction & 7;''')
    s=once(s,REMOTE_CALL,'''                UpsertMobile(mob, packetId == 0x20 || packetId == 0x77 || packetId == 0x78,
                    packetId == 0x77 || packetId == 0x78 || packetId == 0x20);''')
    s=once(s,PLAYER_STEP,PLAYER_STEP+'''
            // Acknowledged movement is applied before the animation of this packet.
            // Interrupt only the previous recorded action and only on a changed pose.
            if ((packetId == 0x97 || packetId == 0x20 || packetId == 0x77 || packetId == 0x78) &&
                ReferenceEquals(beforePlayer, _world.Player) &&
                (beforePlayer.X != beforeX || beforePlayer.Y != beforeY || beforePlayer.Z != beforeZ ||
                 ((int)beforePlayer.Direction & 7) != beforeFacing))
                ForgetRecordedAnimation(PlayerSerial, beforePlayer);''')
    s=once(s,'private void UpsertMobile(JsonElement data, bool authoritativePlayerPosition = true)', 'private void UpsertMobile(JsonElement data, bool authoritativePlayerPosition = true, bool replayPosePacket = false)')
    s=once(s,'            ushort nextBody = checked((ushort)data.GetProperty("body").GetInt32());','''            if (replayPosePacket && serial != PlayerSerial && mobile.OfflineRecordedAnimationV140 &&
                (mobile.X != data.GetProperty("x").GetInt32() || mobile.Y != data.GetProperty("y").GetInt32() ||
                 mobile.Z != data.GetProperty("z").GetInt32() ||
                 ((int)mobile.Direction & 7) != (data.GetProperty("direction").GetInt32() & 7)))
                ForgetRecordedAnimation(serial, mobile);
            ushort nextBody = checked((ushort)data.GetProperty("body").GetInt32());''')
    return s

def apply(fork):
    report=base_apply(fork);root=fork/'src/ClassicUO.Client'; paths=[root/'Game/OfflineReplay/OfflineBootstrapWorldImporter.cs',root/'Game/GameObjects/Mobile.cs']
    updates=[fn(p.read_text(encoding='utf-8-sig')) for p,fn in zip(paths,(patch_importer,patch_mobile))]
    for p,s in zip(paths,updates):p.write_text(s,encoding='utf-8',newline='\n')
    report.update(importer_sha256=sha(paths[0]),mobile_status_sha256=sha(paths[1]),animation_lifecycle='v140_source_only')
    return report
