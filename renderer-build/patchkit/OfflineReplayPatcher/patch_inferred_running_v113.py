"""Cumulative v111 plus opt-in recording-specific running hypothesis."""
from patch_local_sprites_v111 import apply as base_apply
from patch_presentation_v109 import once,sha,ADAPTER

def patch_transport(s):
    s=once(s,'            OfflineLocalSpritesV111.Load(expected, _end);','            OfflineLocalSpritesV111.Load(expected, _end);\n            OfflineLocalRunningV113.Load(expected, _end);')
    s=once(s,'            if (_observed == null) return;', '''            OfflineLocalRunningV113.SetClock(_failed ? -1 : (long)_position,
                _next == 0 ? -1 : _events[_next-1].GetProperty("index").GetInt32());
            if (_observed == null) return;''')
    return once(s,'OfflineLocalSpritesV111.Clear();','OfflineLocalSpritesV111.Clear(); OfflineLocalRunningV113.Clear();')

def patch_view(s):
    call='ClassicUO.Game.OfflineReplay.OfflineLocalSpritesV111.Sample(Serial, Graphic, (int)Direction & 7, X, Y, Z, ref animGroup, ref animIndex);'
    if s.count(call)!=2:raise ValueError('Expected two local sprite anchors')
    # Observations override the broader hypothesis, when both enabled.
    return s.replace(call,call.replace('OfflineLocalSpritesV111','OfflineLocalRunningV113')+'\n                '+call)

def apply(fork):
    report=base_apply(fork);root=fork/'src/ClassicUO.Client';dest=root/'Game/OfflineReplay';transport=dest/'OfflineClipPlayerV62.cs';view=root/'Game/GameObjects/Views/MobileView.cs';helper=dest/'OfflineLocalRunningV113.cs'
    if helper.exists():raise ValueError('Already patched')
    t=patch_transport(transport.read_text(encoding='utf-8-sig'));v=patch_view(view.read_text(encoding='utf-8-sig'))
    transport.write_text(t,encoding='utf-8',newline='\n');view.write_text(v,encoding='utf-8',newline='\n');helper.write_bytes((ADAPTER/helper.name).read_bytes())
    report.update(clip_player_sha256=sha(transport),mobile_view_sha256=sha(view),inferred_running_source_sha256=sha(helper));return report
