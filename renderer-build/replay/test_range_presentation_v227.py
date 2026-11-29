import unittest
from native_export_preroll_v227 import patch_worker, patch_controller
from test_audio_lab import schedule

class RangePresentation(unittest.TestCase):
    def test_schedule_and_visibility(self):
        for start,end in [(0,1000),(314000,390000),(137,1234),(1,2)]:
            for fps in (15,25,30,50,60):
                steps=list(schedule(start,end,fps))
                visible=[n for n,capture in steps if capture and n//fps>=start]
                self.assertEqual(visible,[start*fps+i*1000 for i in range(((end-start)*fps+999)//1000)])
                self.assertEqual(steps[-1],(end*fps,False))
    def test_worker_property_only(self):
        s='        public long TargetMs { get; private set; }'
        result=patch_worker(s)
        self.assertIn('TargetMs < _start',result)
        self.assertTrue(result.startswith(s))
    def test_presentation_only(self):
        s='        private OfflineNativeExportV202 _offlineExportV202;\n        _offlineExportV202?.AcceptDraw(GraphicsDevice);\n            base.Draw(gameTime);\n        }'
        result=patch_controller(s)
        self.assertLess(result.index('AcceptDraw'),result.index('base.Draw'))
        self.assertLess(result.index('base.Draw'),result.index('GraphicsDevice.Clear(Color.Black)'))
        self.assertIn('if (_offlineExportV202.IsPreparingRange)',result)
    def test_reject_missing_anchors(self):
        with self.assertRaises(ValueError):patch_worker('')
        with self.assertRaises(ValueError):patch_controller('')

if __name__=='__main__':unittest.main()
