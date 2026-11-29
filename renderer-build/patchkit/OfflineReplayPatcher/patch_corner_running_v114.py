"""Cumulative v113 plus expanded local turn-bounded hypothesis and native counters."""
from patch_inferred_running_v113 import apply as base_apply
from patch_presentation_v109 import sha,ADAPTER

def patch_hooks(s):
    if 'OfflineLocalRunningV113.' not in s:raise ValueError('Missing previous local sprite hook')
    return s.replace('OfflineLocalRunningV113.','OfflineLocalRunningV114.')

def apply(fork):
    report=base_apply(fork);root=fork/'src/ClassicUO.Client';dest=root/'Game/OfflineReplay';transport=dest/'OfflineClipPlayerV62.cs';view=root/'Game/GameObjects/Views/MobileView.cs';helper=dest/'OfflineLocalRunningV114.cs'
    if helper.exists():raise ValueError('Already patched')
    for p in (transport,view):p.write_text(patch_hooks(p.read_text(encoding='utf-8-sig')),encoding='utf-8',newline='\n')
    helper.write_bytes((ADAPTER/helper.name).read_bytes())
    report.update(clip_player_sha256=sha(transport),mobile_view_sha256=sha(view),corner_running_source_sha256=sha(helper));return report
