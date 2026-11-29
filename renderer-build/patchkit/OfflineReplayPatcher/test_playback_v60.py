import unittest,tempfile,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import patch_classicuo_offline_v60 as p
from test_runtime_fix3 import NET,ENTITY
class PlaybackPatch(unittest.TestCase):
    def test_actual_source_patch(self):
        c,s=Path('/mnt/data/GameController.cs'),Path('/mnt/data/GameScene.cs')
        if not c.is_file() or not s.is_file(): self.skipTest('Uploaded sources not included')
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); upstream=root/'upstream'; out=root/'fork'
            for name,rel in p.TARGETS.items():
                f=upstream/rel; f.parent.mkdir(parents=True,exist_ok=True)
                f.write_text({'controller':c.read_text(encoding='utf-8-sig'),'scene':s.read_text(encoding='utf-8-sig'),'netclient':NET,'entity':ENTITY,'props':p.SDK_TARGET}.get(name,'fixture'))
            report=p.patch(upstream,out)
            control=(out/p.TARGETS['controller']).read_text()
            self.assertIn('_offlineClip.Tick(gameTime.ElapsedGameTime.TotalMilliseconds)',control)
            self.assertIn('SDL_Keycode.SDLK_F8',control)
            self.assertIn('if (!OfflineReplayMode.Enabled)',control)
            self.assertEqual((upstream/p.TARGETS['controller']).read_text(),c.read_text(encoding='utf-8-sig'))
            adapter=out/'src/ClassicUO.Client/Game/OfflineReplay'
            a=(adapter/'OfflineBootstrapWorldImporter.cs').read_text()
            self.assertIn('item.CheckGraphicChange(); // native CanBeDrawn NO DRAW filtering',a)
            self.assertIn('_world.RemoveItemFromContainer(existing)',a)
            self.assertTrue((adapter/'OfflineClipPlayerV60.cs').is_file())
            self.assertFalse(report['compiled'])
    def test_network_guards_retained(self):
        self.assertEqual(p.patch_netclient(NET).count('OfflineReplayMode.Enabled) return;'),4)
        self.assertIn('OfflineReplayMode.Enabled',p.patch_entity(ENTITY))
    def test_fails_closed_missing_anchor(self):
        with self.assertRaises(ValueError): p.patch_controller('not expected source')
if __name__=='__main__': unittest.main()
