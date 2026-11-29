import unittest
from pathlib import Path
from native_seek_inventory_v224 import *

ROOT=Path(__file__).resolve().parents[1]
class SeekInventoryTests(unittest.TestCase):
    def source(self):
        return ('        private static void OpenContainer(World world, ref StackDataReader p)\n'
                '        {\n            uint serial = p.ReadUInt32BE();\n'+ANCHOR+'\n'
                '            if (graphic == 0xFFFF) {}\n'
                '            else if (graphic == 0x0030) {}\n'
                '            else { CreateContainer(); }\n        }\n'
                '        private static void UpdateContainedItem(World world, ref StackDataReader p) {}\n')
    def test_state_guard(self):
        s=patch_packets(self.source()); self.assertIn(SEEK,s); self.assertIn('recordedContainer.Opened = true;',s)
        self.assertIn('ClearContainerAndRemoveItems(world, recordedContainer);',s)
        self.assertIn('recordedContainer.IsCorpse && ProfileManager.CurrentProfile.GridLootType == 1',s)
    def test_preserves_original_dispatch(self):
        s=self.source(); self.assertEqual(patch_packets(s).replace(GUARD,''),s)
    def test_ordinary_only(self):
        self.assertIn('graphic != 0xFFFF && graphic != 0x0030',GUARD)
    def test_no_open_sound_or_gump_in_seek_guard(self):
        self.assertNotIn('new ContainerGump',GUARD); self.assertNotIn('PlaySound',GUARD)
    def test_capture_positions(self):
        p=ROOT/'patchkit/OfflineReplayAdapter/OfflineInventoryV148.cs'; s=patch_inventory(p.read_text())
        self.assertIn('g.LocalSerial, g.Location, g.IsMinimized',s)
        self.assertIn('!g.IsDisposed',s); self.assertIn('gump.Location = saved.Position;',s)
        self.assertIn('gump.IsMinimized = saved.Minimized;',s)
        self.assertIn('OpenContainer(world, saved.Serial, false)',s)
        self.assertNotIn(OLD_FIELD,s); self.assertNotIn(OLD_RESET,s)
    def test_no_empty_reopen(self):
        self.assertIn('Array.Empty<(uint, Point, bool)>()',NEW_RESET)
        self.assertIn('foreach (var saved in _reopen)',NEW_RESTORE)
    def test_anchor_fail_closed(self):
        with self.assertRaises(ValueError): patch_packets(self.source().replace(ANCHOR,''))
        with self.assertRaises(ValueError): patch_inventory('')
if __name__=='__main__': unittest.main()
