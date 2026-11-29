"""Cumulative v101 audio + v102 graphical effect overlay; exact v65 adapter required."""
from patch_recorded_sound_v101 import generate as sound_generate, once, sha, ADAPTER


def generate(importer,transport,world):
    importer,transport=sound_generate(importer,transport)
    importer=once(importer,'        private bool _recordedAudioFailed;', '''        private bool _recordedAudioFailed;
        private bool _recordedEffectsFailed;
        public void PlayRecordedEffect(JsonElement e)
        {
            RequireGameThread();
            if (_recordedEffectsFailed || !e.TryGetProperty("recorded_effect", out var f) || !f.GetProperty("native_supported").GetBoolean()) return;
            try
            {
                _world.SpawnEffect((GraphicEffectType)f.GetProperty("kind").GetByte(),
                    f.GetProperty("source_serial").GetUInt32(), f.GetProperty("target_serial").GetUInt32(),
                    f.GetProperty("graphic").GetUInt16(), f.GetProperty("hue").GetUInt16(),
                    f.GetProperty("source_x").GetUInt16(), f.GetProperty("source_y").GetUInt16(), (sbyte)f.GetProperty("source_z").GetInt32(),
                    f.GetProperty("target_x").GetUInt16(), f.GetProperty("target_y").GetUInt16(), (sbyte)f.GetProperty("target_z").GetInt32(),
                    f.GetProperty("speed").GetByte(), f.GetProperty("duration").GetByte(),
                    f.GetProperty("fixed_direction").GetByte() != 0, f.GetProperty("explodes").GetByte() != 0,
                    false, (GraphicEffectBlendMode)(f.GetProperty("render_mode").GetUInt32() % 7));
            }
            catch (Exception ex)
            {
                _recordedEffectsFailed = true;
                Console.WriteLine($"RPV graphical effects disabled after error: {ex}");
                ClearRecordedEffects();
            }
        }
        public void ClearRecordedEffects()
        {
            RequireGameThread();
            // This does not remove any world items or mobiles.
            _world.ClearOfflineReplayEffects();
        }
''')
    importer=once(importer,'            foreach (var serial in _world.Items.Keys.ToArray())','            ClearRecordedEffects();\n            foreach (var serial in _world.Items.Keys.ToArray())')
    transport=once(transport,'                last = t;', '''                int op = e.GetProperty("packet_id").GetInt32();
                bool effectPacket = op == 0x70 || op == 0xC0 || op == 0xC7;
                if (effectPacket != e.TryGetProperty("recorded_effect", out var f))
                    throw new InvalidDataException("Missing or unexpected graphical effect");
                if (effectPacket)
                {
                    byte kind = f.GetProperty("kind").GetByte();
                    ushort graphic = f.GetProperty("graphic").GetUInt16();
                    uint hue = f.GetProperty("hue").GetUInt32();
                    bool supported = op != 0xC7 && kind <= 3 && (kind == 1 || graphic != 0) && hue <= ushort.MaxValue;
                    if (supported != f.GetProperty("native_supported").GetBoolean()) throw new InvalidDataException("Inconsistent effect capability");
                    _ = f.GetProperty("source_serial").GetUInt32();
                    _ = f.GetProperty("target_serial").GetUInt32();
                    _ = f.GetProperty("source_x").GetUInt16();
                    _ = f.GetProperty("source_y").GetUInt16();
                    _ = checked((sbyte)f.GetProperty("source_z").GetInt32());
                    _ = f.GetProperty("target_x").GetUInt16();
                    _ = f.GetProperty("target_y").GetUInt16();
                    _ = checked((sbyte)f.GetProperty("target_z").GetInt32());
                    _ = f.GetProperty("speed").GetByte();
                    _ = f.GetProperty("duration").GetByte();
                    _ = f.GetProperty("fixed_direction").GetByte();
                    _ = f.GetProperty("explodes").GetByte();
                    _ = f.GetProperty("render_mode").GetUInt32();
                }
                last = t;''')
    transport=once(transport,'                        _importer.PlayRecordedSound(_events[_next]);','                        _importer.PlayRecordedSound(_events[_next]);\n                        _importer.PlayRecordedEffect(_events[_next]);')
    # Native effects are tied to real-time engine ticks. Drop, never replay, transient
    # effects at discontinuities until a genuinely replay-clock-controlled lifetime exists.
    transport=once(transport,'            if (!_playing) _importer.StopRecordedSounds();','            if (!_playing) { _importer.StopRecordedSounds(); _importer.ClearRecordedEffects(); }')
    transport=once(transport,'                else if (cmd == "pause") { _playing = false; _importer.StopRecordedSounds(); }','                else if (cmd == "pause") { _playing = false; _importer.StopRecordedSounds(); _importer.ClearRecordedEffects(); }')
    transport=once(transport,'                        _importer.StopRecordedSounds();\n                        Console.WriteLine','                        _importer.StopRecordedSounds();\n                        _importer.ClearRecordedEffects();\n                        Console.WriteLine')
    transport=once(transport,'                    _importer.StopRecordedSounds();\n                    Console.WriteLine','                    _importer.StopRecordedSounds();\n                    _importer.ClearRecordedEffects();\n                    Console.WriteLine')
    # Seek resets through ResetSnapshot, which clears effects before any world mutation.
    transport=once(transport,'public void Dispose() { _importer.StopRecordedSounds(); _document.Dispose(); }','public void Dispose() { _importer.StopRecordedSounds(); _importer.ClearRecordedEffects(); _document.Dispose(); }')
    world=once(world,'        public void SpawnEffect\n','''        // Offline-only transient cleanup; the world and all persistent objects stay intact.
        public void ClearOfflineReplayEffects()
        {
            if (!ClassicUO.Game.OfflineReplay.OfflineReplayMode.Enabled)
                throw new System.InvalidOperationException("Offline replay mode required");
            _effectManager.Clear();
        }
        public void SpawnEffect
''')
    return importer,transport,world


def apply(fork):
    dest=fork/'src/ClassicUO.Client/Game/OfflineReplay'
    files=[dest/'OfflineBootstrapWorldImporter.cs',dest/'OfflineClipPlayerV62.cs',fork/'src/ClassicUO.Client/Game/World.cs']
    refs=[ADAPTER/'OfflineBootstrapWorldImporter_v61.cs',ADAPTER/'OfflineClipPlayerV62.cs']
    if any(p.read_bytes()!=q.read_bytes() for p,q in zip(files,refs)):raise ValueError('v65 adapter differs from expected reference')
    updated=generate(*(p.read_text(encoding='utf-8-sig') for p in files))
    for p,s in zip(files,updated):p.write_text(s,encoding='utf-8',newline='\n')
    return dict(importer_sha256=sha(files[0]),clip_player_sha256=sha(files[1]),world_sha256=sha(files[2]))
