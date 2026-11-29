import unittest,tempfile,os
from pathlib import Path
from unittest.mock import patch
from release_cleanup_v214 import *
from release_builder_v215 import release_script
class Cleanup(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name);self.s=self.root/'sessions'/'native-v210-integrated-test';self.s.mkdir(parents=True);self.src=self.root/'original.rpv';self.src.write_bytes(b'original');self.tape=self.s/'effective-packets.rpn';self.tape.write_bytes(b'tape');self.copy=self.s/'calibrated-input'/self.src.name;self.copy.parent.mkdir();self.copy.write_bytes(b'copy')
 def test_cleanup_exact_files(self):
  video=self.s/'output.mp4';video.write_bytes(b'video');other=self.copy.parent/'other.rpv';other.write_bytes(b'user');rows=capture(self.s,self.src);self.assertEqual(cleanup(rows),2);self.assertEqual(self.src.read_bytes(),b'original');self.assertTrue(video.exists());self.assertTrue(other.exists())
 def test_changed_file_retained(self):
  rows=capture(self.s,self.src);self.tape.write_bytes(b'changed length');self.assertEqual(cleanup(rows),1);self.assertTrue(self.tape.exists())
 def test_links_retained(self):
  self.copy.unlink();self.copy.symlink_to(self.src);self.assertEqual(cleanup(capture(self.s,self.src)),1);self.assertTrue(self.copy.is_symlink());self.assertEqual(self.src.read_bytes(),b'original')
 def test_hardlinks_retained(self):
  self.copy.unlink();os.link(self.src,self.copy);self.assertEqual(cleanup(capture(self.s,self.src)),1);self.assertTrue(self.copy.exists())
 def test_wrong_scope(self):self.assertEqual(capture(self.root,self.src),())
 def test_original_inside_generated_dir(self):
  rows=capture(self.s,self.copy);self.assertEqual(cleanup(rows),1);self.assertTrue(self.copy.exists())
 def test_log_compact(self):
  p=self.s/'native-preview.log';p.write_bytes(b'a\n'*(MAX_LOG)+b'LAST\n');self.assertTrue(compact_log(p));self.assertTrue(p.read_bytes().endswith(b'LAST\n'));self.assertLess(p.stat().st_size,MAX_LOG+100)
 def test_debug_keeps_files(self):
  with patch.dict(os.environ,{'RPV_PLAYER_DIAGNOSTICS':'1'}):finish(capture(self.s,self.src),self.s)
  self.assertTrue(self.tape.exists());self.assertTrue(self.copy.exists())
 def test_friendly_errors(self):
  self.assertIn('already exists',friendly_error('trace\nFileExistsError: foo','Export'));self.assertIn('damaged',friendly_error('ValueError: Invalid RPV checksum','Playback'));self.assertIn('disk is full',friendly_error('OSError: [WinError 112]','Export'));self.assertIn('diagnostic log',friendly_error('Unknown','Export'))
 def test_release_patch(self):
  s=release_script(Path(__file__).with_name('native_trial_v168.py').read_text());self.assertIn("CUO_RPV_ANIMATION_V193='1'",s);self.assertIn("CUO_RPV_ANIMATION_CONTINUITY_V194='1'",s);self.assertIn("CUO_RPV_ELEVATION_V191='1'",s);self.assertIn("CUO_RPV_REFERENCE_TRACE_V184='1' if diagnostic_mode() else '0'",s);self.assertIn('finish(transient,session)',s);self.assertIn('release-v215-data',s);self.assertIn('v213-layout-preferences',s)
