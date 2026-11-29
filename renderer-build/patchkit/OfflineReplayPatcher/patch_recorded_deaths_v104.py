"""Optional native death pose overlay; does not alter packet-world removals or seek."""
from patch_recorded_animations_v103 import generate as animation_generate, once, sha, ADAPTER

def generate(importer,transport,world):
    importer,transport,world=animation_generate(importer,transport,world)
    importer=once(importer,'        private bool _recordedAnimationsFailed;', '''        private bool _recordedAnimationsFailed;
        private bool _deathPreviewFailed;
        private readonly Dictionary<uint, Mobile> _deathPreviewActors = new Dictionary<uint, Mobile>();
        private readonly Dictionary<uint, Item> _deathPreviewEquipment = new Dictionary<uint, Item>();
        public void PlayRecordedDeathPose(JsonElement e)
        {
            RequireGameThread();
            if (_deathPreviewFailed || Environment.GetEnvironmentVariable("CUO_RPV_DEATH_PREVIEW") != "1" || !e.TryGetProperty("death_presentation", out var p)) return;
            uint original = p.GetProperty("serial").GetUInt32();
            uint temporary = original | 0x80000000u;
            if (original == PlayerSerial || original == 0 || original >= 0x40000000u) return;
            // The recorded removal has already been applied. Do not replace a living entity.
            if (_world.Mobiles.Get(original) != null || _world.Items.Get(p.GetProperty("corpse_serial").GetUInt32()) != null) return;
            if (_world.Mobiles.Get(temporary) != null) return;
            foreach (var row in p.GetProperty("equipment").EnumerateArray())
                if (_world.Items.Get(row.GetProperty("item").GetProperty("serial").GetUInt32()) != null) return;
            try
            {
                ushort body = p.GetProperty("body").GetUInt16();
                if (body != 400 && body != 401) return;
                var animations = Client.Game.UO.Animations;
                ushort graphic = body;
                animations.ConvertBodyIfNeeded(ref graphic);
                byte group = Client.Game.UO.FileManager.Animations.GetDeathAction(graphic,
                    animations.GetAnimFlags(graphic), animations.GetAnimType(graphic), p.GetProperty("running").GetUInt32() != 0, true);
                // Same high-bit presentation convention as the pinned native death handler.
                // The server corpse is already deleted; do not register or prolong it.
                Mobile actor = _world.GetOrCreateMobile(temporary);
                _deathPreviewActors[temporary] = actor;
                actor.Graphic = body;
                actor.CheckGraphicChange();
                actor.FixHue(p.GetProperty("hue").GetUInt16());
                actor.Direction = (Direction)p.GetProperty("direction").GetByte();
                actor.ClearSteps();
                foreach (var row in p.GetProperty("equipment").EnumerateArray())
                {
                    var data = row.GetProperty("item");
                    uint serial = data.GetProperty("serial").GetUInt32();
                    Item item = _world.GetOrCreateItem(serial);
                    _deathPreviewEquipment[serial] = item;
                    item.Graphic = data.GetProperty("art").GetUInt16();
                    item.FixHue(data.GetProperty("hue").GetUInt16());
                    item.Amount = data.GetProperty("amount").GetUInt16();
                    item.Layer = (Layer)data.GetProperty("layer").GetByte();
                    item.Container = temporary;
                    item.CheckGraphicChange();
                    actor.PushToBack(item);
                }
                actor.SetInWorldTile(p.GetProperty("x").GetUInt16(), p.GetProperty("y").GetUInt16(), checked((sbyte)p.GetProperty("z").GetInt32()));
                actor.SetAnimation(group, 0, 5, 1);
                actor.AnimIndex = 0;
                Console.WriteLine($"RPV optional native death pose {original:X8} at {e.GetProperty("time_ms").GetInt64()} ms");
            }
            catch (Exception ex)
            {
                _deathPreviewFailed = true;
                Console.WriteLine($"RPV death preview disabled: {ex}");
                ClearRecordedDeathPoses();
            }
        }
        public void ClearRecordedDeathPoses()
        {
            RequireGameThread();
            foreach (var pair in _deathPreviewActors)
            {
                if (!ReferenceEquals(_world.Mobiles.Get(pair.Key), pair.Value)) continue;
                if (!pair.Value.IsDestroyed) _world.RemoveMobile(pair.Key, true);
                else _world.Mobiles.Remove(pair.Key);
            }
            foreach (var pair in _deathPreviewEquipment)
            {
                if (!ReferenceEquals(_world.Items.Get(pair.Key), pair.Value)) continue;
                if (!pair.Value.IsDestroyed) _world.RemoveItem(pair.Key, true);
                else _world.Items.Remove(pair.Key);
            }
            _deathPreviewActors.Clear();
            _deathPreviewEquipment.Clear();
        }
''')
    importer=once(importer,'            ClearRecordedAnimations();\n            foreach','            ClearRecordedAnimations();\n            ClearRecordedDeathPoses();\n            foreach')
    transport=once(transport,'                last = t;', '''                if ((op == 0xAF) != e.TryGetProperty("recorded_death", out var death) || (op == 0x89) != e.TryGetProperty("recorded_corpse_equipment", out var equipment))
                    throw new InvalidDataException("Missing or unexpected death packet overlay");
                if (e.TryGetProperty("death_presentation", out var pose))
                {
                    uint serial = pose.GetProperty("serial").GetUInt32();
                    uint corpse = pose.GetProperty("corpse_serial").GetUInt32();
                    bool removed = false, corpseRemoved = false;
                    foreach (var x in e.GetProperty("mobiles_remove").EnumerateArray()) if (x.GetUInt32() == serial) removed = true;
                    foreach (var x in e.GetProperty("items_remove").EnumerateArray()) if (x.GetUInt32() == corpse) corpseRemoved = true;
                    if (!removed || !corpseRemoved || serial == importer.PlayerSerial || serial == 0 || serial >= 0x40000000u) throw new InvalidDataException("Invalid death preview boundary");
                }
                last = t;''')
    transport=once(transport,'                        _importer.PlayRecordedAnimation(_events[_next]);','                        _importer.PlayRecordedAnimation(_events[_next]);\n                        _importer.PlayRecordedDeathPose(_events[_next]);')
    transport=transport.replace('_importer.ClearRecordedAnimations();','_importer.ClearRecordedAnimations(); _importer.ClearRecordedDeathPoses();')
    return importer,transport,world

def apply(fork):
    dest=fork/'src/ClassicUO.Client/Game/OfflineReplay'; files=[dest/'OfflineBootstrapWorldImporter.cs',dest/'OfflineClipPlayerV62.cs',fork/'src/ClassicUO.Client/Game/World.cs']
    refs=[ADAPTER/'OfflineBootstrapWorldImporter_v61.cs',ADAPTER/'OfflineClipPlayerV62.cs']
    if any(p.read_bytes()!=q.read_bytes() for p,q in zip(files,refs)):raise ValueError('v65 adapter differs from expected reference')
    updated=generate(*(p.read_text(encoding='utf-8-sig') for p in files))
    for p,s in zip(files,updated):p.write_text(s,encoding='utf-8',newline='\n')
    return dict(importer_sha256=sha(files[0]),clip_player_sha256=sha(files[1]),world_sha256=sha(files[2]))
