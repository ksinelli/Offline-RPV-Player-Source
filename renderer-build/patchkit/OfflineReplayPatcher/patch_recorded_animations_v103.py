"""Cumulative audio/effects/legacy character animation overlay for exact v65 adapter."""
from patch_recorded_effects_v102 import generate as effects_generate, once, sha, ADAPTER


def generate(importer,transport,world):
    importer,transport,world=effects_generate(importer,transport,world)
    importer=once(importer,'        private bool _recordedEffectsFailed;', '''        private bool _recordedEffectsFailed;
        private bool _recordedAnimationsFailed;
        private readonly Dictionary<uint, Mobile> _recordedAnimationTargets = new Dictionary<uint, Mobile>();
        public void PlayRecordedAnimation(JsonElement e)
        {
            RequireGameThread();
            if (_recordedAnimationsFailed || !e.TryGetProperty("recorded_animation", out var a) || !a.GetProperty("native_supported").GetBoolean()) return;
            uint serial = a.GetProperty("serial").GetUInt32();
            Mobile mobile = serial == PlayerSerial ? _world.Player : _world.Mobiles.Get(serial);
            if (mobile == null || mobile.IsDestroyed) return; // Never create an actor from an animation.
            try
            {
                byte count = checked((byte)a.GetProperty("frame_count").GetUInt16());
                bool forward = a.GetProperty("backwards").GetByte() == 0;
                byte group = Mobile.GetReplacedObjectAnimation(mobile.Graphic, a.GetProperty("action").GetUInt16());
                _recordedAnimationTargets[serial] = mobile;
                mobile.SetAnimation(group, a.GetProperty("delay").GetByte(), count,
                    checked((byte)a.GetProperty("repeat_count").GetUInt16()),
                    a.GetProperty("repeat").GetByte() != 0, forward, true);
                // The pinned SetAnimation resets the forward count to zero (asset default).
                // For a nonzero recorded limit, keep the requested count instead.
                if (forward && count != 0) mobile.AnimationFrameCount = count;
            }
            catch (Exception ex)
            {
                _recordedAnimationsFailed = true;
                Console.WriteLine($"RPV recorded character animations disabled after error: {ex}");
                ClearRecordedAnimations();
            }
        }
        private void ForgetRecordedAnimation(uint serial, Mobile mobile)
        {
            if (_recordedAnimationTargets.Remove(serial, out Mobile prior) && ReferenceEquals(prior, mobile) && mobile != null && !mobile.IsDestroyed && mobile.AnimationFromServer)
                mobile.SetAnimation(0xFF);
        }
        public void ClearRecordedAnimations()
        {
            RequireGameThread();
            foreach (uint serial in _recordedAnimationTargets.Keys.ToArray())
            {
                try { ForgetRecordedAnimation(serial, serial == PlayerSerial ? _world.Player : _world.Mobiles.Get(serial)); }
                catch (Exception ex) { _recordedAnimationsFailed = true; Console.WriteLine($"RPV animation cleanup failed: {ex}"); }
            }
            _recordedAnimationTargets.Clear();
        }
''')
    importer=once(importer,'            ClearRecordedEffects();\n            foreach','            ClearRecordedEffects();\n            ClearRecordedAnimations();\n            foreach')
    importer=once(importer,'                _world.RemoveMobile(serial, true);\n            }','                _recordedAnimationTargets.Remove(serial);\n                _world.RemoveMobile(serial, true);\n            }')
    importer=once(importer,'            mobile.Graphic = checked((ushort)data.GetProperty("body").GetInt32());','''            ushort nextBody = checked((ushort)data.GetProperty("body").GetInt32());
            if (mobile.Graphic != nextBody) ForgetRecordedAnimation(serial, mobile);
            mobile.Graphic = nextBody;''')
    transport=once(transport,'                last = t;','''                bool animationPacket = op == 0x6E;
                if (animationPacket != e.TryGetProperty("recorded_animation", out var a))
                    throw new InvalidDataException("Missing or unexpected legacy animation");
                if (animationPacket)
                {
                    _ = a.GetProperty("serial").GetUInt32();
                    _ = a.GetProperty("action").GetUInt16();
                    ushort frames = a.GetProperty("frame_count").GetUInt16();
                    ushort repeats = a.GetProperty("repeat_count").GetUInt16();
                    byte backwards = a.GetProperty("backwards").GetByte();
                    byte repeat = a.GetProperty("repeat").GetByte();
                    _ = a.GetProperty("delay").GetByte();
                    bool supported = frames <= byte.MaxValue && repeats <= byte.MaxValue && backwards <= 1 && repeat <= 1;
                    if (supported != a.GetProperty("native_supported").GetBoolean()) throw new InvalidDataException("Inconsistent animation capability");
                }
                last = t;''')
    transport=once(transport,'                        _importer.PlayRecordedEffect(_events[_next]);','                        _importer.PlayRecordedEffect(_events[_next]);\n                        _importer.PlayRecordedAnimation(_events[_next]);')
    transport=once(transport,'            if (!_playing) { _importer.StopRecordedSounds(); _importer.ClearRecordedEffects(); }','            if (!_playing) { _importer.StopRecordedSounds(); _importer.ClearRecordedEffects(); _importer.ClearRecordedAnimations(); }')
    transport=once(transport,'                else if (cmd == "pause") { _playing = false; _importer.StopRecordedSounds(); _importer.ClearRecordedEffects(); }','                else if (cmd == "pause") { _playing = false; _importer.StopRecordedSounds(); _importer.ClearRecordedEffects(); _importer.ClearRecordedAnimations(); }')
    for indent in ('                        ','                    '):
        transport=once(transport,indent+'_importer.ClearRecordedEffects();\n'+indent+'Console.WriteLine',indent+'_importer.ClearRecordedEffects();\n'+indent+'_importer.ClearRecordedAnimations();\n'+indent+'Console.WriteLine')
    transport=once(transport,'public void Dispose() { _importer.StopRecordedSounds(); _importer.ClearRecordedEffects(); _document.Dispose(); }','public void Dispose() { _importer.StopRecordedSounds(); _importer.ClearRecordedEffects(); _importer.ClearRecordedAnimations(); _document.Dispose(); }')
    return importer,transport,world


def apply(fork):
    dest=fork/'src/ClassicUO.Client/Game/OfflineReplay'
    files=[dest/'OfflineBootstrapWorldImporter.cs',dest/'OfflineClipPlayerV62.cs',fork/'src/ClassicUO.Client/Game/World.cs']
    refs=[ADAPTER/'OfflineBootstrapWorldImporter_v61.cs',ADAPTER/'OfflineClipPlayerV62.cs']
    if any(p.read_bytes()!=q.read_bytes() for p,q in zip(files,refs)):raise ValueError('v65 adapter differs from expected reference')
    updated=generate(*(p.read_text(encoding='utf-8-sig') for p in files))
    for p,s in zip(files,updated):p.write_text(s,encoding='utf-8',newline='\n')
    return dict(importer_sha256=sha(files[0]),clip_player_sha256=sha(files[1]),world_sha256=sha(files[2]))
