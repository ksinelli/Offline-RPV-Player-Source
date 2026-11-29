"""Tests for v0.62 transport correction. Native C# runtime requires Windows test."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path[:0]=[str(HERE),str(ROOT)]
from playback_controls_v62 import CommandChannel
import patch_classicuo_offline_v62 as p
from test_runtime_fix3 import NET,ENTITY

class TestTransport(unittest.TestCase):
    @staticmethod
    def state(sequence, position):
        return dict(sequence=sequence, position=position, start=6000,end=45000,playing=False,failed=False,xyz='1,2,3')
    def write(self, folder, slot, seq, pos):
        (Path(folder)/f'status_{slot}.json').write_text(json.dumps(self.state(seq,pos)))
    def test_newest_status_even_after_backward_seek(self):
        with tempfile.TemporaryDirectory() as d:
            c=CommandChannel(d)
            self.assertIsNone(c.read())
            self.write(d,0,6,40000); self.write(d,1,7,6000)
            self.assertEqual(c.read()['position'],6000)
    def test_permission_error_on_latest_slot(self):
        with tempfile.TemporaryDirectory() as d:
            c=CommandChannel(d);self.write(d,0,6,22000);self.write(d,1,7,22100)
            read=Path.read_text
            def denied(path,*a,**kw):
                if path.name=='status_1.json': raise PermissionError('simulated Windows sharing violation')
                return read(path,*a,**kw)
            with patch.object(Path,'read_text',denied):
                self.assertEqual(c.read()['sequence'],6)
            self.assertEqual(c.read()['sequence'],7)
    def test_bad_status_and_pending_tmp_are_not_read(self):
        with tempfile.TemporaryDirectory() as d:
            c=CommandChannel(d); self.write(d,1,3,15000)
            (Path(d)/'status_0.json').write_text('{broken')
            (Path(d)/'status_0.json.tmp').write_text(json.dumps(self.state(100,45000)))
            self.assertEqual(c.read()['sequence'],3)
    def test_command_publish_order(self):
        with tempfile.TemporaryDirectory() as d:
            c=CommandChannel(d)
            for cmd in ('pause','seek 22000','toggle','fit','restart'):c.send(cmd)
            self.assertEqual([f.read_text() for f in sorted(Path(d).glob('cmd_*.txt'))],['pause','seek 22000','toggle','fit','restart'])
            self.assertFalse(list(Path(d).glob('*.tmp')))
    def test_native_fix_source_contract(self):
        s=(HERE.parent/'OfflineReplayAdapter/OfflineClipPlayerV62.cs').read_text()
        self.assertIn('ex is IOException || ex is UnauthorizedAccessException',s)
        self.assertEqual(s.count('when (IsTransportError(ex))'),3)
        self.assertIn('status_{seq % 2}.json',s)
        self.assertIn('File.Move(file + ".tmp", file, true);',s)
        self.assertIn('long seq = ++_statusSequence;',s)
        self.assertIn('new Utf8JsonWriter(stream)',s)
        self.assertIn('TransportWarning("status publish", ex);',s)
        self.assertIn('TransportWarning("command read/delete", ex);\n                    break;',s)
        self.assertIn('_importer.ResetSnapshot(_bootstrapPath);',s)
    def test_real_controller_scene_anchors_and_adapter_hash(self):
        controller,scene=Path('/mnt/data/GameController.cs'),Path('/mnt/data/GameScene.cs')
        if not controller.is_file() or not scene.is_file():self.skipTest('Uploaded upstream sources unavailable')
        with tempfile.TemporaryDirectory() as d:
            src=Path(d)/'src';out=Path(d)/'out'
            for k,rel in p.TARGETS.items():
                dest=src/rel;dest.parent.mkdir(parents=True,exist_ok=True)
                dest.write_text({'controller':controller.read_text(encoding='utf-8-sig'),'scene':scene.read_text(encoding='utf-8-sig'),'netclient':NET,'entity':ENTITY,'world':'bool do_delete = _timeToDelete < Time.Ticks;','props':p.SDK_TARGET}.get(k,'fixture'))
            result=p.patch(src,out)
            adapter=out/'src/ClassicUO.Client/Game/OfflineReplay/OfflineClipPlayerV62.cs'
            self.assertEqual(result['clip_player_sha256'],hashlib.sha256(adapter.read_bytes()).hexdigest())
            self.assertIn('new OfflineClipPlayerV62(', (out/p.TARGETS['controller']).read_text())
            self.assertEqual((out/'src/ClassicUO.Client/Game/OfflineReplay/OfflineBootstrapWorldImporter.cs').read_bytes(),(HERE.parent/'OfflineReplayAdapter/OfflineBootstrapWorldImporter_v61.cs').read_bytes())
            self.assertFalse(result['compiled'])
if __name__=='__main__':unittest.main()
