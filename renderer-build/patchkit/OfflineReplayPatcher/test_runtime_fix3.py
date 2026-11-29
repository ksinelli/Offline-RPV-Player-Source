import importlib.util
from pathlib import Path
import tempfile
import unittest
import json

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('patch3', HERE/'patch_classicuo_offline_v59_patch3.py')
p=importlib.util.module_from_spec(spec); spec.loader.exec_module(p)
# Reduced fixtures match method declarations observed in pinned upstream source.
NET='\n'.join('        '+sig+'\n        {\n            ORIGINAL();\n        }' for sig in (
    'public void Connect(string ip, ushort port)', 'public void Disconnect()', 'public void Flush()',
    'public void Send(Span<byte> message, bool ignorePlugin = false, bool skipEncryption = false)'))
ENTITY='                    Socket.Send_NameRequest(Serial);\n'

class RuntimeFix(unittest.TestCase):
    def test_network_guards(self):
        result=p.patch_netclient(NET)
        self.assertEqual(result.count('OfflineReplayMode.Enabled) return;'),4)
        self.assertEqual(result.count('ORIGINAL();'),4)
    def test_guard_anchor_failure(self):
        with self.assertRaises(ValueError): p.patch_netclient(NET.replace('public void Flush()', 'public void Flush(int x)'))
    def test_entity(self):
        self.assertIn('if (!ClassicUO.Game.OfflineReplay.OfflineReplayMode.Enabled) Socket.Send_NameRequest(Serial);',p.patch_entity(ENTITY))
        with self.assertRaises(ValueError): p.patch_entity('')
    def test_real_snapshot_equipment(self):
        path=HERE.parents[2]/'analysis/classicuo_offline_bootstrap_v57/arch_enemy_6000ms_bootstrap.json'
        w=json.loads(path.read_text())['world']; mobiles={m['serial']:m for m in w['mobiles']}; equipped=[i for i in w['items'] if i['parent'] in mobiles]
        self.assertEqual(len(equipped),71)
        self.assertEqual(len({(i['parent'],i['layer']) for i in equipped}),71)
        self.assertTrue(all(mobiles[i['parent']]['equipment'][str(i['layer'])]==i['serial'] for i in equipped))
    def test_real_controller_and_scene_when_available(self):
        # The actual two uploaded upstream files are available in the test environment,
        # not bundled in the release. Skip when running on another machine without them.
        c=Path('/mnt/data/GameController.cs'); s=Path('/mnt/data/GameScene.cs')
        if not c.is_file() or not s.is_file(): self.skipTest('Uploaded upstream source files not mounted')
        controller=p.patch_controller(c.read_text(encoding='utf-8-sig'))
        scene=p.patch_scene(s.read_text(encoding='utf-8-sig'))
        self.assertIn('NetClient.Socket.Load(UO.FileManager.Version, (EncryptionType) 0);',controller)
        self.assertIn('GameWindowLock = false;',controller)
        self.assertIn('GameWindowSize = new Point(932, 704);',controller)
        self.assertIn('return; // never enter live ping',scene)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); src=root/'upstream'; out=root/'fork'
            for key,rel in p.TARGETS.items():
                f=src/rel; f.parent.mkdir(parents=True,exist_ok=True)
                f.write_text({'controller':c.read_text(encoding='utf-8-sig'),'scene':s.read_text(encoding='utf-8-sig'),'netclient':NET,'entity':ENTITY,'props':p.SDK_TARGET}.get(key,'fixture'))
            report=p.patch(src,out)
            self.assertEqual(set(report['patched_hashes']),{'controller','scene','netclient','entity'})
            self.assertEqual((src/p.TARGETS['netclient']).read_text(),NET)
            self.assertIn('owner.PushToBack(item);',(out/'src/ClassicUO.Client/Game/OfflineReplay/OfflineBootstrapWorldImporter.cs').read_text())

if __name__=='__main__': unittest.main()
