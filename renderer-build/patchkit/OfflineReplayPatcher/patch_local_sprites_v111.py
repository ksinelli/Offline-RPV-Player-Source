"""Cumulative v110 plus optional sparse local observed sprite renderer."""
from patch_remote_sprites_v110 import apply as base_apply
from patch_presentation_v109 import once,sha,ADAPTER

def patch_transport(s):
    s=once(s,'            OfflineRemoteSpritesV110.Load(expected, _end);','            OfflineRemoteSpritesV110.Load(expected, _end);\n            OfflineLocalSpritesV111.Load(expected, _end);')
    s=once(s,'            if (_observed == null) return;', '''            OfflineLocalSpritesV111.SetClock(_failed ? -1 : (long)_position,
                _next == 0 ? -1 : _events[_next-1].GetProperty("index").GetInt32());
            if (_observed == null) return;''')
    return once(s,'OfflineRemoteSpritesV110.Clear();','OfflineRemoteSpritesV110.Clear(); OfflineLocalSpritesV111.Clear();')

def patch_view(s):
    call='ClassicUO.Game.OfflineReplay.OfflineRemoteSpritesV110.Sample(Serial, Graphic, (int)Direction & 7, X, Y, Z, ref animGroup, ref animIndex);'
    if s.count(call)!=2:raise ValueError('Expected two sprite anchors')
    # Preserve existing draw/mouse gate for both helpers; distinct serial sets.
    return s.replace(call,'{\n                '+call+'\n                '+call.replace('OfflineRemoteSpritesV110','OfflineLocalSpritesV111')+'\n            }')

def apply(fork):
    report=base_apply(fork);root=fork/'src/ClassicUO.Client';dest=root/'Game/OfflineReplay';transport=dest/'OfflineClipPlayerV62.cs';view=root/'Game/GameObjects/Views/MobileView.cs';helper=dest/'OfflineLocalSpritesV111.cs'
    if helper.exists():raise ValueError('Already patched')
    t=patch_transport(transport.read_text(encoding='utf-8-sig'));v=patch_view(view.read_text(encoding='utf-8-sig'))
    transport.write_text(t,encoding='utf-8',newline='\n');view.write_text(v,encoding='utf-8',newline='\n');helper.write_bytes((ADAPTER/helper.name).read_bytes())
    report.update(clip_player_sha256=sha(transport),mobile_view_sha256=sha(view),local_sprite_source_sha256=sha(helper));return report
