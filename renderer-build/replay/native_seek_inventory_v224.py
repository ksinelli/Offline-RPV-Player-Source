"""Seek-only container presentation fix; retain recorded item state."""
from pathlib import Path
from native_seek_ui_v222 import once
from native_ui_compat_v197 import in_method

SEEK = 'ClassicUO.Game.OfflineReplay.OfflineNativePacketsV164.IsSeekTextSuppressedV179'
ANCHOR = "            ushort graphic = p.ReadUInt16BE();"
GUARD = """
            // v224: historical ordinary container opens carry a state reset,
            // but skipped-time window creation and opening sounds are not state.
            if (""" + SEEK + """ && graphic != 0xFFFF && graphic != 0x0030)
            {
                Item recordedContainer = world.Items.Get(serial);
                if (recordedContainer != null)
                {
                    // Match the original corpse/grid-only early-return behavior.
                    if (recordedContainer.IsCorpse && ProfileManager.CurrentProfile.GridLootType == 1)
                        return;
                    recordedContainer.Opened = true;
                    if (!recordedContainer.IsCorpse)
                        ClearContainerAndRemoveItems(world, recordedContainer);
                }
                return;
            }
"""

def patch_packets(s):
    return in_method(s, 'OpenContainer', lambda m: once(m, ANCHOR, ANCHOR + GUARD))

OLD_FIELD = 'private static uint[] _reopen = Array.Empty<uint>();'
NEW_FIELD = 'private static (uint Serial, Point Position, bool Minimized)[] _reopen = Array.Empty<(uint, Point, bool)>();'
OLD_RESET = '_reopen = Array.Empty<uint>(); _reopenPaperdoll = false;'
NEW_RESET = '_reopen = Array.Empty<(uint, Point, bool)>(); _reopenPaperdoll = false;'
OLD_CAPTURE = '            _reopen = new[] { Id(root) }.Concat(_owned.Keys).Where(s => UIManager.GetGump<ContainerGump>(s) != null).ToArray();'
NEW_CAPTURE = """            _reopen = new[] { Id(root) }.Concat(_owned.Keys).Distinct()
                .Select(s => UIManager.GetGump<ContainerGump>(s))
                .Where(g => g != null && !g.IsDisposed)
                .Select(g => (g.LocalSerial, g.Location, g.IsMinimized)).ToArray();"""
OLD_RESTORE = '            foreach (uint serial in _reopen) OpenContainer(world, serial, false);'
NEW_RESTORE = """            foreach (var saved in _reopen)
            {
                // OpenContainer uses reconstructed contents and no opening sound.
                OpenContainer(world, saved.Serial, false);
                var gump = UIManager.GetGump<ContainerGump>(saved.Serial);
                if (gump != null && !gump.IsDisposed)
                {
                    gump.IsMinimized = saved.Minimized;
                    gump.Location = saved.Position;
                }
            }"""

def patch_inventory(s):
    s = once(s, OLD_FIELD, NEW_FIELD)
    if s.count(OLD_RESET) != 2:
        raise ValueError('Unexpected inventory capture/restore reset anchors')
    s = s.replace(OLD_RESET, NEW_RESET)
    s = once(s, OLD_CAPTURE, NEW_CAPTURE)
    return once(s, OLD_RESTORE, NEW_RESTORE)


def apply(fork):
    root = Path(fork) / 'src/ClassicUO.Client'
    pairs = [(root/'Network/PacketHandlers.cs', patch_packets),
             (root/'Game/OfflineReplay/OfflineInventoryV119.cs', patch_inventory)]
    revised = [(p, fn(p.read_text(encoding='utf-8-sig'))) for p, fn in pairs]
    for p, s in revised:
        p.write_text(s, encoding='utf-8', newline='\n')
    return {'ordinary_container_open_presentation_suppressed_during_seek': True,
            'container_open_state_and_clear_preserved': True,
            'local_inventory_positions_and_minimized_state_restored': True,
            'forward_packet_dispatch_and_export_clock_unchanged': True,
            'spellbook_and_vendor_handlers_unchanged': True,
            'native_compiled': False}
