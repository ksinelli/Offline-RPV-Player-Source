import unittest
from native_seek_ui_v222 import *

class SeekTests(unittest.TestCase):
    def test_profile_is_added_only_to_seek_classifier(self):
        source = 'if (ReplayTextCutoffMs >= 0 && IsSeekPresentationOnlyV178(record.Packet))\n{ _next++; return; }\nswitch (packet[0])\n{\n' + PROFILE_ANCHOR + 'case 0x0B:\nreturn true;\ndefault: return false;\n}'
        patched = patch_native(source)
        self.assertEqual(patched.count('case 0xB8:'), 1)
        with self.assertRaises(ValueError): patch_native(patched)
        self.assertEqual(patched.replace('                case 0xB8: // CharacterProfile: opens a transient ProfileGump only\n', ''), source)
    def test_controller_preserves_export_condition_and_input(self):
        source = PREF_ANCHOR + '\n            UIManager.Update();\n' + DRAW_ANCHOR
        patched = patch_controller(source)
        self.assertIn(DRAW_ANCHOR, patched)
        self.assertIn('UIManager.Update();', patched)
        self.assertIn('_offlineExportV202 == null && _offlineClip != null && _offlineClip.IsSeeking', patched)
        self.assertIn('_offlineExportV202 == null && _offlineClip != null && !_offlineClip.IsSeeking', patched)
    def test_fails_closed_on_missing_seek_marker(self):
        with self.assertRaises(ValueError): patch_native(PROFILE_ANCHOR)
    def test_fails_closed_on_missing_or_duplicate_controller_anchor(self):
        for source in (DRAW_ANCHOR, DRAW_ANCHOR * 2 + PREF_ANCHOR):
            with self.assertRaises(ValueError): patch_controller(source)
    def test_reapplying_fails_closed(self):
        source = PREF_ANCHOR + '\n' + DRAW_ANCHOR
        with self.assertRaises(ValueError): patch_controller(patch_controller(source))

if __name__ == '__main__': unittest.main()
