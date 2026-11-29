import unittest
from pathlib import Path
from patch_conditional_render_v94 import patch_clip,patch_importer,patch_controller
A=Path(__file__).resolve().parent.parent/'OfflineReplayAdapter'
class ConditionalPatchTests(unittest.TestCase):
    def test_clip_opt_in(self):
        s=patch_clip((A/'OfflineClipPlayerV62.cs').read_text());self.assertIn('== "CONDITIONAL_EXPERIMENT"',s);self.assertIn('if (_conditionalRender == null) return;',s);self.assertIn('if (_conditionalRender.DurationMs != _end)',s);self.assertIn('expected);',s);self.assertIn('if (_failed) { _importer.ClearConditionalRenderOffset(); return; }',s)
        self.assertIn('ApplyDelta(_events[_next])',s);self.assertIn('long target = Math.Clamp(requested, _start, _end);',s)
    def test_importer_no_world_mutation(self):
        s=patch_importer((A/'OfflineBootstrapWorldImporter_v61.cs').read_text());f=s.split('public string ApplyConditionalRenderOffset',1)[1].split('private void RequireGameThread()',1)[0];self.assertIn('p.Steps.Count != 0',f);self.assertIn('p.Offset = new Vector3',f);self.assertNotIn('SetInWorldTile',f);self.assertNotIn('ClearSteps',f);self.assertNotIn('NetClient',f)
    def test_controller_hook_order(self):
        s='                Scene.Update();\n                Profiler.ExitContext(Profiler.ProfilerContext.UPDATE_WORLD);';r=patch_controller(s);self.assertLess(r.index('Scene.Update();'),r.index('ApplyConditionalRenderPose();'));self.assertLess(r.index('ApplyConditionalRenderPose();'),r.index('Profiler.ExitContext'));self.assertIn('OfflineReplayMode.Enabled && Scene is GameScene',r)
    def test_fail_closed(self):
        for f in (patch_clip,patch_importer,patch_controller):
            with self.assertRaises(ValueError):f('unexpected source')
            src={'patch_clip':(A/'OfflineClipPlayerV62.cs').read_text(),'patch_importer':(A/'OfflineBootstrapWorldImporter_v61.cs').read_text(),'patch_controller':'                Scene.Update();\n                Profiler.ExitContext(Profiler.ProfilerContext.UPDATE_WORLD);'}[f.__name__]
            # Every patch reapplication must fail; old anchors may be contained
            # in replacements, so this script generates overlays only from v65.
            with self.assertRaises(ValueError):f(src+src)
if __name__=='__main__':unittest.main()
