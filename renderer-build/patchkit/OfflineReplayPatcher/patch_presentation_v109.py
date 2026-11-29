"""Cumulative v108 plus literal spell text and recording-scoped collector appearance."""
from patch_status_text_v108 import generate as base_generate, once, sha, ADAPTER

GUARD='ClassicUO.Game.OfflineReplay.OfflineCtfVisibilityV109.Suppress(Serial, Graphic)'

def patch_mobile_view(s):
    for signature in ('public override bool Draw(UltimaBatcher2D batcher, int posX, int posY, float depth)', 'public override bool CheckMouseSelection()'):
        anchor=signature+'\n        {'
        s=once(s,anchor,anchor+'\n            if ('+GUARD+') return false;')
    return s

def patch_message_manager(s):
    # Do not modify live-client settings. Even if a replay profile is changed later,
    # incoming recorded spell text must not be converted by the native formatter.
    for prop in ('EnabledSpellFormat','EnabledSpellHue'):
        anchor='currentProfile != null && currentProfile.'+prop
        s=once(s,anchor,'!ClassicUO.Game.OfflineReplay.OfflineReplayMode.Enabled && '+anchor)
    return s

def generate(importer,transport,world,controller):
    importer,transport,world,controller=base_generate(importer,transport,world,controller)
    importer=once(importer,'else text = m.TryGetProperty("power_words", out var words) ? words.GetString() : m.GetProperty("text").GetString();','else text = m.GetProperty("text").GetString(); // Preserve recorded spell names, incantations, or both.')
    # Name evidence is still applied by ApplyRecordedStatusAndName during seek and play.
    # Do not draw hovering name labels for the four invisible collectors.
    importer=once(importer,'if (parent != null && parent.IsDestroyed) parent = null;','''if (parent != null && parent.IsDestroyed) parent = null;
                if (parent is Mobile collector && m.GetProperty("type").GetByte() == 6 &&
                    OfflineCtfVisibilityV109.Suppress(collector.Serial, collector.Graphic)) return;''')
    return importer,transport,world,controller

def apply(fork):
    root=fork/'src/ClassicUO.Client';dest=root/'Game/OfflineReplay'
    files=[dest/'OfflineBootstrapWorldImporter.cs',dest/'OfflineClipPlayerV62.cs',root/'Game/World.cs',root/'GameController.cs']
    refs=[ADAPTER/'OfflineBootstrapWorldImporter_v61.cs',ADAPTER/'OfflineClipPlayerV62.cs']
    if any(p.read_bytes()!=q.read_bytes() for p,q in zip(files,refs)):raise ValueError('v65 adapter differs from reference')
    view=root/'Game/GameObjects/Views/MobileView.cs';message=root/'Game/Managers/MessageManager.cs'
    mid=dest/'OfflineObservedMidpointsV106.cs';visibility=dest/'OfflineCtfVisibilityV109.cs'
    if mid.exists() or visibility.exists():raise ValueError('Replay source already exists')
    updated=generate(*(p.read_text(encoding='utf-8-sig') for p in files))
    view_text=patch_mobile_view(view.read_text(encoding='utf-8-sig')); message_text=patch_message_manager(message.read_text(encoding='utf-8-sig'))
    for p,s in zip(files+[view,message],list(updated)+[view_text,message_text]):p.write_text(s,encoding='utf-8',newline='\n')
    for p in (mid,visibility):p.write_bytes((ADAPTER/p.name).read_bytes())
    return dict(importer_sha256=sha(files[0]),clip_player_sha256=sha(files[1]),world_sha256=sha(files[2]),controller_sha256=sha(files[3]),midpoint_source_sha256=sha(mid),mobile_view_sha256=sha(view),message_manager_sha256=sha(message),visibility_source_sha256=sha(visibility))
