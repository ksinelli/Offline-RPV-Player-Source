"""Generate three candidate source replacements from the *v65 patched* fork.
Never edit the source in place. No build/launch. Only an explicitly enabled
conditional phase track can inject sub-tile offsets. Not historical playback.
"""
from pathlib import Path
import argparse,hashlib,json
from patch_classicuo_offline_v65 import once

ADAPTER=Path(__file__).resolve().parent.parent/'OfflineReplayAdapter'

def patch_clip(s):
    s=once(s,'        private readonly Action _fitViewport;', '''        private readonly Action _fitViewport;
        private OfflineMovementRenderBridgeV94 _conditionalRender;
        private string _renderStatus = "";
        private static string RequiredPhaseVariable(string name) =>
            Environment.GetEnvironmentVariable(name) ?? throw new InvalidDataException("Missing conditional phase setting: " + name);
        // Apply after the normal world update and before any draw preparation.
        // Only the player's render offset is touched; never move a world entity.
        public void ApplyConditionalRenderPose()
        {
            if (_conditionalRender == null) return;
            if (_failed) { _importer.ClearConditionalRenderOffset(); return; }
            try
            {
                int applied = _next == 0 ? _events.GetArrayLength() == 0 ? -1 : _events[0].GetProperty("index").GetInt32()-1
                    : _events[_next-1].GetProperty("index").GetInt32();
                string status = _importer.ApplyConditionalRenderOffset(_conditionalRender, (long)_position, applied);
                if (status != _renderStatus) { Console.WriteLine("RPV conditional render: " + status); _renderStatus = status; }
            }
            catch (Exception ex)
            {
                _importer.ClearConditionalRenderOffset();
                _conditionalRender = null; // fail closed; leave normal XYZ preview in place
                Console.WriteLine("RPV conditional render disabled: " + ex);
            }
        }''','conditional clip hook')
    s=once(s,'            Console.WriteLine($"Offline RPV: {_events.GetArrayLength()} packets ready;', '''            if (Environment.GetEnvironmentVariable("CUO_RPV_PHASE_V94") == "CONDITIONAL_EXPERIMENT")
            {
                if (_start != 0) throw new InvalidDataException("Conditional render requires zero-based full replay");
                _conditionalRender = new OfflineMovementRenderBridgeV94(
                    RequiredPhaseVariable("CUO_RPV_PHASE_MANIFEST"), RequiredPhaseVariable("CUO_RPV_PHASE_TRACK"),
                    RequiredPhaseVariable("CUO_RPV_PHASE_SHA256"), RequiredPhaseVariable("CUO_RPV_PHASE_MANIFEST_SHA256"), expected);
                if (_conditionalRender.DurationMs != _end) throw new InvalidDataException("Phase track duration mismatch");
                Console.WriteLine("CONDITIONAL EXPERIMENT: supplied phase timing is not verified historical timing");
            }
            Console.WriteLine($"Offline RPV: {_events.GetArrayLength()} packets ready;''','conditional load')
    return s

def patch_importer(s):
    return once(s,'        private void RequireGameThread()', '''        // Only called by the opt-in conditional experiment after World.Update.
        public string ApplyConditionalRenderOffset(OfflineMovementRenderBridgeV94 bridge, long replayMs, int applied)
        {
            RequireGameThread();
            var p = _world.Player;
            if (p.Steps.Count != 0) return "native_queue_in_use";
            var result = bridge.Sample(replayMs, applied, new OfflineMovementRenderBridgeV94.XYZ(p.X,p.Y,p.Z), (int)p.Direction & 7);
            // On an unknown/mismatched phase, the verified XYZ preview remains visible.
            p.Offset = new Vector3(result.OffsetX,result.OffsetY,result.OffsetZ);
            return result.Status;
        }
        public void ClearConditionalRenderOffset()
        {
            RequireGameThread();
            if (_world.Player.Steps.Count == 0) _world.Player.Offset = Vector3.Zero;
        }

        private void RequireGameThread()''','conditional offset adapter')

def patch_controller(s):
    return once(s,'''                Scene.Update();
                Profiler.ExitContext(Profiler.ProfilerContext.UPDATE_WORLD);''','''                Scene.Update();
                if (OfflineReplayMode.Enabled && Scene is GameScene && _offlineClip != null)
                    _offlineClip.ApplyConditionalRenderPose();
                Profiler.ExitContext(Profiler.ProfilerContext.UPDATE_WORLD);''','conditional after world update')

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('patched_v65_root',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    if a.output.exists():raise SystemExit('output must not exist')
    root=a.patched_v65_root.resolve();dest=a.output.resolve()
    if dest.is_relative_to(root):raise SystemExit('output must be outside source checkout')
    targets={'GameController.cs':patch_controller,'Game/OfflineReplay/OfflineBootstrapWorldImporter.cs':patch_importer,'Game/OfflineReplay/OfflineClipPlayerV62.cs':patch_clip}
    base=Path('src/ClassicUO.Client');changed={}
    for rel,fn in targets.items():
        path=base/rel;original=(root/path).read_bytes();new=fn(original.decode('utf-8-sig').replace('\r\n','\n')).encode('utf-8');changed[path]=(original,new)
    for f in ('OfflineMovementPhaseTrackV93.cs','OfflineMovementRenderBridgeV94.cs'):
        path=base/'Game/OfflineReplay'/f
        if (root/path).exists():raise SystemExit('already contains conditional source: '+f)
        changed[path]=(None,(ADAPTER/f).read_bytes())
    # Source overlay only. No upstream assets or executable copied.
    report={}
    for path,(old,new) in changed.items():
        target=dest/path;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(new)
        report[str(path)]={'original_sha256':hashlib.sha256(old).hexdigest() if old else None,'replacement_sha256':hashlib.sha256(new).hexdigest()}
    (dest/'conditional_source_overlay.json').write_text(json.dumps({'compiled':False,'enabled_by_default':False,'files':report},indent=2)+'\n')
    print('Candidate source overlay generated; NOT compiled or installed.')
if __name__=='__main__':main()
