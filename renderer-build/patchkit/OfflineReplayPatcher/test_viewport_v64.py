"""Source-anchor and layout math tests; not a substitute for native Windows tests."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import patch_classicuo_offline_v63 as previous
import patch_classicuo_offline_v64 as current
from test_runtime_fix3 import NET, ENTITY
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
# Reduced anchors from the pinned upstream WorldViewportGump.cs, inspected remotely.
VIEWPORT='''using ClassicUO.Game.Managers;
                    _lastSize.X = w;
                    _lastSize.Y = h;
            Location = position;
            _scene.Camera.Bounds.X = position.X + BORDER_WIDTH;
        public Point ResizeGameWindow(Point newSize)
        {
            newSize.X = (int)(newSize.X / Client.Game.DpiScale);
            int targetWidth = 640;
            int targetHeight = 480;
'''
CLIP='analysis/classicuo_native_clip_v61/arch_enemy_6_to_45s.json'

def fit(w,h,button_w,button_h):
    # Mirrors the logical-space C# geometry, testing the border and handle extents.
    mx,my=10+(button_w+1)//2+4,10+(button_h+1)//2+4
    x,y=300 if w>=1250 else 12,60
    if w-x-mx<320:x=min(4,max(0,w-mx-1))
    if h-y-my<240:y=min(4,max(0,h-my-1))
    cw,ch=max(1,min(932,w-x-mx)),max(1,min(704,h-y-my))
    return x,y,cw,ch

class ViewportTests(unittest.TestCase):
    def test_800x480_regression(self):
        x,y,w,h=fit(800,480,20,20)
        self.assertLess(h,480)
        self.assertLessEqual(y+h+10+10,480)
        self.assertLessEqual(x+w+10+10,800)
    def test_fits_all_practical_windows_and_scales(self):
        count=0
        for px in (640,800,1024,1280,1920,2560,3840):
            for py in (360,480,600,720,768,1080,1440,2160):
                for dpi in (0.75,1,1.25,1.5,1.75,2,2.5,3):
                    for bw,bh in ((16,16),(31,25),(48,48)):
                        # Available surface may be smaller than the physical window.
                        w,h=int(px/dpi),int(py/dpi)
                        x,y,cw,ch=fit(w,h,bw,bh)
                        self.assertGreaterEqual(x,0); self.assertGreaterEqual(y,0)
                        self.assertGreaterEqual(cw,1);self.assertGreaterEqual(ch,1)
                        self.assertLessEqual(x+cw+10+(bw+1)//2,w)
                        self.assertLessEqual(y+ch+10+(bh+1)//2,h)
                        self.assertLessEqual(cw,932);self.assertLessEqual(ch,704)
                        count+=1
        self.assertEqual(count,1344)
    def test_native_minimum_bypassed_only_offline(self):
        patched=current.patch_viewport(VIEWPORT)
        self.assertIn('if (OfflineReplayMode.Enabled)',patched)
        self.assertIn('return ApplyOfflineSize',patched)
        self.assertIn('int targetHeight = 480;',patched)
        self.assertLess(patched.index('return ApplyOfflineSize'),patched.index('int targetHeight = 480;'))
        self.assertIn('ClampOfflineSize(new Point(_savedSize.X + offset.X',patched)
        self.assertIn('fully-contained={fits}',patched)
        with self.assertRaises(ValueError):current.patch_viewport(VIEWPORT.replace('public Point ResizeGameWindow','public Point Changed'))
    def test_real_controller_and_scene_and_preserved_assets(self):
        controller,scene=Path('/mnt/data/GameController.cs'),Path('/mnt/data/GameScene.cs')
        if not controller.is_file() or not scene.is_file():self.skipTest('Original upstream controller/scene not mounted')
        old=controller.read_text(encoding='utf-8-sig'); new=current.patch_controller(old)
        for expr in ('UseObjectsFading = false','_displayScale = DpiScale','_offlineFitRequested = true','SDLK_F9','viewport.FitOfflineGameWindow(available)','Scene.Camera.Zoom = 1f','GraphicsDevice.PresentationParameters','fitSize != _offlineLastFitSize'):
            self.assertIn(expr,new)
        self.assertEqual(previous.patch_scene(scene.read_text(encoding='utf-8-sig')),current.patch_scene(scene.read_text(encoding='utf-8-sig')))
        with tempfile.TemporaryDirectory() as d:
            src=Path(d)/'source';out=Path(d)/'out'
            for key,rel in current.TARGETS.items():
                path=src/rel;path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text({'viewport':VIEWPORT,'controller':old,'scene':scene.read_text(encoding='utf-8-sig'),'netclient':NET,'entity':ENTITY,'world':'bool do_delete = _timeToDelete < Time.Ticks;','props':current.SDK_TARGET}.get(key,'fixture'))
            report=current.patch(src,out)
            self.assertFalse(report['compiled'])
            self.assertIn('viewport',report['patched_hashes'])
            dest=out/'src/ClassicUO.Client/Game/OfflineReplay'
            for newfile,oldfile in [('OfflineBootstrapWorldImporter.cs','OfflineBootstrapWorldImporter_v61.cs'),('OfflineClipPlayerV62.cs','OfflineClipPlayerV62.cs')]:
                self.assertEqual((dest/newfile).read_bytes(),(HERE.parent/'OfflineReplayAdapter'/oldfile).read_bytes())
        self.assertEqual(hashlib.sha256((ROOT/CLIP).read_bytes()).hexdigest(),'0c35866db2ac40b300c246ea07c147d62ff2ea853f5d53f9b6bd2c86da7c8b69')

if __name__=='__main__':unittest.main()
