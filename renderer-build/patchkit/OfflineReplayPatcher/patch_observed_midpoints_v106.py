"""Cumulative candidate build with explicitly opt-in sparse video phase overlay."""
from patch_corpse_layers_v105 import generate as corpse_generate, once, sha, ADAPTER
from patch_conditional_render_v94 import patch_controller

def generate(importer,transport,world,controller):
    importer,transport,world=corpse_generate(importer,transport,world)
    importer=once(importer,'        private void RequireGameThread()', '''        // Render offsets only, sampled from sparse video observations.
        public void ApplyObservedMidpoint(OfflineObservedMidpointsV106 track, long t, int applied)
        {
            RequireGameThread();
            var p = _world.Player;
            if (p.Steps.Count != 0) return;
            p.Offset = track == null ? Vector3.Zero : track.Sample(t, applied, p.X, p.Y, p.Z, (int)p.Direction & 7);
        }

        private void RequireGameThread()''')
    transport=once(transport,'        private readonly Action _fitViewport;', '''        private readonly Action _fitViewport;
        private OfflineObservedMidpointsV106 _observed;
        public void ApplyConditionalRenderPose()
        {
            if (_observed == null) return;
            try
            {
                int applied = _next == 0 ? -1 : _events[_next-1].GetProperty("index").GetInt32();
                _importer.ApplyObservedMidpoint(_failed ? null : _observed, (long)_position, applied);
            }
            catch(Exception ex)
            {
                _observed = null;
                _importer.ApplyObservedMidpoint(null, 0, -1);
                Console.WriteLine("RPV observed midpoint preview disabled: " + ex);
            }
        }''')
    transport=once(transport,'            Console.WriteLine($"Offline RPV: {_events.GetArrayLength()} packets ready;', '''            if (Environment.GetEnvironmentVariable("CUO_RPV_OBSERVED_PHASES") == "1")
            {
                _observed = new OfflineObservedMidpointsV106(
                    Environment.GetEnvironmentVariable("CUO_RPV_OBSERVED_TRACK") ?? throw new InvalidDataException("Missing midpoint file"),
                    Environment.GetEnvironmentVariable("CUO_RPV_OBSERVED_SHA256") ?? "", expected, _end);
                Console.WriteLine("SPARSE OBS PREVIEW: estimated video clock; unobserved movement remains endpoint-only.");
            }
            Console.WriteLine($"Offline RPV: {_events.GetArrayLength()} packets ready;''')
    return importer,transport,world,patch_controller(controller)

def apply(fork):
    root=fork/'src/ClassicUO.Client';dest=root/'Game/OfflineReplay';files=[dest/'OfflineBootstrapWorldImporter.cs',dest/'OfflineClipPlayerV62.cs',root/'Game/World.cs',root/'GameController.cs']
    refs=[ADAPTER/'OfflineBootstrapWorldImporter_v61.cs',ADAPTER/'OfflineClipPlayerV62.cs']
    if any(p.read_bytes()!=q.read_bytes() for p,q in zip(files,refs)):raise ValueError('v65 adapter differs from expected reference')
    updated=generate(*(p.read_text(encoding='utf-8-sig') for p in files))
    new=dest/'OfflineObservedMidpointsV106.cs'
    if new.exists():raise ValueError('midpoint source already exists')
    for p,s in zip(files,updated):p.write_text(s,encoding='utf-8',newline='\n')
    new.write_bytes((ADAPTER/new.name).read_bytes())
    return dict(importer_sha256=sha(files[0]),clip_player_sha256=sha(files[1]),world_sha256=sha(files[2]),controller_sha256=sha(files[3]),midpoint_source_sha256=sha(new))
