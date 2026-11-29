// Offline RPV Player v0.60 - candidate timed ClassicUO world adapter (requires Windows test).
// Place this inside src/ClassicUO.Client/Game/OfflineReplay in a LOCAL ClassicUO fork.
// No UO assets or original client code are included here.
// This adapter is used by the experimental offline GameScene.
using System;
using System.Collections.Generic;
using System.IO;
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
            if (_world.Player != null || _world.Mobiles.Count != 0 || _world.Items.Count != 0)
                throw new InvalidOperationException("Fresh World required for initial offline scene");
            _world.CreatePlayer(playerSerial);
            _world.MapIndex = mapIndex;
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
            foreach (JsonElement mob in delta.GetProperty("mobiles_upsert").EnumerateArray()) UpsertMobile(mob);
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
            if (data.GetProperty("packet_id").GetInt32() != 0xA1) return;
            uint serial = data.GetProperty("serial").GetUInt32();
            Mobile mobile = serial == PlayerSerial ? _world.Player : _world.Mobiles.Get(serial);
            if (mobile == null || mobile.IsDestroyed) return;
            mobile.Hits = checked((ushort)data.GetProperty("current").GetInt32());
            mobile.HitsMax = checked((ushort)data.GetProperty("maximum").GetInt32());
        }

        private void UpsertMobile(JsonElement data)
        {
            uint serial = data.GetProperty("serial").GetUInt32();
            Mobile mobile = serial == PlayerSerial ? _world.Player : _world.GetOrCreateMobile(serial);
            mobile.Graphic = checked((ushort)data.GetProperty("body").GetInt32());
            mobile.FixHue(checked((ushort)data.GetProperty("hue").GetInt32()));
            mobile.Direction = (Direction)(byte)data.GetProperty("direction").GetInt32();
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
            if (mobile.X != x || mobile.Y != y || mobile.Z != z || CurrentReplayTimeMs == 0)
            {
                mobile.ClearSteps(); // endpoint only; no fabricated movement interpolation
                mobile.SetInWorldTile(x, y, z);
            }
            if (serial == PlayerSerial) _world.RangeSize = new Point(x, y);
            MobilesImported++;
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
