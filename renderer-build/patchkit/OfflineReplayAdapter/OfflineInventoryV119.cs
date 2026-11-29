// Source-only offline native inventory adapter. No network or synthetic item data.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text.Json;
using ClassicUO.Game.Data;
using ClassicUO.Game.GameObjects;
using ClassicUO.Game.Managers;
using ClassicUO.Game.UI.Gumps;
using Microsoft.Xna.Framework;

namespace ClassicUO.Game.OfflineReplay
{
    internal static class OfflineInventoryV119
    {
        private const string ClipHash = "55233a7048b36b3eb87c3b2a1a4b9084e3c2c3e49b932b83cbb0a20b632c1371";
        private const string TrackHash = "c999f154db6faf3106b857899e8876a13166c9edf89ce6780acb27fa09f05b0a";
        private static JsonElement[] _states;
        private static int _index;
        private static Dictionary<uint, Item> _owned = new();
        private static JsonElement _current;
        private static bool _pending;
        private static uint[] _reopen = Array.Empty<uint>();
        private static bool _reopenPaperdoll;
        public static void WriteDiagnostics(Utf8JsonWriter writer)
        {
            if (!Active || _states == null) return;
            writer.WriteNumber("inventory_state_cursor", _current.GetProperty("cursor").GetInt32());
            writer.WriteNumber("inventory_items", _current.GetProperty("items").GetArrayLength());
            writer.WriteBoolean("inventory_contents_observed", _current.GetProperty("contents_observed").GetBoolean());
        }
        public static void CaptureOpenGumps(World world)
        {
            _reopen = Array.Empty<uint>(); _reopenPaperdoll = false;
            if (!Active || _states == null || world.Player == null) return;
            _reopenPaperdoll = UIManager.GetGump<PaperDollGump>(world.Player.Serial) != null;
            var root = _current.GetProperty("backpack");
            if (root.ValueKind == JsonValueKind.Null) return;
            _reopen = new[] { Id(root) }.Concat(_owned.Keys).Where(s => UIManager.GetGump<ContainerGump>(s) != null).ToArray();
        }
        public static void RestoreOpenGumps(World world)
        {
            if (!Active) return;
            if (_reopenPaperdoll) OpenPaperdoll(world);
            foreach (uint serial in _reopen) OpenContainer(world, serial, false);
            _reopen = Array.Empty<uint>(); _reopenPaperdoll = false;
        }
        public static bool Active => OfflineReplayMode.Enabled && Environment.GetEnvironmentVariable("CUO_RPV_CLIP_SHA256") == ClipHash && Environment.GetEnvironmentVariable("CUO_RPV_INVENTORY") != null;
        private static uint Id(JsonElement e) => e.GetProperty("serial").GetUInt32();
        private static uint Parent(JsonElement e) => e.GetProperty("parent").GetUInt32();
        // Game thread only. Bootstrap reset destroys prior world objects; do not retain references.
        public static void Reset(World world)
        {
            if (!Active) return;
            if (_states == null)
            {
                byte[] bytes = File.ReadAllBytes(Environment.GetEnvironmentVariable("CUO_RPV_INVENTORY"));
                if (bytes.Length > 8 * 1024 * 1024 || !string.Equals(Convert.ToHexString(SHA256.HashData(bytes)), TrackHash, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("Inventory track digest mismatch");
                using var doc = JsonDocument.Parse(bytes);
                var root = doc.RootElement;
                if (root.GetProperty("schema").GetString() != "offline-rpv-inventory/1" || root.GetProperty("player").GetUInt32() != world.Player.Serial || root.GetProperty("packet_count").GetInt32() != 46109)
                    throw new InvalidDataException("Inventory track identity mismatch");
                _states = root.GetProperty("states").EnumerateArray().Select(e => e.Clone()).ToArray();
                int last = -1;
                foreach (var row in _states)
                {
                    int cursor = row.GetProperty("cursor").GetInt32();
                    if (cursor <= last || cursor > 46109) throw new InvalidDataException("Inventory cursor order");
                    last = cursor;
                }
                if (_states.Length == 0 || _states[0].GetProperty("cursor").GetInt32() != 0) throw new InvalidDataException("Missing inventory bootstrap");
            }
            _owned.Clear();
            _index = 0;
            _current = _states[0];
            _pending = true;
            After(world);
        }
        // Remove vanished children BEFORE the normal world delta. Never delete a ground item
        // or unrelated item; the following world delta retains authority for any transition.
        public static void Before(World world, int cursor)
        {
            if (!Active || _states == null) return;
            if (_index + 1 >= _states.Length || _states[_index + 1].GetProperty("cursor").GetInt32() != cursor) return;
            var next = _states[++_index];
            var keep = next.GetProperty("items").EnumerateArray().ToDictionary(Id);
            foreach (var row in _current.GetProperty("items").EnumerateArray().Reverse())
            {
                uint s = Id(row);
                if (keep.TryGetValue(s, out var newer) && Parent(newer) == Parent(row) && newer.GetProperty("art").GetUInt16() == row.GetProperty("art").GetUInt16()) continue;
                if (_owned.TryGetValue(s, out var owned) && world.Items.TryGetValue(s, out var actual) && ReferenceEquals(actual, owned) && !actual.IsDestroyed && actual.Container == Parent(row))
                    world.RemoveItem(s, true);
                _owned.Remove(s);
            }
            _current = next;
            _pending = true;
        }
        public static void After(World world)
        {
            if (!Active || !_pending) return;
            _pending = false;
            var root = _current.GetProperty("backpack");
            if (root.ValueKind == JsonValueKind.Null) return;
            var backpack = world.Player.FindItemByLayer(Layer.Backpack);
            if (backpack == null || backpack.Serial != Id(root)) throw new InvalidDataException("Recorded backpack missing from native world");
            var known = new HashSet<uint> { backpack.Serial };
            var refresh = new HashSet<uint> { backpack.Serial };
            foreach (var row in _current.GetProperty("items").EnumerateArray())
            {
                uint s = Id(row), parent = Parent(row);
                if (!known.Contains(parent) || !known.Add(s) || row.GetProperty("layer").GetInt32() != 0) throw new InvalidDataException("Inventory tree order or layer mismatch");
                if (!world.Items.TryGetValue(parent, out var container) || container.IsDestroyed) throw new InvalidDataException("Missing inventory parent");
                Item item;
                if (world.Items.TryGetValue(s, out var existing) && !existing.IsDestroyed)
                {
                    if (!_owned.TryGetValue(s, out var owned) || !ReferenceEquals(existing, owned) || existing.Container != parent) throw new InvalidDataException("Inventory/scene serial conflict");
                    item = existing;
                }
                else
                {
                    item = world.GetOrCreateItem(s);
                    item.Container = parent;
                    container.PushToBack(item);
                }
                _owned[s] = item;
                item.Graphic = row.GetProperty("art").GetUInt16();
                item.CheckGraphicChange();
                item.FixHue(row.GetProperty("hue").GetUInt16());
                item.Amount = row.GetProperty("amount").GetUInt16();
                item.X = row.GetProperty("x").GetUInt16();
                item.Y = row.GetProperty("y").GetUInt16();
                item.Z = 0;
                item.Layer = Layer.Invalid;
                refresh.Add(parent);
            }
            foreach (uint serial in refresh) UIManager.GetGump<ContainerGump>(serial)?.RequestUpdateContents();
            UIManager.GetGump<PaperDollGump>(world.Player.Serial)?.RequestUpdateContents();
        }
        public static bool IsRecordedContent(World world, uint serial)
        {
            return Active && _owned.TryGetValue(serial, out var owned) && world.Items.TryGetValue(serial, out var actual) && ReferenceEquals(owned, actual) && !actual.IsDestroyed;
        }
        public static void OpenPaperdoll(World world)
        {
            if (!Active || world.Player == null) return;
            var mobile = world.Player;
            var gump = UIManager.GetGump<PaperDollGump>(mobile.Serial);
            if (gump == null)
            {
                if (string.IsNullOrEmpty(mobile.Title)) mobile.Title = mobile.Name ?? "";
                if (!UIManager.GetGumpCachePosition(mobile.Serial, out Point location)) location = new Point(100,100);
                gump = new PaperDollGump(world, mobile, false) { Location = location };
                UIManager.Add(gump);
            }
            gump.RequestUpdateContents();
            gump.IsMinimized = false;
            gump.SetInScreen();
            gump.BringOnTop();
            Console.WriteLine("RPV native paperdoll opened (read-only)");
        }
        public static void OpenBackpack(World world)
        {
            if (!Active || world.Player == null) return;
            var item = world.Player.FindItemByLayer(Layer.Backpack);
            if (item != null) OpenContainer(world, item.Serial);
        }
        // Intercept only local inventory/paperdoll actions. Unrelated client UI
        // interactions retain their pre-existing offline behavior and network guard.
        public static bool TryDoubleClick(World world, uint serial)
        {
            if (!Active || world.Player == null) return false;
            if ((serial & 0x7FFFFFFFu) == world.Player.Serial) { OpenPaperdoll(world); return true; }
            var backpack = world.Player.FindItemByLayer(Layer.Backpack);
            if ((backpack != null && serial == backpack.Serial) || IsRecordedContent(world, serial))
            {
                OpenContainer(world, serial);
                return true;
            }
            return false;
        }
        private static void OpenContainer(World world, uint serial, bool notify = true)
        {
            if (_states == null || !world.Items.TryGetValue(serial, out var item) || item.IsDestroyed) return;
            var root = _current.GetProperty("backpack");
            if (root.ValueKind == JsonValueKind.Null) return;
            bool backpack = Id(root) == serial;
            // 0xE76 is the standard bag art (gump 0x3D); the backpack's 0x3C is recorded.
            if (!backpack && (!_owned.TryGetValue(serial, out var owned) || !ReferenceEquals(item, owned) || item.Graphic != 0x0E76)) return;
            ushort graphic = backpack ? (ushort)0x003C : (ushort)0x003D;
            if (backpack && _current.GetProperty("gump_id").ValueKind == JsonValueKind.Number) graphic = _current.GetProperty("gump_id").GetUInt16();
            var gump = UIManager.GetGump<ContainerGump>(serial);
            if (gump == null)
            {
                world.ContainerManager.CalculateContainerPosition(serial, graphic);
                gump = new ContainerGump(world, serial, graphic, false) { X = world.ContainerManager.X, Y = world.ContainerManager.Y, InvalidateContents = true };
                item.Opened = true;
                UIManager.Add(gump);
            }
            gump.RequestUpdateContents();
            gump.IsMinimized = false;
            gump.SetInScreen();
            gump.BringOnTop();
            bool observed = _current.GetProperty("observed_containers").EnumerateArray().Any(e => e.GetUInt32() == serial);
            if (notify && !observed) GameActions.Print(world, "[Replay] Contents not yet observed in the recording.");
            Console.WriteLine($"RPV native container opened {serial:X8}; contents observed={observed}");
        }
    }
}
