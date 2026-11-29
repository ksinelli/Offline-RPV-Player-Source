"""Cumulative v135 plus evidence-bound mounted group selection in native animation code."""
import re
from patch_housing_v135 import apply as base_apply
from patch_presentation_v109 import once,sha,ADAPTER
ANCHOR='''            bool isWalking = mobile.IsWalking;
            bool isRun = mobile.IsRunning;
            if (mobile.Steps.Count != 0)
            {
                isWalking = true;
                ref Step step = ref mobile.Steps.Front();
                isRun = step.Run;
            }'''
HOOK='''
            // RPV coordinates bypass the native step queue. Supply movement mode to the
            // shared rider/mount animation selector, without adding visual movement.
            if (ClassicUO.Game.OfflineReplay.OfflineMountedLocomotionV136.TryMode(mobile, out bool replayRun))
            {
                isWalking = true;
                isRun = replayRun;
                result = 0xFF;
            }'''
# Match the expected statements, not their exact indentation/newlines. Do not
# silently skip the hook or patch a different animation routine.
_ANIMATION_BLOCK = re.compile(
    r"(?m)^(?P<indent>[ \t]*)bool\s+(?P<walk>isWalking|iswalking)\s*=\s*mobile\s*\.\s*IsWalking\s*;\s*"
    r"bool\s+(?P<run>isRun|isrun)\s*=\s*mobile\s*\.\s*IsRunning\s*;\s*"
    r"if\s*\(\s*mobile\s*\.\s*Steps\s*\.\s*Count\s*!=\s*0\s*\)\s*\{\s*"
    r"(?P=walk)\s*=\s*true\s*;\s*"
    r"ref\s+(?:readonly\s+)?(?:Step|var)\s+(?P<step>[A-Za-z_][A-Za-z_0-9]*)\s*=\s*ref\s+mobile\s*\.\s*Steps\s*\.\s*Front\s*\(\s*\)\s*;\s*"
    r"(?P=run)\s*=\s*(?P=step)\s*\.\s*Run\s*;\s*\}"
)

def patch_animation(s):
    if 'OfflineMountedLocomotionV136.TryMode' in s:
        raise ValueError('Mounted animation hook already present; start from the unpatched base build')
    matches = list(_ANIMATION_BLOCK.finditer(s))
    if len(matches) != 1:
        lines = s.splitlines()
        hits = [i for i, line in enumerate(lines) if any(key in line for key in ('IsWalking', 'IsRunning', 'Steps.Front', 'GetGroupForAnimation'))]
        context = sorted({j for i in hits for j in range(max(0, i-4), min(len(lines), i+10))})
        excerpt = '\n'.join(f'{j+1}: {lines[j]}' for j in context[:100])
        raise ValueError(f'Mounted animation: expected one movement block, found {len(matches)}. '
                         'Please send this diagnostic or MobileAnimation.cs.\n' + excerpt)
    m = matches[0]
    hook = HOOK.replace('isWalking =', m['walk']+' =').replace('isRun =', m['run']+' =')
    return s[:m.end()] + hook + s[m.end():]
def patch_importer(s):
    s=once(s,'            OfflineGhostRunningV116.Reset();','            OfflineGhostRunningV116.Reset();\n            OfflineMountedLocomotionV136.Reset();')
    return once(s,'            ApplyRecordedHouse(delta);','            ApplyRecordedHouse(delta);\n            OfflineMountedLocomotionV136.Apply(delta, PlayerSerial);')
def patch_transport(s):
    s=once(s,'            if (_observed == null) return;', '''            OfflineMountedLocomotionV136.SetClock(_failed ? -1 : (long)_position,
                _next == 0 ? -1 : _events[_next-1].GetProperty("index").GetInt32());
            if (_observed == null) return;''')
    return once(s,'OfflineGhostRunningV116.Reset();','OfflineGhostRunningV116.Reset(); OfflineMountedLocomotionV136.Reset();')
def apply(fork):
    report=base_apply(fork);root=fork/'src/ClassicUO.Client';dest=root/'Game/OfflineReplay'
    for p,fn,key in [(dest/'OfflineBootstrapWorldImporter.cs',patch_importer,'importer_sha256'),(dest/'OfflineClipPlayerV62.cs',patch_transport,'clip_player_sha256'),(root/'Game/GameObjects/MobileAnimation.cs',patch_animation,'mobile_animation_sha256')]:
        p.write_text(fn(p.read_text(encoding='utf-8-sig')),encoding='utf-8',newline='\n');report[key]=sha(p)
    helper=dest/'OfflineMountedLocomotionV136.cs';helper.write_bytes((ADAPTER/helper.name).read_bytes());report['mounted_mode_source_sha256']=sha(helper);return report
