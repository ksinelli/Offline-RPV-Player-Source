import unittest
from pathlib import Path
from native_seek_pose_sound_v225 import *
from native_seek_inventory_v224 import patch_inventory as previous_inventory
from native_locomotion_patch_v169 import FIELDS
ROOT=Path(__file__).resolve().parents[1]

class SeekPoseSoundTests(unittest.TestCase):
    def test_manual_open_sound_and_silent_restore(self):
        old=previous_inventory((ROOT/'patchkit/OfflineReplayAdapter/OfflineInventoryV148.cs').read_text())
        result=patch_inventory(old)
        self.assertIn(INVENTORY_NEW,result)
        self.assertIn('OpenContainer(world, saved.Serial, false)',result)
        self.assertEqual(result.replace(INVENTORY_NEW, INVENTORY_OLD),old)
        self.assertIn('OpenContainer(world, item.Serial);',result)
    def test_seek_finalization_only(self):
        result=patch_clip(CLIP_OLD)
        self.assertLess(result.index('RestoreLocalStepAgeV225'),result.index('ReplayTextCutoffMs = -1'))
        self.assertEqual(result.replace('                _importer.RestoreLocalStepAgeV225(_seekTarget);\n',''),CLIP_OLD)
    def test_recorded_age_and_idle(self):
        result=patch_importer(FIELDS)
        self.assertIn('targetMs - _lastLocalTileMovementMsV169',result)
        self.assertIn('age >= Constants.PLAYER_WALKING_DELAY',result)
        self.assertIn('player.LastStepTime = 0;',result)
        self.assertIn('player.LastStepTime = now - (uint)age;',result)
        self.assertIn('LocalRunContinuityUntilTickV170 = 0;',result)
        self.assertEqual(result.replace(IMPORTER_METHOD,''),FIELDS)
    def test_server_and_step_queue_preserved(self):
        self.assertIn('!player.AnimationFromServer && player.Steps.Count == 0',IMPORTER_METHOD)
        for forbidden in ['ClearSteps','player.X =','player.Y =','player.Z =','player.IsRunning =','Steps.Enqueue']:
            self.assertNotIn(forbidden,IMPORTER_METHOD)
    def test_anchor_fail_closed(self):
        for fn in [patch_inventory,patch_clip,patch_importer]:
            with self.assertRaises(ValueError):fn('')

if __name__=='__main__': unittest.main()
