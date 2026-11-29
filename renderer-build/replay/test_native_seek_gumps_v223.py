import unittest
from native_seek_gumps_v223 import patch_native, RESET, CLEAR
from native_seek_ui_v222 import patch_native as patch_ui
from native_seek_audio_damage_v178 import patch_native as patch_audio
from pathlib import Path

class ResetTests(unittest.TestCase):
    def test_exact_adapter(self):
        s=Path(__file__).with_name('OfflineNativePacketsV164.cs').read_text(encoding='utf-8-sig')
        s=patch_ui(patch_audio(s))
        p=patch_native(s)
        self.assertEqual(p.replace(CLEAR,''),s)
        self.assertIn('gump.IsFromServer && !gump.IsDisposed',p)
        self.assertLess(p.index(CLEAR),p.index(RESET))
        with self.assertRaises(ValueError):patch_native(p)
    def test_anchor_mismatch(self):
        for s in ('', 'using System.Linq;\npublic void Reset()\n'+RESET*2):
            with self.assertRaises(ValueError):patch_native(s)

if __name__=='__main__':unittest.main()
