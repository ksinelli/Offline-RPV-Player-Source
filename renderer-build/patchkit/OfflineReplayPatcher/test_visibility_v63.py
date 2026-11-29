"""Pinned-source profile and recording-provenance tests; not a Windows runtime test."""
import hashlib,json,tempfile,unittest
from pathlib import Path
import patch_classicuo_offline_v62 as previous
import patch_classicuo_offline_v63 as current
from test_runtime_fix3 import NET,ENTITY
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
class VisualProfileTests(unittest.TestCase):
    def test_profile_only_controller_change(self):
        source=Path('/mnt/data/GameController.cs')
        if not source.is_file(): self.skipTest('Uploaded pinned controller not present')
        text=source.read_text(encoding='utf-8-sig')
        old,new=previous.patch_controller(text),current.patch_controller(text)
        start=new.index('                // Historical replay uses immediate object appearance')
        end=new.index('\n',new.index('Console.WriteLine("RPV visual profile:',start))+1
        self.assertEqual(new[:start]+new[end:],old)
        for setting in ('UseObjectsFading = false','UseCircleOfTransparency = false','FieldsType = 0','HighlightGameObjects = false'):
            self.assertIn('ProfileManager.CurrentProfile.'+setting+';',new)
        self.assertLess(new.index('UseObjectsFading = false'),new.index('importer.LoadInitialSnapshot'))
    def test_patched_source_uses_identical_transport_and_importer(self):
        controller,scene=Path('/mnt/data/GameController.cs'),Path('/mnt/data/GameScene.cs')
        if not controller.is_file() or not scene.is_file():self.skipTest('Uploaded sources unavailable')
        with tempfile.TemporaryDirectory() as d:
            src=Path(d)/'source';out=Path(d)/'out'
            for key,rel in current.TARGETS.items():
                path=src/rel;path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text({'controller':controller.read_text(encoding='utf-8-sig'),'scene':scene.read_text(encoding='utf-8-sig'),'netclient':NET,'entity':ENTITY,'world':'bool do_delete = _timeToDelete < Time.Ticks;','props':current.SDK_TARGET}.get(key,'fixture'))
            report=current.patch(src,out)
            dest=out/'src/ClassicUO.Client/Game/OfflineReplay'
            for new,old in [('OfflineBootstrapWorldImporter.cs','OfflineBootstrapWorldImporter_v61.cs'),('OfflineClipPlayerV62.cs','OfflineClipPlayerV62.cs')]:
                self.assertEqual((dest/new).read_bytes(),(HERE.parent/'OfflineReplayAdapter'/old).read_bytes())
            self.assertFalse(report['compiled'])
    def test_marker_audit_matches_original_data(self):
        p=ROOT/'analysis/classicuo_native_clip_v61/arch_enemy_6_to_45s.json'
        clip=json.loads(p.read_bytes())
        report=json.loads((ROOT/'analysis/classicuo_visual_audit_v63/marker_provenance.json').read_bytes())
        self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),report['clip_sha256'])
        self.assertEqual(report['clip_sha256'],'0c35866db2ac40b300c246ea07c147d62ff2ea853f5d53f9b6bd2c86da7c8b69')
        self.assertEqual(len(clip['events']),2573)
        entries={r['item']['serial']:r for r in report['candidate_items']}
        self.assertEqual(sum(r['item']['art']==0x1e05 for r in entries.values()),9)
        self.assertEqual(entries[0x40321151]['item']['hue'],0x4e9)
        events={e['index']:e for e in clip['events']}
        for row in entries.values():
            origin=row['last_update'];self.assertEqual(origin['packet_id'],0x1a)
            self.assertIn(row['item'],events[origin['index']]['items_upsert'])
if __name__=='__main__':unittest.main()
