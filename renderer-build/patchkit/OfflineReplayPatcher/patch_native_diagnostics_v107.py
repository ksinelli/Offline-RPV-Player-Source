"""Cumulative v106 overlay with read-only dispatch/API diagnostics. No timing changes."""
from patch_observed_midpoints_v106 import generate as base_generate, ADAPTER, once, sha


def generate(importer, transport, world, controller):
    importer, transport, world, controller = base_generate(importer, transport, world, controller)
    # These are counts of calls returning without exception, not rendered/audible events.
    importer = once(importer, '        private bool _deathPreviewFailed;', '''        private bool _deathPreviewFailed;
        private long _soundCalls, _effectCalls, _animationCalls, _deathCalls;
        public void WriteOfflineDiagnostics(Utf8JsonWriter writer)
        {
            writer.WriteStartObject("api_calls");
            writer.WriteNumber("sound", _soundCalls);
            writer.WriteNumber("effect", _effectCalls);
            writer.WriteNumber("animation", _animationCalls);
            writer.WriteNumber("death", _deathCalls);
            writer.WriteEndObject();
            writer.WriteStartObject("disabled");
            writer.WriteBoolean("sound", _recordedAudioFailed);
            writer.WriteBoolean("effect", _recordedEffectsFailed);
            writer.WriteBoolean("animation", _recordedAnimationsFailed);
            writer.WriteBoolean("death", _deathPreviewFailed);
            writer.WriteEndObject();
            writer.WriteBoolean("death_preview_enabled", Environment.GetEnvironmentVariable("CUO_RPV_DEATH_PREVIEW") == "1");
        }
''')
    for anchor, extra in [
        ('sound.GetProperty("y").GetUInt16());', '_soundCalls++;'),
        ('false, (GraphicEffectBlendMode)(f.GetProperty("render_mode").GetUInt32() % 7));', '_effectCalls++;'),
        ('if (forward && count != 0) mobile.AnimationFrameCount = count;', '_animationCalls++;'),
        ('actor.AnimIndex = 0;', '_deathCalls++;')]:
        importer = once(importer, anchor, anchor+'\n                '+extra)
    transport = once(transport, '        private int _next;', '''        private int _next;
        private long _soundDispatch, _effectDispatch, _animationDispatch, _deathDispatch;
        private void CountForwardDispatch(JsonElement e)
        {
            if (e.TryGetProperty("recorded_sound", out _)) _soundDispatch++;
            if (e.TryGetProperty("recorded_effect", out _)) _effectDispatch++;
            if (e.TryGetProperty("recorded_animation", out _)) _animationDispatch++;
            if (e.TryGetProperty("death_presentation", out _)) _deathDispatch++;
        }
''')
    transport = once(transport, '                        _importer.PlayRecordedDeathPose(_events[_next]);', '''                        _importer.PlayRecordedDeathPose(_events[_next]);
                        CountForwardDispatch(_events[_next]);''')
    transport = once(transport, '                    writer.WriteString("xyz", _importer.PositionStatus);', '''                    writer.WriteString("xyz", _importer.PositionStatus);
                    writer.WriteNumber("next", _next);
                    writer.WriteStartObject("dispatch");
                    writer.WriteNumber("sound", _soundDispatch);
                    writer.WriteNumber("effect", _effectDispatch);
                    writer.WriteNumber("animation", _animationDispatch);
                    writer.WriteNumber("death", _deathDispatch);
                    writer.WriteEndObject();
                    _importer.WriteOfflineDiagnostics(writer);''')
    return importer, transport, world, controller


def apply(fork):
    root=fork/'src/ClassicUO.Client';dest=root/'Game/OfflineReplay'
    files=[dest/'OfflineBootstrapWorldImporter.cs',dest/'OfflineClipPlayerV62.cs',root/'Game/World.cs',root/'GameController.cs']
    refs=[ADAPTER/'OfflineBootstrapWorldImporter_v61.cs',ADAPTER/'OfflineClipPlayerV62.cs']
    if any(p.read_bytes()!=q.read_bytes() for p,q in zip(files,refs)): raise ValueError('v65 adapter differs from reference')
    updated=generate(*(p.read_text(encoding='utf-8-sig') for p in files))
    new=dest/'OfflineObservedMidpointsV106.cs'
    if new.exists(): raise ValueError('midpoint source already exists')
    for p,s in zip(files,updated):p.write_text(s,encoding='utf-8',newline='\n')
    new.write_bytes((ADAPTER/new.name).read_bytes())
    return dict(importer_sha256=sha(files[0]),clip_player_sha256=sha(files[1]),world_sha256=sha(files[2]),controller_sha256=sha(files[3]),midpoint_source_sha256=sha(new))
