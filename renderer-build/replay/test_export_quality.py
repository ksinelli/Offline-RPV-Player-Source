import unittest
from unittest.mock import patch, MagicMock
from pathlib import Path
import tempfile
from export_pipeline import ExportSpec, Encoder
from preferences_v213 import load_export, save_export

class QualityTests(unittest.TestCase):
    def test_presets(self):
        with tempfile.TemporaryDirectory() as d:
            for quality,crf,pix in [('standard','22','yuv420p'),('sharp','17','yuv420p'),('extra-sharp','12','yuv420p'),('full-color','12','yuv444p')]:
                with patch('export_pipeline.subprocess.Popen') as popen:
                    p=popen.return_value;p.poll.return_value=0
                    e=Encoder(ExportSpec(0,1000,640,480,30,quality),Path(d)/(quality+'.mp4'))
                    try:
                        args=popen.call_args.args[0]
                        self.assertEqual(args[args.index('-crf')+1],crf)
                        self.assertEqual(args[args.index('-pix_fmt')+1],pix)
                    finally:e.cancel()
    def test_persistence(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            self.assertEqual(load_export(root)['quality'],'extra-sharp')
            save_export(root,ExportSpec(0,1000,1920,1080,30,'full-color'),root/'test.mp4',False)
            self.assertEqual(load_export(root)['quality'],'full-color')
    def test_invalid(self):
        with self.assertRaises(ValueError):ExportSpec(0,1000,640,480,30,'unknown')
if __name__=='__main__':unittest.main()
