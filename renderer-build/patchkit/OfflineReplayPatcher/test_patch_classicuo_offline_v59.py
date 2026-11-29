import importlib.util
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

FILE = Path(__file__).with_name('patch_classicuo_offline_v59.py')
spec = importlib.util.spec_from_file_location('offline_patcher_v59', FILE)
patcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patcher)

CTRL = '''using ClassicUO.Game.Scenes;
namespace ClassicUO
{
class GameController {
            Settings.GlobalSettings.Encryption = (byte) NetClient.Socket.Load(UO.FileManager.Version, (EncryptionType) Settings.GlobalSettings.Encryption);
            Log.Trace("Loading plugins...");
            PluginHost?.Initialize();

            foreach (string p in Settings.GlobalSettings.Plugins)
            {
                Plugin.Create(p);
            }
            _pluginsInitialized = true;
            SetScene(new LoginScene(UO.World));
            Plugin.OnClosing();
            var data = NetClient.Socket.CollectAvailableData();
            var packetsCount = PacketHandlers.Handler.ParsePackets(NetClient.Socket, UO.World, data);

            NetClient.Socket.Statistics.TotalPacketsReceived += (uint)packetsCount;
            NetClient.Socket.Flush();

            Plugin.Tick();
}}
'''
SCENE = '''using ClassicUO.Game.Data;
class GameScene {
            NetClient.Socket.Disconnected += SocketOnDisconnected;
            Plugin.OnConnected();
            try
            {
                Plugin.OnDisconnected();
            }
            catch { }
            NetClient.Socket.Disconnected -= SocketOnDisconnected;
            NetClient.Socket.Disconnect();
        public void RequestQuitGame()
        {
            UIManager.Add(new Thing());
        }
            base.Update();

            if (_time_cleanup < Time.Ticks)
            {
            }
}
'''


def fixture(path: Path):
    for key, rel in patcher.TARGETS.items():
        dest = path / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text((CTRL if key=='controller' else SCENE if key=='scene' else '<Project>\n<TargetFramework>net10.0</TargetFramework>\n</Project>' if key=='props' else 'placeholder'), encoding='utf-8')


class PatchTest(unittest.TestCase):
    def test_dry_run_does_not_write(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); src=root/'upstream'; fixture(src)
            result=patcher.patch(src,root/'fork',dry_run=True)
            self.assertEqual(result['target_framework'],'net10.0')
            self.assertFalse((root/'fork').exists())

    def test_makes_separate_copy_and_guards_network_paths(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); src=root/'upstream'; fork=root/'fork'; fixture(src)
            result=patcher.patch(src,fork)
            self.assertEqual(result['operation'],'copy_and_patch')
            a=(fork/patcher.TARGETS['controller']).read_text()
            b=(fork/patcher.TARGETS['scene']).read_text()
            self.assertIn('if (!OfflineReplayMode.Enabled)',a)
            self.assertIn('if (OfflineReplayMode.Enabled)',a)
            self.assertIn('OfflineBootstrapWorldImporter importer',a)
            self.assertIn('if (!OfflineReplayMode.Enabled) NetClient.Socket.Disconnected',b)
            self.assertIn('if (OfflineReplayMode.Enabled)',b)
            self.assertEqual((src/patcher.TARGETS['controller']).read_text(),CTRL)
            self.assertTrue((fork/'RPV_OFFLINE_PATCH_STATUS.json').is_file())
            self.assertTrue((fork/'src/ClassicUO.Client/Game/OfflineReplay/OfflineReplayMode.cs').is_file())

    def test_fails_closed_if_network_anchor_changes(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); src=root/'src'; fixture(src)
            path=src/patcher.TARGETS['controller']
            path.write_text(CTRL.replace('CollectAvailableData','SomethingNew'))
            with self.assertRaisesRegex(ValueError,'network polling'):
                patcher.patch(src,root/'out')
            self.assertFalse((root/'out').exists())

    def test_fails_closed_if_framework_changes(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); src=root/'src'; fixture(src)
            (src/patcher.TARGETS['props']).write_text('<TargetFramework>net8.0</TargetFramework>')
            with self.assertRaisesRegex(ValueError,'net10.0'):
                patcher.patch(src,root/'out')

    def test_refuses_in_place_and_double_patch(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); src=root/'src'; fixture(src)
            with self.assertRaises(ValueError):
                patcher.patch(src,src)
            patcher.patch(src,root/'out')
            with self.assertRaises(FileExistsError):
                patcher.patch(src,root/'out')

    def test_real_six_second_snapshot_digest(self):
        snapshot = FILE.parents[3] / 'analysis/classicuo_offline_bootstrap_v57/arch_enemy_6000ms_bootstrap.json'
        if not snapshot.is_file():
            self.skipTest('Prior v0.57 sample bootstrap is optional in a source-only distribution')
        data = json.loads(snapshot.read_text(encoding='utf-8'))
        self.assertEqual(data['schema'], 'offline-rpv-classicuo-bootstrap/1')
        self.assertIs(data['server_connection_required'], False)
        self.assertEqual(data['time_ms'], 6000)
        self.assertEqual(data['map_index'], 0)  # declared display assumption, not historical evidence
        encoded = json.dumps(data['world'], sort_keys=True, separators=(',', ':'), ensure_ascii=False) + '\n'
        self.assertEqual(hashlib.sha256(encoded.encode('utf-8')).hexdigest(), data['world_sha256'])

    def test_refuses_nested_target(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); src=root/'src'; fixture(src)
            with self.assertRaises(ValueError):
                patcher.patch(src,src/'fork')

if __name__=='__main__':
    unittest.main()
