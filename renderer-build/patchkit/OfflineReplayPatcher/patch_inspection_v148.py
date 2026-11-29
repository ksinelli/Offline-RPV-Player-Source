"""Incremental patch of the successful v146 source; native runtime unverified."""
import re
from patch_presentation_v109 import once, sha, ADAPTER
H='ClassicUO.Game.OfflineReplay.OfflineInventoryV119'
G='ClassicUO.Game.OfflineReplay.OfflineReplayMode.Enabled'
def inject(s,signature,body):
    # Unique semantic signature, tolerant of line-ending and indentation changes.
    pat=re.compile(re.escape(signature)+r'\s*\{')
    hits=list(pat.finditer(s))
    if len(hits)!=1:raise ValueError(f'Expected one {signature}: found {len(hits)}')
    m=hits[0];return s[:m.end()]+'\n            '+body+s[m.end():]
def patch_actions(s):
    old=f'if ({G}) {{ if (world.Player != null && (serial & 0x7FFFFFFFu) == world.Player.Serial) {{ {H}.OpenPaperdoll(world); return; }} }}'
    s=once(s,old,f'if ({G} && {H}.TryPaperdoll(world, serial)) return;')
    s=inject(s,'public static void SingleClick(World world, uint serial)',f'if ({G} && {H}.TryDescribe(world, serial)) return;')
    s=inject(s,'public static void OpenSkills(World world)',f'if ({G}) {{ ClassicUO.Game.OfflineReplay.OfflineSkillsV148.Open(world); return; }}')
    return inject(s,'public static void Attack(World world, uint serial)',f'if ({G}) {{ {H}.TryPaperdoll(world, serial); return; }}')
def patch_health(s):
    return inject(s,'protected override bool OnMouseDoubleClick(int x, int y, MouseButtonType button)',f'if ({G} && button == MouseButtonType.Left && {H}.TryPaperdoll(World, LocalSerial)) return true;')
def patch_delayed(s):
    return inject(s,'public void Update()',f'if ({G} && IsEnabled && Timer <= Time.Ticks && {H}.TryDescribe(_world, Serial)) {{ Clear(); return; }}')
def patch_importer(s):
    return once(s,'            OfflineVisibilityV146.Apply(delta, PlayerSerial);','            OfflineVisibilityV146.Apply(delta, PlayerSerial);\n            OfflineInventoryV119.Observe(_world, delta);')
def patch_item_mouseup(s):
    # Both GumpPicEquipment and ItemGump use their own item serial and world.
    # Handle the actual UI release, including while the replay clock is paused.
    signature = 'protected override void OnMouseUp(int x, int y, MouseButtonType button)'
    body = (f'if ({G} && button == MouseButtonType.Left && '
            f'{H}.TryDescribe(_gump.World, LocalSerial, _gump)) '
            '{ SelectedObject.Object = _gump.World.Get(LocalSerial); '
            '_gump.World.DelayedObjectClickManager.Clear(LocalSerial); return; }')
    return inject(s, signature, body)

def patch_clip_capacity(s):
    # Keep the bound and reject oversized files before allocating the byte array.
    pattern = r'var\s+bytes\s*=\s*File\.ReadAllBytes\(clipPath\)\s*;\s*if\s*\(bytes\.Length\s*>\s*64\s*\*\s*1024\s*\*\s*1024\)\s*throw\s+new\s+InvalidDataException\("Clip too large"\)\s*;'
    replacement = ('const int maxClipBytes = 128 * 1024 * 1024;\n'
                   '            if (new FileInfo(clipPath).Length > maxClipBytes) throw new InvalidDataException("Clip exceeds 128 MiB limit");\n'
                   '            var bytes = File.ReadAllBytes(clipPath);\n'
                   '            if (bytes.Length > maxClipBytes) throw new InvalidDataException("Clip exceeds 128 MiB limit");')
    matches=list(re.finditer(pattern,s))
    if len(matches)!=1:raise ValueError(f'Expected one native clip size guard, found {len(matches)}')
    m=matches[0];return s[:m.start()]+replacement+s[m.end():]

def apply(fork):
    root=fork/'src/ClassicUO.Client';dest=root/'Game/OfflineReplay';p=dest/'OfflineInventoryV119.cs'
    if 'private const string PinkClipHash' in p.read_text(encoding='utf-8-sig'):raise ValueError('Already patched')
    files=[(dest/'OfflineClipPlayerV62.cs',patch_clip_capacity),(root/'Game/GameActions.cs',patch_actions),(root/'Game/UI/Gumps/HealthBarGump.cs',patch_health),(root/'Game/Managers/DelayedObjectClickManager.cs',patch_delayed),(dest/'OfflineBootstrapWorldImporter.cs',patch_importer),(root/'Game/UI/Controls/PaperDollInteractable.cs',patch_item_mouseup),(root/'Game/UI/Controls/ItemGump.cs',patch_item_mouseup)]
    updates=[(p0,fn(p0.read_text(encoding='utf-8-sig'))) for p0,fn in files]
    for q,s in updates:q.write_text(s,encoding='utf-8',newline='\n')
    p.write_bytes((ADAPTER/'OfflineInventoryV148.cs').read_bytes())
    for src,target in [('OfflineGenericLocomotionV148.cs','OfflineMountedLocomotionV136.cs'),('OfflineGenericStatusV148.cs','OfflineLegacyStatusV116.cs'),('OfflineSkillsV148.cs','OfflineSkillsV148.cs')]:
        (dest/target).write_bytes((ADAPTER/src).read_bytes())
    return {'presentation_hotfix':4,'inspection_overlay':'v148-generic','inventory_source_sha256':sha(p),'max_clip_bytes':128*1024*1024}
