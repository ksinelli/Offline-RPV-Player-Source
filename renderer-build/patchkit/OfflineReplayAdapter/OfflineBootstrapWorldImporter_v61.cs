// Offline RPV Player v0.60 - candidate timed ClassicUO world adapter (requires Windows test).
// Place this inside src/ClassicUO.Client/Game/OfflineReplay in a LOCAL ClassicUO fork.
// No UO assets or original client code are included here.
// This adapter is used by the experimental offline GameScene.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Threading;
using ClassicUO.Configuration;
using ClassicUO.Game.Data;
using ClassicUO.Game.GameObjects;
using Microsoft.Xna.Framework;

namespace ClassicUO.Game.OfflineReplay
{
    /// <summary>
    /// Apply validated v0.57 RPV world snapshots to a ClassicUO World on the
    /// GAME THREAD, after assets and an offline-only profile are initialized.
    ///
    /// Deliberately does not use NetClient or PacketHandlers and does not touch
    /// the network. The enclosing GameScene MUST additionally disable its own
    /// live connection assumptions before being used for offline replay.
    /// </summary>
    internal sealed class OfflineBootstrapWorldImporter
    {
        private readonly World _world;
        private readonly int _gameThread;
        private bool _loaded;
        public int GroundItemsImported { get; private set; }
        public int MobilesImported { get; private set; }
        public int DeferredContainedOrWornItems { get; private set; }
        public int EquippedItemsImported { get; private set; }
        public long CurrentReplayTimeMs { get; private set; }
        public uint PlayerSerial { get; private set; }
        public string PositionStatus => $"{_world.Player.X},{_world.Player.Y},{_world.Player.Z}";
        public int ForcedAccepted { get; private set; }
        public int ForcedRejected { get; private set; }
        public void ResetSnapshot(string path)
        {
            RequireGameThread();
            foreach (var serial in _world.Items.Keys.ToArray()) _world.RemoveItem(serial, true);
            foreach (var serial in _world.Mobiles.Keys.ToArray())
                if (serial != PlayerSerial) _world.RemoveMobile(serial, true);
            _world.Player.ClearSteps();
            _world.Player.Hits = _world.Player.HitsMax = 0;
            _world.Player.Mana = _world.Player.ManaMax = 0;
            _world.Player.Stamina = _world.Player.StaminaMax = 0;
            CurrentReplayTimeMs = 0;
            GroundItemsImported = MobilesImported = EquippedItemsImported = DeferredContainedOrWornItems = 0;
            ForcedAccepted = ForcedRejected = 0;
            _loaded = false;
            LoadInitialSnapshot(path);
        }

        public OfflineBootstrapWorldImporter(World world)
        {
            _world = world ?? throw new ArgumentNullException(nameof(world));
            _gameThread = Thread.CurrentThread.ManagedThreadId;
        }

        private void RequireGameThread()
        {
            if (Thread.CurrentThread.ManagedThreadId != _gameThread)
                throw new InvalidOperationException("RPV world mutation must run on ClassicUO game thread");
        }

        /// <summary>Read a JSON bootstrap previously validated/exported by Python.</summary>
        public void LoadInitialSnapshot(string jsonPath)
        {
            RequireGameThread();
            if (_loaded) throw new InvalidOperationException("Initial snapshot already loaded");
            if (ProfileManager.CurrentProfile == null)
                throw new InvalidOperationException("Create a local offline profile before loading world");

            using JsonDocument document = JsonDocument.Parse(File.ReadAllText(jsonPath));
            JsonElement root = document.RootElement;
            if (root.GetProperty("kind").GetString() != "offline-world-bootstrap" ||
                root.GetProperty("schema").GetString() != "offline-rpv-classicuo-bootstrap/1" ||
                root.GetProperty("server_connection_required").ValueKind != JsonValueKind.False)
                throw new InvalidDataException("Invalid or network-requiring bootstrap");
            JsonElement map = root.GetProperty("map_index");
            if (map.ValueKind != JsonValueKind.Number)
                throw new InvalidDataException("Explicit map index is required for display");
            int mapIndex = map.GetInt32();
            if (mapIndex < 0 || mapIndex > 5)
                throw new InvalidDataException("Invalid UO display map");
            JsonElement worldJson = root.GetProperty("world");
            string expected = root.GetProperty("world_sha256").GetString() ?? "";
            byte[] bytes = Encoding.UTF8.GetBytes(worldJson.GetRawText() + "\n");
            string digest = Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
            if (!string.Equals(digest, expected, StringComparison.Ordinal))
                throw new InvalidDataException("World snapshot digest mismatch");
            long timeMs = root.GetProperty("time_ms").GetInt64();
            if (timeMs < 0 || worldJson.GetProperty("time_ms").GetInt64() != timeMs)
                throw new InvalidDataException("Snapshot timestamp mismatch");

            uint playerSerial = worldJson.GetProperty("player_serial").GetUInt32();
            JsonElement mobiles = worldJson.GetProperty("mobiles");
            bool containsPlayer = false;
            foreach (JsonElement mobile in mobiles.EnumerateArray())
                if (mobile.GetProperty("serial").GetUInt32() == playerSerial) containsPlayer = true;
            if (!containsPlayer || playerSerial == 0)
                throw new InvalidDataException("Player missing from bootstrap");

            // World is expected to be fresh; do not replace a live connected scene.
            if (_world.Player == null)
            {
                if (_world.Mobiles.Count != 0 || _world.Items.Count != 0) throw new InvalidOperationException("Fresh World required");
                _world.CreatePlayer(playerSerial);
                _world.MapIndex = mapIndex;
            }
            else if (_world.Player.Serial != playerSerial || _world.MapIndex != mapIndex || _world.Mobiles.Count != 1 || _world.Items.Count != 0)
                throw new InvalidOperationException("Reset did not produce clean replay world");
            PlayerSerial = playerSerial;

            foreach (JsonElement mobile in mobiles.EnumerateArray()) UpsertMobile(mobile);
            foreach (JsonElement item in worldJson.GetProperty("items").EnumerateArray()) UpsertItem(item);
            // Second pass: both the mobiles and their items exist; only link
            // explicitly recorded worn items to existing mobiles, exactly as the
            // native equip handler links an item to its owner. No invented inventory.
            var linkedLayers = new HashSet<(uint, byte)>();
            foreach (JsonElement data in worldJson.GetProperty("items").EnumerateArray())
            {
                uint parent = data.GetProperty("parent").GetUInt32();
                byte layer = data.GetProperty("layer").GetByte();
                if (parent == 0 || layer == 0) continue;
                Mobile owner = parent == PlayerSerial ? _world.Player : _world.Mobiles.Get(parent);
                if (owner == null) continue;
                if (!linkedLayers.Add((parent, layer)))
                    throw new InvalidDataException("Duplicate equipment layer in snapshot");
                Item item = _world.Items.Get(data.GetProperty("serial").GetUInt32());
                if (item == null) throw new InvalidDataException("Missing equipment item");
                item.CheckGraphicChange();
                owner.PushToBack(item);
                EquippedItemsImported++;
                DeferredContainedOrWornItems--;
            }
            Console.WriteLine($"Offline RPV snapshot: {MobilesImported} mobiles, {GroundItemsImported} ground items, {EquippedItemsImported} linked equipment items, {DeferredContainedOrWornItems} deferred items");
            foreach (JsonElement vital in worldJson.GetProperty("vitals").EnumerateArray()) ApplyVital(vital);
            CurrentReplayTimeMs = timeMs;
            _loaded = true;
        }

        /// <summary>
        /// Apply recorded mobile/item changes, equipment and available health packets.
        /// Effects, journal, contained-item gumps and historical animation phase remain incomplete.
        /// </summary>
        public void ApplyDelta(JsonElement delta)
        {
            RequireGameThread();
            if (!_loaded) throw new InvalidOperationException("Load the initial snapshot first");
            if (delta.GetProperty("kind").GetString() != "delta")
                throw new InvalidDataException("Expected normalized delta");
            long t = delta.GetProperty("time_ms").GetInt64();
            if (t < CurrentReplayTimeMs) throw new InvalidDataException("Non-monotonic replay time");
            foreach (JsonElement id in delta.GetProperty("items_remove").EnumerateArray())
                _world.RemoveItem(id.GetUInt32(), true);
            foreach (JsonElement id in delta.GetProperty("mobiles_remove").EnumerateArray())
            {
                uint serial = id.GetUInt32();
                if (serial == PlayerSerial)
                    throw new InvalidDataException("Cannot remove player mobile during replay");
                _world.RemoveMobile(serial, true);
            }
            int packetId = delta.GetProperty("packet_id").GetInt32();
            foreach (JsonElement mob in delta.GetProperty("mobiles_upsert").EnumerateArray())
                UpsertMobile(mob, packetId == 0x20 || packetId == 0x77 || packetId == 0x78);
            if (packetId == 0x97) ApplyForcedStep(delta.GetProperty("forced_direction").GetByte(), t);
            foreach (JsonElement item in delta.GetProperty("items_upsert").EnumerateArray()) UpsertItem(item);
            foreach (JsonElement data in delta.GetProperty("items_upsert").EnumerateArray())
            {
                uint parent = data.GetProperty("parent").GetUInt32();
                byte layer = data.GetProperty("layer").GetByte();
                if (parent == 0 || layer == 0) continue;
                Mobile owner = parent == PlayerSerial ? _world.Player : _world.Mobiles.Get(parent);
                Item item = _world.Items.Get(data.GetProperty("serial").GetUInt32());
                if (owner == null || item == null || owner.IsDestroyed || item.IsDestroyed) continue;
                Item old = owner.FindItemByLayer((Layer)layer);
                if (old != null && !ReferenceEquals(old, item)) _world.RemoveItem(old.Serial, true);
                if (!ReferenceEquals(old, item)) { item.CheckGraphicChange(); owner.PushToBack(item); }
            }
            foreach (JsonElement vital in delta.GetProperty("vitals_upsert").EnumerateArray()) ApplyVital(vital);
            CurrentReplayTimeMs = t;
        }

        private void ApplyVital(JsonElement data)
        {
            int packetId = data.GetProperty("packet_id").GetInt32();
            uint serial = data.GetProperty("serial").GetUInt32();
            Mobile mobile = serial == PlayerSerial ? _world.Player : _world.Mobiles.Get(serial);
            if (mobile == null || mobile.IsDestroyed) return;
            ushort current = data.GetProperty("current").GetUInt16();
            ushort max = data.GetProperty("maximum").GetUInt16();
            if (packetId == 0xA1) { mobile.Hits = current; mobile.HitsMax = max; }
            if (packetId == 0xA2) { mobile.Mana = current; mobile.ManaMax = max; }
            if (packetId == 0xA3) { mobile.Stamina = current; mobile.StaminaMax = max; }
        }

        private void UpsertMobile(JsonElement data, bool authoritativePlayerPosition = true)
        {
            uint serial = data.GetProperty("serial").GetUInt32();
            Mobile mobile = serial == PlayerSerial ? _world.Player : _world.GetOrCreateMobile(serial);
            mobile.Graphic = checked((ushort)data.GetProperty("body").GetInt32());
            mobile.CheckGraphicChange();
            mobile.FixHue(checked((ushort)data.GetProperty("hue").GetInt32()));
            if (serial != PlayerSerial || authoritativePlayerPosition) mobile.Direction = (Direction)(data.GetProperty("direction").GetInt32() & 7);
            mobile.Flags = (Flags)(byte)data.GetProperty("flags").GetInt32();
            mobile.NotorietyFlag = (NotorietyFlag)(byte)data.GetProperty("notoriety").GetInt32();
            mobile.Name = data.GetProperty("name").GetString() ?? "";
            ushort maxHits = checked((ushort)data.GetProperty("hits_max").GetInt32());
            if (maxHits > 0 && mobile.HitsMax == 0)
            {
                mobile.Hits = checked((ushort)data.GetProperty("hits").GetInt32());
                mobile.HitsMax = maxHits;
            }
            ushort x = checked((ushort)data.GetProperty("x").GetInt32());
            ushort y = checked((ushort)data.GetProperty("y").GetInt32());
            sbyte z = checked((sbyte)data.GetProperty("z").GetInt32());
            if ((serial != PlayerSerial || authoritativePlayerPosition) && (mobile.X != x || mobile.Y != y || mobile.Z != z || CurrentReplayTimeMs == 0))
            {
                mobile.ClearSteps(); // endpoint only; no fabricated movement interpolation
                mobile.SetInWorldTile(x, y, z);
            }
            if (serial == PlayerSerial) _world.RangeSize = new Point(mobile.X, mobile.Y);
            MobilesImported++;
        }

        // Directional commands do not contain an absolute destination. Use local geometry,
        // not the v0.60 optimistic XY accumulation. This is a compatibility hypothesis,
        // not proof of the original client's queue decisions.
        private void ApplyForcedStep(byte recordedDirection, long time)
        {
            var player = _world.Player;
            int x = player.X, y = player.Y;
            sbyte z = player.Z;
            var dir = (Direction)(recordedDirection & 7);
            // Pathfinder reads already loaded neighbors; ensure they exist even when seeking.
            for (int dx = -1; dx <= 1; dx++)
                for (int dy = -1; dy <= 1; dy++) _world.Map.GetChunk(x + dx, y + dy, true);
            if (player.Pathfinder.CanWalk(ref dir, ref x, ref y, ref z))
            {
                player.ClearSteps();
                player.Direction = dir;
                player.SetInWorldTile(checked((ushort)x), checked((ushort)y), z);
                _world.RangeSize = new Point(x, y);
                ForcedAccepted++;
            }
            else { ForcedRejected++; player.Direction = (Direction)(recordedDirection & 7); }
            Console.WriteLine($"RPV step {time} ms dir={recordedDirection & 7}: {PositionStatus}, accepted={ForcedAccepted}, rejected={ForcedRejected}");
        }

        private void UpsertItem(JsonElement data)
        {
            uint serial = data.GetProperty("serial").GetUInt32();
            Item existing = _world.Items.Get(serial);
            if (existing != null && !existing.IsDestroyed)
                _world.RemoveItemFromContainer(existing);
            Item item = _world.GetOrCreateItem(serial);
            item.Graphic = checked((ushort)data.GetProperty("art").GetInt32());
            item.FixHue(checked((ushort)data.GetProperty("hue").GetInt32()));
            item.Amount = checked((ushort)data.GetProperty("amount").GetInt32());
            item.Direction = (Direction)(byte)data.GetProperty("direction").GetInt32();
            item.Flags = (Flags)(byte)data.GetProperty("flags").GetInt32();
            item.Layer = (Layer)(byte)data.GetProperty("layer").GetInt32();
            item.Name = data.GetProperty("name").GetString() ?? "";
            uint parent = data.GetProperty("parent").GetUInt32();
            if (parent != 0)
            {
                // We deliberately don't render inventory items on the ground.
                // Worn items are linked in a separate pass after mobiles exist.
                // Inventory container gumps remain deferred.
                item.RemoveFromTile();
                item.Container = parent;
                DeferredContainedOrWornItems++;
                return;
            }
            item.Container = 0xFFFF_FFFF;
            item.CheckGraphicChange(); // native CanBeDrawn NO DRAW filtering
            item.SetInWorldTile(
                checked((ushort)data.GetProperty("x").GetInt32()),
                checked((ushort)data.GetProperty("y").GetInt32()),
                checked((sbyte)data.GetProperty("z").GetInt32()));
            GroundItemsImported++;
        }
    }
}
