"""Build from v114, retain v115 locomotion but NOT its out-of-range override."""
from patch_corner_running_v114 import apply as base_apply
from patch_presentation_v109 import once,sha,ADAPTER
from patch_team_locomotion_v115 import patch_hooks

def patch_mobile(s):
    # Native poison bit is version-dependent; in this exact old recording 0x04 is poison.
    s=once(s,'public bool IsPoisoned =>\n', 'public bool IsPoisoned =>\n            ClassicUO.Game.OfflineReplay.OfflineLegacyStatusV116.Active ? (Flags & Flags.Poisoned) != 0 :\n')
    s=once(s,'public bool IsFlying =>\n', 'public bool IsFlying =>\n            !ClassicUO.Game.OfflineReplay.OfflineLegacyStatusV116.Active &&\n')
    s=once(s,'public NotorietyFlag NotorietyFlag;', '''private NotorietyFlag _recordedNotorietyFlag;
        public NotorietyFlag NotorietyFlag
        {
            get => ClassicUO.Game.OfflineReplay.OfflineLegacyStatusV116.Notoriety(Serial, _recordedNotorietyFlag);
            set => _recordedNotorietyFlag = value;
        }''')
    return s

def patch_importer(s):
    s=once(s,'public void ResetSnapshot(string path)\n        {','public void ResetSnapshot(string path)\n        {\n            OfflineGhostRunningV116.Reset();')
    s=once(s,'            int packetId = delta.GetProperty("packet_id").GetInt32();','            OfflineGhostRunningV116.Before(_world.Player);\n            int packetId = delta.GetProperty("packet_id").GetInt32();')
    return once(s,'            CurrentReplayTimeMs = t;','            OfflineGhostRunningV116.After(_world.Player, delta.GetProperty("index").GetInt32());\n            CurrentReplayTimeMs = t;')

def patch_transport(s):
    s=patch_hooks(s)
    s=once(s,'            if (_observed == null) return;', '''            OfflineGhostRunningV116.SetClock(_failed ? -1 : (long)_position,
                _next == 0 ? -1 : _events[_next-1].GetProperty("index").GetInt32());
            if (_observed == null) return;''')
    return once(s,'OfflineLocalRunningV115.Clear();','OfflineLocalRunningV115.Clear(); OfflineGhostRunningV116.Reset();')

def patch_view(s):
    s=patch_hooks(s);anchor='            byte animIndex = AnimIndex;'
    if s.count(anchor)!=2:raise ValueError('Unexpected sprite anchors')
    return s.replace(anchor,anchor+'''
            if (!AnimationFromServer && !IsMounted && Graphic == 402 && FindItemByLayer((Layer)22)?.Graphic == 8270)
                ClassicUO.Game.OfflineReplay.OfflineGhostRunningV116.Sample(Serial, Graphic, (int)Direction & 7, X, Y, Z, ref animGroup, ref animIndex);''')

def apply(fork):
    report=base_apply(fork);root=fork/'src/ClassicUO.Client';dest=root/'Game/OfflineReplay';files=[dest/'OfflineBootstrapWorldImporter.cs',dest/'OfflineClipPlayerV62.cs',root/'Game/GameObjects/Views/MobileView.cs',root/'Game/GameObjects/Mobile.cs']; funcs=[patch_importer,patch_transport,patch_view,patch_mobile]
    for p,f in zip(files,funcs):p.write_text(f(p.read_text(encoding='utf-8-sig')),encoding='utf-8',newline='\n')
    for name in ('OfflineLocalRunningV115.cs','OfflineGhostRunningV116.cs','OfflineLegacyStatusV116.cs'):
        p=dest/name
        if p.exists():raise ValueError('Already patched')
        p.write_bytes((ADAPTER/name).read_bytes())
    health=root/'Game/UI/Gumps/HealthBarGump.cs'
    if 'OfflineCtfTeamBarsV115' in health.read_text(encoding='utf-8-sig'):raise ValueError('Out-of-range healthbar override present')
    report.update(importer_sha256=sha(files[0]),clip_player_sha256=sha(files[1]),mobile_view_sha256=sha(files[2]),mobile_status_sha256=sha(files[3]),terminal_running_source_sha256=sha(dest/'OfflineLocalRunningV115.cs'),ghost_running_source_sha256=sha(dest/'OfflineGhostRunningV116.cs'),legacy_status_source_sha256=sha(dest/'OfflineLegacyStatusV116.cs'),healthbar_sha256=sha(health));return report
