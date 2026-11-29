"""Source-anchor and geometry checks; not native runtime tests."""
from pathlib import Path
import hashlib, unittest, tempfile
import patch_classicuo_offline_v65 as p
import patch_classicuo_offline_v64 as old
from test_runtime_fix3 import NET, ENTITY
from test_viewport_v64 import VIEWPORT, CLIP, ROOT
# Additional exact upstream anchors from pinned WorldViewportGump.cs.
VIEWPORT += '''                    _clicked = true;
                    _clicked = false;
                    if (Client.Game.UO.Version >= ClientVersion.CV_200)
            UpdateGameWindowPos();
        }

        protected override void OnMove(int x, int y)
'''
MOUSE = '''            Position.X = (int) ((double) Position.X * (Client.Game.GraphicManager.PreferredBackBufferWidth / Client.Game.Window.ClientBounds.Width) / Client.Game.DpiScale);

            Position.Y = (int) ((double) Position.Y * (Client.Game.GraphicManager.PreferredBackBufferHeight / Client.Game.Window.ClientBounds.Height) / Client.Game.DpiScale);'''

def fit(w,h,bw,bh):
    mx,my=10+(bw+1)//2+4,10+(bh+1)//2+4
    x,y=240 if w>=1250 else 12,60
    if w-x-mx<320:x=min(4,max(0,w-mx-1))
    if h-y-my<240:y=min(4,max(0,h-my-1))
    return x,y,max(1,w-x-mx-48),max(1,h-y-my-64)

class ViewportV65(unittest.TestCase):
    def test_pointer_integer_ratio_regression(self):
        self.assertEqual(800//1920,0)
        self.assertEqual(int(960*(800/1920)),400)
        self.assertEqual(int(960*(1920/1920)),960)
        self.assertEqual(int(640*(1920/1280)),960)
        out=p.patch_mouse(MOUSE)
        self.assertIn('((double)Client.Game.GraphicManager.PreferredBackBufferWidth / w)',out)
        self.assertIn('((double)Client.Game.GraphicManager.PreferredBackBufferHeight / h)',out)
        self.assertIn(MOUSE,out) # untouched live path
    def test_fit_geometry_and_room_to_move(self):
        for w in (640,800,1024,1280,1920,2560,3840):
            for h in (360,480,600,720,768,1080,1440,2160):
                for bw,bh in ((16,16),(31,25),(48,48)):
                    x,y,cw,ch=fit(w,h,bw,bh)
                    self.assertGreater(cw,0); self.assertGreater(ch,0)
                    self.assertLessEqual(x+cw+10+(bw+1)//2+48,w)
                    self.assertLessEqual(y+ch+10+(bh+1)//2+64,h)
        self.assertGreater(fit(1920,1008,20,20)[2],1500)
        self.assertGreater(fit(1920,1008,20,20)[3],800)
    def test_native_source_contract(self):
        v=p.patch_viewport(VIEWPORT)
        for substring in ('return ApplyOfflineSize','RPV resize handle pressed','RPV resize completed','RPV viewport moved','!OfflineReplayMode.Enabled && Client.Game.UO.Version','available.X - x - margin.X - 48'):
            self.assertIn(substring,v)
        self.assertIn('int targetHeight = 480;',v)
    def test_controller_real_anchors_and_preservation(self):
        c=Path('/mnt/data/GameController.cs').read_text(encoding='utf-8-sig')
        scene=Path('/mnt/data/GameScene.cs').read_text(encoding='utf-8-sig')
        n=p.patch_controller(c)
        for substring in ('SDL_GetWindowSizeInPixels(Window.Handle','SyncOfflineBackbuffer();','pixels == _offlineAttemptedPixels','SetWindowSize(pixels.X, pixels.Y)','OfflineReplayMode.Enabled ? 1f','UseObjectsFading = false','fitSize != _offlineLastFitSize','if (OfflineReplayMode.Enabled) return; // synchronize drawable','Scene.Camera.Zoom = 1f','RPV pointer down'):
            self.assertIn(substring,n)
        self.assertEqual(p.patch_scene(scene),old.patch_scene(scene))
        with tempfile.TemporaryDirectory() as d:
            src=Path(d)/'source';out=Path(d)/'out'
            for k,rel in p.TARGETS.items():
                f=src/rel;f.parent.mkdir(parents=True,exist_ok=True)
                f.write_text({'viewport':VIEWPORT,'mouse':MOUSE,'controller':c,'scene':scene,'netclient':NET,'entity':ENTITY,'world':'bool do_delete = _timeToDelete < Time.Ticks;','props':p.SDK_TARGET}.get(k,'fixture'))
            report=p.patch(src,out)
            self.assertFalse(report['compiled']); self.assertIn('mouse',report['patched_hashes'])
            for name,prior in [('OfflineBootstrapWorldImporter.cs','OfflineBootstrapWorldImporter_v61.cs'),('OfflineClipPlayerV62.cs','OfflineClipPlayerV62.cs')]:
                self.assertEqual((out/'src/ClassicUO.Client/Game/OfflineReplay'/name).read_bytes(),(Path(p.__file__).parent.parent/'OfflineReplayAdapter'/prior).read_bytes())
        self.assertEqual(hashlib.sha256((ROOT/CLIP).read_bytes()).hexdigest(),'0c35866db2ac40b300c246ea07c147d62ff2ea853f5d53f9b6bd2c86da7c8b69')
if __name__=='__main__':unittest.main()
