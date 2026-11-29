import unittest,tempfile,json,os,sys
from pathlib import Path
from preferences_v213 import *
from export_pipeline import ExportSpec
from native_preferences_v213 import patch_controller,patch_gumps,patch_viewport
from release_builder_v215 import release_script
from native_export_integration_v208 import patch_viewport as viewport208,patch_controller as controller208
from native_export_gumps_v210 import patch_viewport as viewport210,patch_controller as controller210
from native_export_patch_v202 import patch_controller as controller202
ROOT=Path(__file__).parent
A='a'*64; B='b'*64
RAW=b'1920,1080,300,50,1000,800,2000,30000\nGUMPS210\nmap,0,10,30,0,1\nhealth,500,20,40,0,0\ncontainer,1073741825,30,500,0,0'
class Preferences(unittest.TestCase):
 def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.marker=self.root/MARKER;self.marker.write_bytes(RAW);self.ctrl=self.root/'control';self.ctrl.mkdir()
 def test_same_recording(self):
  self.assertTrue(save_layout(self.root,A,self.marker,30000));r=restore_layout(self.root,A,self.ctrl,30000);layout=Layout.read(r['CUO_RPV_LAYOUT_RESTORE_V213'],30000);self.assertEqual(layout.gumps,Layout.read(self.marker,30000).gumps);self.assertEqual(layout.position,0)
 def test_other_recording_no_serials(self):
  save_layout(self.root,A,self.marker,30000);r=restore_layout(self.root,B,self.ctrl,90000);layout=Layout.read(r['CUO_RPV_LAYOUT_RESTORE_V213'],90000);self.assertEqual(layout.gumps,(('map',0,10,30,0,1),));self.assertEqual(layout.x,300)
 def test_corruption_preserves_last_valid(self):
  save_layout(self.root,A,self.marker,30000);before=recording_path(self.root,A).read_bytes();self.marker.write_bytes(b'bad');self.assertFalse(save_layout(self.root,A,self.marker,30000));self.assertEqual(recording_path(self.root,A).read_bytes(),before);recording_path(self.root,A).write_bytes(b'x');self.assertTrue(restore_layout(self.root,A,self.ctrl,30000))
 def test_wrong_duration_and_identity(self):
  self.assertFalse(save_layout(self.root,A,self.marker,123));self.assertEqual(restore_layout(self.root,A,self.ctrl,30000),{});self.assertRaises(ValueError,recording_path,self.root,'../escape')
 def test_export_defaults_and_persistence(self):
  self.assertEqual(load_export(self.root)['quality'],'extra-sharp');save_export(self.root,ExportSpec(1000,2000,1280,720,25,'sharp'),self.root/'out.mp4',False);d=load_export(self.root);self.assertEqual((d['width'],d['height'],d['fps'],d['quality']),('1280','720','25','sharp'));self.assertNotIn('start_ms',d)
  save_export(self.root,ExportSpec(0,1000,1920,1080,60,'standard'),self.root/'x.mp4',True);d=load_export(self.root);self.assertEqual((d['width'],d['height'],d['fps'],d['quality']),('1280','720','60','standard'))
 def test_bad_preferences(self):
  p=self.root/'export-preferences.json';p.write_text('{"width":1281,"height":true,"fps":999,"quality":[],"folder":5}');self.assertEqual(load_export(self.root),{'width':'1920','height':'1080','fps':'30','quality':'extra-sharp'});p.write_text('[]');self.assertEqual(load_export(self.root)['fps'],'30')
 def test_export_env_isolation(self):
  from export_launch_v202 import configure
  env={'CUO_RPV_OFFLINE':'1','CUO_RPV_NATIVE_PACKET_EXPERIMENT':'1','CUO_RPV_LAYOUT_RESTORE_V213':'private'}
  for key in ('CUO_RPV_BOOTSTRAP','CUO_RPV_CLIP','CUO_RPV_NATIVE_TAPE'):
   p=self.root/key;p.touch();env[key]=str(p)
  settings=self.root/'settings.json';settings.write_text('{}');revised=configure(env,self.root,settings,(ExportSpec(0,1000,640,480),self.root/'out.mp4','ffmpeg'));self.assertNotIn('CUO_RPV_LAYOUT_RESTORE_V213',revised);self.assertIn('CUO_RPV_LAYOUT_RESTORE_V213',env)
 def test_source_patches(self):
  from controller_fixture_v213 import CONTROLLER
  s=patch_controller(controller210(controller208(controller202(CONTROLLER))));self.assertEqual(s.count('OfflinePreferencesV213(UO.World'),2);self.assertIn('if (_offlineExportV202 == null && _offlineClip != null)',s)
  g=patch_gumps((ROOT/'OfflineExportGumpsV210.cs').read_text(encoding='utf-8'));self.assertIn('if (e.Attempted) continue;',g);self.assertIn('if (interactivePath == null) Apply(world, -1);',g)
  v=patch_viewport(viewport210(viewport208('        public void FitOfflineGameWindow(Point available)\n        {}')));self.assertIn('File.Move(path+".tmp",path,true)',v);self.assertIn('0,{duration}',v)
 def test_release_routes(self):
  s=release_script((ROOT/'native_trial_v168.py').read_text(encoding='utf-8'));self.assertIn('load_export(TESTROOT)',s);self.assertIn('save_layout(TESTROOT,identity',s);self.assertIn('restore_layout(TESTROOT,identity',s);self.assertIn('release-v215-data',s)
