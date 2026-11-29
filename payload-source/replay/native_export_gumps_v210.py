"""Export-only gump snapshot overlay on v208. No packet, clock or pixel changes."""
from pathlib import Path
from native_export_patch_v202 import once
HERE=Path(__file__).resolve().parent

def patch_viewport(s):
    return once(s,'System.IO.File.WriteAllText(temporary, text);','System.IO.File.WriteAllText(temporary, text + ClassicUO.Game.OfflineReplay.OfflineExportGumpsV210.Capture());')

def patch_controller(s):
    s=once(s,'            _offlineExportV202?.ValidateClip(_offlineClip);','''            _offlineExportV202?.ValidateClip(_offlineClip);
            if (_offlineExportV202 != null) ClassicUO.Game.OfflineReplay.OfflineExportGumpsV210.Initialize(UO.World);''')
    return once(s,'''                if (_offlineExportV202 != null)
                    _offlineClip.TickExportV202(_offlineExportV202.TargetMs);''','''                if (_offlineExportV202 != null)
                {
                    _offlineClip.TickExportV202(_offlineExportV202.TargetMs);
                    if (_offlineExportV202.NeedsDraw)
                        ClassicUO.Game.OfflineReplay.OfflineExportGumpsV210.Apply(UO.World, _offlineExportV202.TargetMs);
                }''')

def patch_inventory(s):
    anchor='        private static void OpenContainer(World world, uint serial, bool notify = true)'
    return once(s,anchor,'''        internal static void OpenContainerForExportV210(World world, uint serial)
        {
            if (Active && world.Player != null) OpenContainer(world, serial, false);
        }
'''+anchor)

def apply(fork):
    root=Path(fork)/'src/ClassicUO.Client'; dest=root/'Game/OfflineReplay'; helper=dest/'OfflineExportGumpsV210.cs'
    if helper.exists():raise ValueError('Export gump overlay already installed')
    pairs=[(root/'Game/UI/Gumps/WorldViewportGump.cs',patch_viewport),(root/'GameController.cs',patch_controller),(dest/'OfflineInventoryV119.cs',patch_inventory)]
    updates=[(p,fn(p.read_text(encoding='utf-8-sig'))) for p,fn in pairs]
    source=(HERE/helper.name).read_bytes()
    for p,s in updates:p.write_text(s,encoding='utf-8',newline='\n')
    helper.write_bytes(source)
    return {'gump_layout':True,'packet_driven_gumps_preserved':True,'native_compiled':False}
