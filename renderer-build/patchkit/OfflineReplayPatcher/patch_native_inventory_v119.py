"""Cumulative v116 + recorded local inventory and native UI, no live actions."""
from patch_status_ghost_v116 import apply as base_apply
from patch_presentation_v109 import once, sha, ADAPTER
GUARD='ClassicUO.Game.OfflineReplay.OfflineReplayMode.Enabled'
HELPER='ClassicUO.Game.OfflineReplay.OfflineInventoryV119'

def patch_importer(s):
    s=once(s,'        private bool _loaded;', '''        private bool _loaded;
        public void OpenReplayBackpack() => OfflineInventoryV119.OpenBackpack(_world);
        public void OpenReplayPaperdoll() => OfflineInventoryV119.OpenPaperdoll(_world);
        public void CaptureReplayInventoryGumps() => OfflineInventoryV119.CaptureOpenGumps(_world);
        public void RestoreReplayInventoryGumps() => OfflineInventoryV119.RestoreOpenGumps(_world);
''')
    s=once(s,'            writer.WriteStartObject("api_calls");','            OfflineInventoryV119.WriteDiagnostics(writer);\n            writer.WriteStartObject("api_calls");')
    s=once(s,'            _loaded = true;','            _loaded = true;\n            OfflineInventoryV119.Reset(_world);')
    s=once(s,'            foreach (JsonElement id in delta.GetProperty("items_remove").EnumerateArray())','            OfflineInventoryV119.Before(_world, delta.GetProperty("index").GetInt32() + 1);\n            foreach (JsonElement id in delta.GetProperty("items_remove").EnumerateArray())')
    return once(s,'            CurrentReplayTimeMs = t;','            OfflineInventoryV119.After(_world);\n            CurrentReplayTimeMs = t;')

def patch_transport(s):
    s=once(s,'                _importer.ResetSnapshot(_bootstrapPath);','                _importer.CaptureReplayInventoryGumps();\n                _importer.ResetSnapshot(_bootstrapPath);')
    s=once(s,'                _position = target;\n                _failed = false;','                _importer.RestoreReplayInventoryGumps();\n                _position = target;\n                _failed = false;')
    return once(s,'                else if (cmd == "fit") _fitViewport();','''                else if (cmd == "fit") _fitViewport();
                else if (cmd == "open_backpack") _importer.OpenReplayBackpack();
                else if (cmd == "open_paperdoll") _importer.OpenReplayPaperdoll();''')

def patch_actions(s):
    for name,body in [('public static void DoubleClick(World world, uint serial)',f'if ({HELPER}.TryDoubleClick(world, serial)) return;'),('public static void OpenPaperdoll(World world, uint serial)',f'if (world.Player != null && (serial & 0x7FFFFFFFu) == world.Player.Serial) {{ {HELPER}.OpenPaperdoll(world); return; }}'),('public static bool OpenBackpack(World world)',f'{HELPER}.OpenBackpack(world); return world.Player != null && world.Player.FindItemByLayer(Layer.Backpack) != null;'),('public static void DropItem(uint serial, int x, int y, int z, uint container)','return;'),('public static void Equip(World world, uint container = 0)','return;')]:
        anchor=name+'\n        {';s=once(s,anchor,anchor+f'\n            if ({GUARD}) {{ {body} }}')
    anchor='            bool is_gump = false\n        )\n        {'
    return once(s,anchor,anchor+f'\n            if ({GUARD}) return false;')

def patch_controller(s):
    # Hook after Keyboard.OnKeyDown, so the actual SDL modifier is already updated.
    anchor='                    Keyboard.OnKeyDown(sdlEvent->key);'
    return once(s,anchor,anchor+f'''
                    if ({GUARD} && _offlineClip != null && Keyboard.Alt && !Keyboard.Ctrl)
                    {{
                        if ((SDL_Keycode)sdlEvent->key.key == SDL_Keycode.SDLK_I) {{ {HELPER}.OpenBackpack(UO.World); break; }}
                        if ((SDL_Keycode)sdlEvent->key.key == SDL_Keycode.SDLK_P) {{ {HELPER}.OpenPaperdoll(UO.World); break; }}
                    }}''')

def patch_container(s):
    anchor='                itemControl.IsVisible = !IsMinimized;'
    return once(s,anchor,anchor+f'''
                if ({HELPER}.IsRecordedContent(World, item.Serial))
                {{
                    itemControl.CanPickUp = false;
                    itemControl.SetTooltip($"[Replay] Recorded quantity: {{item.Amount}}");
                }}''')

def apply(fork):
    report=base_apply(fork);root=fork/'src/ClassicUO.Client';dest=root/'Game/OfflineReplay'
    for rel,func,key in [('Game/OfflineReplay/OfflineBootstrapWorldImporter.cs',patch_importer,'importer_sha256'),('Game/OfflineReplay/OfflineClipPlayerV62.cs',patch_transport,'clip_player_sha256'),('Game/GameActions.cs',patch_actions,'inventory_actions_sha256'),('Game/UI/Gumps/ContainerGump.cs',patch_container,'inventory_container_sha256'),('GameController.cs',patch_controller,'controller_sha256')]:
        p=root/rel;p.write_text(func(p.read_text(encoding='utf-8-sig')),encoding='utf-8',newline='\n');report[key]=sha(p)
    p=dest/'OfflineInventoryV119.cs';p.write_bytes((ADAPTER/p.name).read_bytes());report['inventory_source_sha256']=sha(p)
    return report
