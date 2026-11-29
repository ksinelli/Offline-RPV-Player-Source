// Offline RPV Player v0.57 - ClassicUO world adapter (SOURCE-ONLY, UNCOMPILED).
// Place this inside src/ClassicUO.Client/Game/OfflineReplay in a LOCAL ClassicUO fork.
// No UO assets or original client code are included here.
// This is NOT an executable offline GameScene or a working replacement renderer.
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
            CurrentReplayTimeMs = timeMs;
            _loaded = true;
        }

        /// <summary>
        /// Apply the subset of normalized events directly supported by v0.57.
        /// Effects, chat/vitals UI, worn/contained item graphs and historical
        /// animation scheduling intentionally remain unimplemented.
        /// </summary>
        public void ApplyDelta(JsonElement delta)
        {
            RequireGameThread();
            if (!_loaded) throw new InvalidOperationException("Load the initial snapshot first");
            if (delta.GetProperty("kind").GetString() != "delta")
                throw new InvalidDataException("Expected normalized delta");
            long t = delta.GetProperty("time_ms").GetInt64();
            if (t < CurrentReplayTimeMs) throw new InvalidDataException("Non-monotonic replay time");
            foreach (JsonElement id in delta.GetProperty("mobiles_remove").EnumerateArray())
            {
                uint serial = id.GetUInt32();
                if (serial == PlayerSerial)
                    throw new InvalidDataException("Cannot remove player mobile during replay");
                _world.RemoveMobile(serial, true);
            }
            foreach (JsonElement id in delta.GetProperty("items_remove").EnumerateArray())
                _world.RemoveItem(id.GetUInt32(), true);
            foreach (JsonElement mob in delta.GetProperty("mobiles_upsert").EnumerateArray()) UpsertMobile(mob);
            foreach (JsonElement item in delta.GetProperty("items_upsert").EnumerateArray()) UpsertItem(item);
            CurrentReplayTimeMs = t;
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
            mobile.Hits = checked((ushort)data.GetProperty("hits").GetInt32());
            mobile.HitsMax = checked((ushort)data.GetProperty("hits_max").GetInt32());
            mobile.ClearSteps(); // do not synthesize missing movement phase
            ushort x = checked((ushort)data.GetProperty("x").GetInt32());
            ushort y = checked((ushort)data.GetProperty("y").GetInt32());
            sbyte z = checked((sbyte)data.GetProperty("z").GetInt32());
            mobile.SetInWorldTile(x, y, z);
            if (serial == PlayerSerial) _world.RangeSize = new Point(x, y);
            MobilesImported++;
        }

        private void UpsertItem(JsonElement data)
        {
            uint serial = data.GetProperty("serial").GetUInt32();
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
                // Linking to mobile equipment/container graphs requires a separate
                // ClassicUO lifecycle adapter and will be added after build tests.
                item.RemoveFromTile();
                item.Container = parent;
                DeferredContainedOrWornItems++;
                return;
            }
            item.Container = 0xFFFF_FFFF;
            item.SetInWorldTile(
                checked((ushort)data.GetProperty("x").GetInt32()),
                checked((ushort)data.GetProperty("y").GetInt32()),
                checked((sbyte)data.GetProperty("z").GetInt32()));
            GroundItemsImported++;
        }
    }
}
