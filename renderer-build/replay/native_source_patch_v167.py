"""Patch ONLY a verified v149 ClassicUO fork copy; never edit installed builds."""
from pathlib import Path


def once(text, old, replacement):
    if text.count(old)!=1:raise ValueError('Source layout changed; refusing unsafe native patch around: '+old[:110])
    return text.replace(old,replacement,1)


def patch_handler(text):
    anchor='        private void AnalyzePacket(World world, ReadOnlySpan<byte> data, int offset)'
    injection='''        // v164 experimental: feed recorded packet bytes into exactly the same
        // registered world handler normally invoked by socket reception.
        // The real socket/plug-in transport is intentionally not used.
        internal bool ReplayOfflineRecordedPacketV164(World world, byte[] recorded, int offset)
        {
            if (!ClassicUO.Game.OfflineReplay.OfflineNativePacketsV164.Enabled)
                throw new InvalidOperationException("Native packet mode disabled");
            if (world == null || recorded == null || recorded.Length == 0 ||
                (offset != 1 && offset != 3) || recorded.Length < offset)
                throw new ArgumentException("Invalid replay packet");
            // Historical server 0xA5 opens an external browser in the live client.
            // Suppress external side effects in an offline RPV viewer and audit it.
            if (recorded[0] == 0xA5) return false;
            if (_handlers[recorded[0]] == null) return false;
            AnalyzePacket(world, recorded.AsSpan(), offset);
            return true;
        }

'''
    return once(text,anchor,injection+anchor)


def patch_importer(text):
    a='        private bool _loaded;'
    text=once(text,a,a+'\n        private OfflineNativePacketsV164 _nativePacketsV164;')
    a='            LoadInitialSnapshot(path);'
    text=once(text,a,a+'\n            if (OfflineNativePacketsV164.Enabled) _nativePacketsV164?.Reset();')
    a='            if (t < CurrentReplayTimeMs) throw new InvalidDataException("Non-monotonic replay time");'
    injection='''
            if (OfflineNativePacketsV164.Enabled)
            {
                _nativePacketsV164 ??= new OfflineNativePacketsV164(
                    _world, this,
                    Environment.GetEnvironmentVariable("CUO_RPV_NATIVE_TAPE") ?? throw new InvalidDataException("RPN1 tape missing"),
                    Environment.GetEnvironmentVariable("CUO_RPV_BOOTSTRAP") ?? throw new InvalidDataException("Bootstrap missing"));
                _nativePacketsV164.Apply(delta);
                // Keep the already-audited v146 visibility presentation layer
                // active even when native packet handlers own world mutation.
                // This changes ONLY display suppression, not packet/world state.
                OfflineVisibilityV146.Apply(delta, PlayerSerial);
                CurrentReplayTimeMs = t;
                return;
            }'''
    return once(text,a,a+injection)



def patch_local_direction_v167(s):
    anchor='        private void ApplyForcedStep(byte recordedDirection, long time)'
    if s.count(anchor)!=1 or 'TryApplyAcknowledgedPreview(JsonElement delta, long t)' not in s or 'internal void ReplayRecordedLocalDirectionV166(' in s:
        raise ValueError('Missing verified v133/v134 movement adapter; refusing v167 patch')
    method='''        // v167: local recorded 0x97 is not a live network walk request. We
        // preserve packet order, use available conditional anchors and retain
        // the provisional fallback only when a native offline client lacks the
        // original outgoing walk/ACK history. Never infer a teleport here.
        internal void ReplayRecordedLocalDirectionV166(JsonElement delta)
        {
            RequireGameThread();
            if (delta.GetProperty("packet_id").GetInt32() != 0x97)
                throw new InvalidDataException("Expected a recorded 0x97 local direction");
            long t = delta.GetProperty("time_ms").GetInt64();
            if (t < CurrentReplayTimeMs)
                throw new InvalidDataException("Out-of-order local direction");
            int index = delta.GetProperty("index").GetInt32();
            byte direction = delta.GetProperty("forced_direction").GetByte();
            bool landmark = OfflineLandmarksV120.TryApply(_world, index, t, 0x97, direction & 7);
            if (!landmark && !TryApplyAcknowledgedPreview(delta, t))
                ApplyForcedStep(direction, t);
        }

'''
    return once(s,anchor,method+anchor)

def patch_fork(fork:Path, implementation:Path):
    root=Path(fork)/'src/ClassicUO.Client'
    handles=root/'Network/PacketHandlers.cs'
    importer=root/'Game/OfflineReplay/OfflineBootstrapWorldImporter.cs'
    target=root/'Game/OfflineReplay/OfflineNativePacketsV164.cs'
    if target.exists():raise ValueError('Native v164 source already exists; refusing re-patch')
    files=[(handles,patch_handler),(importer,patch_importer)]
    # Read and verify ALL anchors before any mutation.
    results=[(p,fn(p.read_text(encoding='utf-8-sig'))) for p,fn in files]
    if not implementation.is_file():raise FileNotFoundError(implementation)
    for p,contents in results:p.write_text(contents,encoding='utf-8',newline='\n')
    target.write_bytes(implementation.read_bytes())
    # Native server handler for 0x97 depends on a live client's movement-ACK
    # queue, which is missing in Razor RPVs. The offline-only direction adapter
    # delegates to the existing, explicitly provisional v134/v133 code instead.
    # This does NOT claim that every historical local position is recovered.
    importer_text = importer.read_text(encoding='utf-8-sig')
    importer_text = patch_local_direction_v167(importer_text)
    importer.write_text(importer_text,encoding='utf-8',newline='\n')
    return [str(p.relative_to(fork)) for p,_ in results]+[str(target.relative_to(fork))]
