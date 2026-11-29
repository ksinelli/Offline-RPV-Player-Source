"""Cumulative v114 plus recording-specific guild-bar hue and terminal running windows."""
from patch_corner_running_v114 import apply as base_apply
from patch_presentation_v109 import sha,ADAPTER,once
ANCHOR='            if (LocalSerial == World.Player)\n            {\n                if (World.Player.InWarMode != _oldWarMode)'
CLASSIC='    internal class HealthBarGump : BaseHealthBarGump'
GUARD='ClassicUO.Game.OfflineReplay.OfflineCtfTeamBarsV115.KeepGreen(LocalSerial, entity)'
def patch_healthbars(s):
    if s.count(CLASSIC)!=1:raise ValueError('Expected classic healthbar class')
    a,b=s.split(CLASSIC)
    # Leave HP fill, range flag, targeting, party membership and dead state alone.
    line='            if (_background != null && '+GUARD
    a=once(a,ANCHOR,line+' && !ProfileManager.CurrentProfile.CBBlackBGToggled)\n                _background.Hue = Notoriety.GetHue((NotorietyFlag)2);\n'+ANCHOR)
    b=once(b,ANCHOR,line+')\n                _background.Hue = Notoriety.GetHue((NotorietyFlag)2);\n'+ANCHOR)
    return a+CLASSIC+b

def patch_hooks(s):
    if 'OfflineLocalRunningV114.' not in s:raise ValueError('Missing v114 hook')
    return s.replace('OfflineLocalRunningV114.','OfflineLocalRunningV115.')

def apply(fork):
    report=base_apply(fork);root=fork/'src/ClassicUO.Client';dest=root/'Game/OfflineReplay';transport=dest/'OfflineClipPlayerV62.cs';view=root/'Game/GameObjects/Views/MobileView.cs';health=root/'Game/UI/Gumps/HealthBarGump.cs';running=dest/'OfflineLocalRunningV115.cs';team=dest/'OfflineCtfTeamBarsV115.cs'
    if running.exists() or team.exists():raise ValueError('Already patched')
    for p in (transport,view):p.write_text(patch_hooks(p.read_text(encoding='utf-8-sig')),encoding='utf-8',newline='\n')
    health.write_text(patch_healthbars(health.read_text(encoding='utf-8-sig')),encoding='utf-8',newline='\n')
    for p in (running,team):p.write_bytes((ADAPTER/p.name).read_bytes())
    report.update(clip_player_sha256=sha(transport),mobile_view_sha256=sha(view),terminal_running_source_sha256=sha(running),team_bar_source_sha256=sha(team),healthbar_sha256=sha(health));return report
