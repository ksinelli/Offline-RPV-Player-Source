"""Cumulative v109 plus opt-in sprite-only experimental track."""
from patch_presentation_v109 import apply as base_apply, once, sha, ADAPTER

def patch_transport(s):
    s=once(s,'            Console.WriteLine($"Offline RPV: {_events.GetArrayLength()} packets ready;', '''            OfflineRemoteSpritesV110.Load(expected, _end);
            Console.WriteLine($"Offline RPV: {_events.GetArrayLength()} packets ready;''')
    s=once(s,'            if (_observed == null) return;', '''            OfflineRemoteSpritesV110.SetClock(_failed ? -1 : (long)_position,
                _next == 0 ? -1 : _events[_next-1].GetProperty("index").GetInt32());
            if (_observed == null) return;''')
    s=once(s,'public void Dispose() {','public void Dispose() { OfflineRemoteSpritesV110.Clear();')
    return s

def patch_view(s):
    anchor='            byte animIndex = AnimIndex;'
    # both draw and pixel selection use the same conditional pose. No mobile field writes.
    if s.count(anchor)!=2:raise ValueError('Expected exactly two native pose anchors')
    return s.replace(anchor,anchor+'''
            if (ClassicUO.Game.OfflineReplay.OfflineReplayMode.Enabled && !AnimationFromServer && !IsMounted && !InWarMode && FindItemByLayer((Layer)1) == null && FindItemByLayer((Layer)2) == null)
                ClassicUO.Game.OfflineReplay.OfflineRemoteSpritesV110.Sample(Serial, Graphic, (int)Direction & 7, X, Y, Z, ref animGroup, ref animIndex);''')

def apply(fork):
    report=base_apply(fork);root=fork/'src/ClassicUO.Client';dest=root/'Game/OfflineReplay'
    transport=dest/'OfflineClipPlayerV62.cs';view=root/'Game/GameObjects/Views/MobileView.cs';helper=dest/'OfflineRemoteSpritesV110.cs'
    if helper.exists():raise ValueError('Already patched')
    t=patch_transport(transport.read_text(encoding='utf-8-sig'));v=patch_view(view.read_text(encoding='utf-8-sig'))
    transport.write_text(t,encoding='utf-8',newline='\n');view.write_text(v,encoding='utf-8',newline='\n');helper.write_bytes((ADAPTER/helper.name).read_bytes())
    report.update(clip_player_sha256=sha(transport),mobile_view_sha256=sha(view),remote_sprite_source_sha256=sha(helper));return report
