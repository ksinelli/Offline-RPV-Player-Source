"""Candidate persistent corpse equipment link adapter, composed with v104.
Uses existing items only; no corpse timeout or inferred deletion.
"""
from patch_recorded_deaths_v104 import generate as death_generate, once, sha, ADAPTER

def generate(importer,transport,world):
    importer,transport,world=death_generate(importer,transport,world)
    importer=once(importer,'        private void ApplyVital(JsonElement data)', '''        // Apply persistent corpse appearances on both playback and seek.
        // Never create an item from a layer reference alone or steal an equipped item.
        private void ApplyRecordedCorpseLayers(JsonElement delta)
        {
            if (!delta.TryGetProperty("corpse_layer_links", out var rows)) return;
            foreach (var row in rows.EnumerateArray())
            {
                uint corpseSerial = row.GetProperty("corpse_serial").GetUInt32();
                uint itemSerial = row.GetProperty("serial").GetUInt32();
                var corpse = _world.Items.Get(corpseSerial);
                var item = _world.Items.Get(itemSerial);
                byte layer = row.GetProperty("layer").GetByte();
                if (corpse == null || corpse.IsDestroyed || !corpse.IsCorpse || !corpse.OnGround ||
                    item == null || item.IsDestroyed || itemSerial == corpseSerial || item.Container != corpseSerial ||
                    layer == 0 || layer > 29 || layer == (byte)Layer.Backpack) continue;
                string op = row.GetProperty("op").GetString();
                if (op == "clear")
                {
                    if (item.Layer == (Layer)layer) item.Layer = (Layer)0;
                    continue;
                }
                if (op != "link") throw new InvalidDataException("Unexpected corpse layer operation");
                var old = corpse.FindItemByLayer((Layer)layer);
                if (old != null && !ReferenceEquals(old, item)) continue; // do not overwrite unrelated equipment
                if (ReferenceEquals(old, item)) continue;
                // Same local linking mechanism as the native 0x89 handler; no packets sent.
                _world.RemoveItemFromContainer(item);
                item.Container = corpseSerial;
                item.Layer = (Layer)layer;
                item.CheckGraphicChange();
                corpse.PushToBack(item);
            }
        }

        private void ApplyVital(JsonElement data)''')
    importer=once(importer,'            foreach (JsonElement vital in delta.GetProperty("vitals_upsert").EnumerateArray()) ApplyVital(vital);','            ApplyRecordedCorpseLayers(delta);\n            foreach (JsonElement vital in delta.GetProperty("vitals_upsert").EnumerateArray()) ApplyVital(vital);')
    return importer,transport,world

def apply(fork):
    dest=fork/'src/ClassicUO.Client/Game/OfflineReplay'; files=[dest/'OfflineBootstrapWorldImporter.cs',dest/'OfflineClipPlayerV62.cs',fork/'src/ClassicUO.Client/Game/World.cs']
    refs=[ADAPTER/'OfflineBootstrapWorldImporter_v61.cs',ADAPTER/'OfflineClipPlayerV62.cs']
    if any(p.read_bytes()!=q.read_bytes() for p,q in zip(files,refs)):raise ValueError('v65 adapter differs from expected reference')
    updated=generate(*(p.read_text(encoding='utf-8-sig') for p in files))
    for p,s in zip(files,updated):p.write_text(s,encoding='utf-8',newline='\n')
    return dict(importer_sha256=sha(files[0]),clip_player_sha256=sha(files[1]),world_sha256=sha(files[2]))
