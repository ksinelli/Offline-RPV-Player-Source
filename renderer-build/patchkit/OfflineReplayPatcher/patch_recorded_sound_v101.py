"""Source-only v101 overlay for the exact validated v65 replay adapter."""
from pathlib import Path
import hashlib
HERE=Path(__file__).resolve().parent
ADAPTER=HERE.parent/'OfflineReplayAdapter'

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def once(text,old,new):
    if text.count(old)!=1:raise ValueError('Unexpected source anchor: '+old[:100])
    return text.replace(old,new,1)

def generate(importer,transport):
    importer=once(importer,'        private bool _loaded;', '''        private bool _loaded;
        private bool _recordedAudioFailed;
        // Trigger only for a packet consumed by forward playback, never seek.
        public void PlayRecordedSound(JsonElement e)
        {
            if (_recordedAudioFailed || e.GetProperty("packet_id").GetInt32() != 0x54) return;
            var sound = e.GetProperty("recorded_sound");
            try
            {
                Client.Game.Audio.PlaySoundWithDistance(_world, sound.GetProperty("sound_id").GetUInt16(), sound.GetProperty("x").GetUInt16(), sound.GetProperty("y").GetUInt16());
            }
            catch (Exception ex)
            {
                _recordedAudioFailed = true;
                Console.WriteLine($"RPV recorded sound disabled after error: {ex}");
                StopRecordedSounds();
            }
        }
        public void StopRecordedSounds()
        {
            try { Client.Game.Audio.StopSounds(); }
            catch (Exception ex) { if (!_recordedAudioFailed) Console.WriteLine($"RPV sound stop failed: {ex}"); _recordedAudioFailed = true; }
        }
''')
    importer=once(importer,'            // World is expected to be fresh; do not replace a live connected scene.', '''            // Recorded sound effects only. No invented native footsteps or music.
            ProfileManager.CurrentProfile.EnableMusic = false;
            ProfileManager.CurrentProfile.EnableFootstepsSound = false;
            ProfileManager.CurrentProfile.ReproduceSoundsInBackground = true;
            // World is expected to be fresh; do not replace a live connected scene.''')
    transport=once(transport,'                last = t;','''                if (e.GetProperty("packet_id").GetInt32() == 0x54)
                {
                    var s = e.GetProperty("recorded_sound");
                    _ = s.GetProperty("flags").GetByte();
                    _ = s.GetProperty("sound_id").GetUInt16();
                    _ = s.GetProperty("volume_word").GetUInt16();
                    _ = s.GetProperty("x").GetUInt16();
                    _ = s.GetProperty("y").GetUInt16();
                    _ = s.GetProperty("z").GetInt16();
                }
                else if (e.TryGetProperty("recorded_sound", out _)) throw new InvalidDataException("Sound payload on non-sound packet");
                last = t;''')
    transport=once(transport,'            _playing = !_playing;','            _playing = !_playing;\n            if (!_playing) _importer.StopRecordedSounds();')
    transport=once(transport,'            _playing = false;\n            try','            _playing = false;\n            _importer.StopRecordedSounds();\n            try')
    transport=once(transport,'                else if (cmd == "pause") _playing = false;','                else if (cmd == "pause") { _playing = false; _importer.StopRecordedSounds(); }')
    transport=once(transport,'                        _importer.ApplyDelta(_events[_next]);\n                        _next++;','                        _importer.ApplyDelta(_events[_next]);\n                        _importer.PlayRecordedSound(_events[_next]);\n                        _next++;')
    transport=once(transport,'                        _playing = false;\n                        Console.WriteLine','                        _playing = false;\n                        _importer.StopRecordedSounds();\n                        Console.WriteLine')
    transport=once(transport,'                    _failed = true; _playing = false; _lastTitle = -1;','                    _failed = true; _playing = false; _lastTitle = -1;\n                    _importer.StopRecordedSounds();')
    transport=once(transport,'        public void Dispose() => _document.Dispose();','        public void Dispose() { _importer.StopRecordedSounds(); _document.Dispose(); }')
    return importer,transport

def apply(fork):
    dest=fork/'src/ClassicUO.Client/Game/OfflineReplay'
    files=[dest/'OfflineBootstrapWorldImporter.cs',dest/'OfflineClipPlayerV62.cs']
    refs=[ADAPTER/'OfflineBootstrapWorldImporter_v61.cs',ADAPTER/'OfflineClipPlayerV62.cs']
    if any(p.read_bytes()!=q.read_bytes() for p,q in zip(files,refs)): raise ValueError('v65 adapter differs from exact expected reference')
    updated=generate(*(p.read_text(encoding='utf-8') for p in files))
    for p,s in zip(files,updated):p.write_text(s,encoding='utf-8',newline='\n')
    return dict(importer_sha256=sha(files[0]),clip_player_sha256=sha(files[1]))
