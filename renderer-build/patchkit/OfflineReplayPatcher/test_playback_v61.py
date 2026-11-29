import hashlib,json,unittest,tempfile,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent; ROOT=HERE.parents[2]
sys.path.insert(0,str(HERE));sys.path.insert(0,str(ROOT))
import patch_classicuo_offline_v61 as p
from test_runtime_fix3 import NET,ENTITY
from playback_controls_v61 import CommandChannel
class Tests(unittest.TestCase):
    def test_real_controller_scene_anchors(self):
        controller,scene=Path('/mnt/data/GameController.cs'),Path('/mnt/data/GameScene.cs')
        if not controller.is_file() or not scene.is_file(): self.skipTest('Uploaded sources unavailable')
        with tempfile.TemporaryDirectory() as d:
            source=Path(d)/'upstream'; out=Path(d)/'out'
            for k,rel in p.TARGETS.items():
                dest=source/rel;dest.parent.mkdir(parents=True,exist_ok=True)
                dest.write_text({'controller':controller.read_text(encoding='utf-8-sig'),'scene':scene.read_text(encoding='utf-8-sig'),'netclient':NET,'entity':ENTITY,'world':'bool do_delete = _timeToDelete < Time.Ticks;','props':p.SDK_TARGET}.get(k,'fixture'))
            result=p.patch(source,out)
            text=(out/p.TARGETS['controller']).read_text()
            self.assertIn('FitOfflineViewport();',text); self.assertIn('ScreenScale /= DpiScale;',text)
            self.assertIn('replayScene.UpdateDrawPosition = true',text)
            self.assertIn('OfflineReplayMode.Enabled', (out/p.TARGETS['world']).read_text())
            self.assertIn('Pathfinder.CanWalk', (out/'src/ClassicUO.Client/Game/OfflineReplay/OfflineBootstrapWorldImporter.cs').read_text())
            self.assertFalse(result['compiled'])
    def test_patch_rejects_wrong_world(self):
        with self.assertRaises(ValueError):p.patch_world('unexpected')
    def test_control_channel(self):
        with tempfile.TemporaryDirectory() as d:
            c=CommandChannel(d);c.send('pause');c.send('seek 22000');c.send('restart');c.send('fit');c.send('toggle')
            self.assertEqual([f.read_text() for f in sorted(Path(d).glob('cmd_*.txt'))],['pause','seek 22000','restart','fit','toggle'])
            self.assertFalse(list(Path(d).glob('*.tmp')))
            with self.assertRaises(ValueError):c.send('seek 0; invalid')
            self.assertIsNone(c.read());(Path(d)/'status.json').write_text('{"position":22000}');self.assertEqual(c.read()['position'],22000)
    def test_clip_lossless_annotations(self):
        a=json.loads((ROOT/'analysis/classicuo_native_clip_v60/arch_enemy_6_to_45s.json').read_text()); b=json.loads((ROOT/'analysis/classicuo_native_clip_v61/arch_enemy_6_to_45s.json').read_text())
        self.assertEqual(len(b['events']),2573)
        self.assertEqual(sum(e['packet_id']==0x97 for e in b['events']),133)
        for e in b['events']:
            if e.pop('packet_id')==0x97:self.assertIn(e.pop('forced_direction'),range(256))
        self.assertEqual(a,b)
    def test_packet_origins_match_original(self):
        path=Path('/mnt/data/references/arch enemy - CtF vs mw practice 1st half.RPV')
        if not path.is_file():self.skipTest('Original recording not included')
        sys.path.insert(0,str(ROOT/'source'));from rpv_player_core_v53 import ReplaySession
        session=ReplaySession(path);b=json.loads((ROOT/'analysis/classicuo_native_clip_v61/arch_enemy_6_to_45s.json').read_text())
        for e in b['events']:
            ev=session.events[e['index']];raw=session._raw[ev['raw_offset']:ev['raw_offset']+ev['packet_size']]
            self.assertEqual((e['time_ms'],e['packet_id']),(ev['time_ms'],raw[0]))
            if raw[0]==0x97:self.assertEqual(e['forced_direction'],raw[1])
    def test_seek_and_restart_source(self):
        text=(HERE.parent/'OfflineReplayAdapter/OfflineClipPlayerV61.cs').read_text()
        self.assertIn('_importer.ResetSnapshot(_bootstrapPath);',text);self.assertIn('_next = 0;',text)
        self.assertIn('if (_position >= _end) { Seek(_start);',text)
        self.assertIn('else if (cmd == "fit") _fitViewport();',text)
if __name__=='__main__':unittest.main()
