// Source-only offline native inventory adapter. No network or synthetic item data.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text.Json;
using ClassicUO.Game.Data;
using ClassicUO.Assets;
using ClassicUO.Utility;
using ClassicUO.Game.UI.Controls;
using ClassicUO.Input;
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
        private const string PinkClipHash = "84a89351229daaad59d3d1ea8cf2139c369efa5482dd5bc400cce99666236667";
        private const string PinkTrackHash = "056a0ede31132960225b6870c30c1d96f49c491b86cf342377d6a88e0734ba11";
        private static bool Pink => Environment.GetEnvironmentVariable("CUO_RPV_CLIP_SHA256") == PinkClipHash;
        private static bool Generic => Environment.GetEnvironmentVariable("CUO_RPV_GENERIC") == "1";
        private static int PacketCount => Generic ? int.Parse(Environment.GetEnvironmentVariable("CUO_RPV_PACKET_COUNT") ?? "-1", System.Globalization.CultureInfo.InvariantCulture) : Pink ? 24993 : 46109;
        private static string ExpectedHash => Generic ? Environment.GetEnvironmentVariable("CUO_RPV_INVENTORY_SHA256") : Pink ? PinkTrackHash : TrackHash;
        private static readonly Dictionary<uint, (Item Item, ushort Art, string Text)> Labels = new();
        private static readonly HashSet<uint> OpenRemote = new();
        private static ItemClickLabel _clickLabel;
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
        public static bool Active => OfflineReplayMode.Enabled && (Generic || Pink || Environment.GetEnvironmentVariable("CUO_RPV_CLIP_SHA256") == ClipHash) && Environment.GetEnvironmentVariable("CUO_RPV_INVENTORY") != null;
        private static uint Id(JsonElement e) => e.GetProperty("serial").GetUInt32();
        private static uint Parent(JsonElement e) => e.GetProperty("parent").GetUInt32();
        // Game thread only. Bootstrap reset destroys prior world objects; do not retain references.
        public static void Reset(World world)
        {
            if (!Active) return;
            if (_states == null)
            {
                byte[] bytes = File.ReadAllBytes(Environment.GetEnvironmentVariable("CUO_RPV_INVENTORY"));
                if (bytes.Length > 8 * 1024 * 1024 || !string.Equals(Convert.ToHexString(SHA256.HashData(bytes)), ExpectedHash, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("Inventory track digest mismatch");
                using var doc = JsonDocument.Parse(bytes);
                var root = doc.RootElement;
                if (root.GetProperty("schema").GetString() != "offline-rpv-inventory/1" || root.GetProperty("player").GetUInt32() != world.Player.Serial || root.GetProperty("packet_count").GetInt32() != PacketCount)
                    throw new InvalidDataException("Inventory track identity mismatch");
                if (Generic && (!string.Equals(root.GetProperty("recording_sha256").GetString(), Environment.GetEnvironmentVariable("CUO_RPV_RECORDING_SHA256"), StringComparison.OrdinalIgnoreCase) || PacketCount < 0))
                    throw new InvalidDataException("Inventory recording identity mismatch");
                _states = root.GetProperty("states").EnumerateArray().Select(e => e.Clone()).ToArray();
                int last = -1;
                foreach (var row in _states)
                {
                    int cursor = row.GetProperty("cursor").GetInt32();
                    if (cursor <= last || cursor > PacketCount) throw new InvalidDataException("Inventory cursor order");
                    last = cursor;
                }
                if (_states.Length == 0 || _states[0].GetProperty("cursor").GetInt32() != 0) throw new InvalidDataException("Missing inventory bootstrap");
            }
            _clickLabel?.Dispose();
            _clickLabel = null;
            Labels.Clear();
            foreach (uint serial in OpenRemote) UIManager.GetGump<PaperDollGump>(serial)?.Dispose();
            OpenRemote.Clear();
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
                Labels.Remove(s);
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
            if (world.Player != null) TryPaperdoll(world, world.Player.Serial);
        }
        public static bool TryPaperdoll(World world, uint serial)
        {
            if (!Active || world.Player == null) return false;
            serial &= 0x7FFFFFFFu;
            var mobile = serial == world.Player.Serial ? world.Player : world.Mobiles.Get(serial);
            if (mobile == null || mobile.IsDestroyed || OfflineVisibilityV146.Suppress(serial)) return false;
            if (serial != world.Player.Serial && !mobile.IsHuman) return false;
            if (serial != world.Player.Serial) OpenRemote.Add(serial);
            var gump = UIManager.GetGump<PaperDollGump>(mobile.Serial);
            if (gump == null)
            {
                if (string.IsNullOrEmpty(mobile.Title)) mobile.Title = mobile.Name ?? "";
                if (!UIManager.GetGumpCachePosition(mobile.Serial, out Point location)) location = new Point(100,100);
                gump = new PaperDollGump(world, mobile.Serial, false) { Location = location };
                UIManager.Add(gump);
            }
            gump.RequestUpdateContents();
            gump.IsMinimized = false;
            gump.SetInScreen();
            gump.BringOnTop();
            Console.WriteLine($"RPV native paperdoll opened {serial:X8} (read-only)");
            return true;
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
            if (TryPaperdoll(world, serial)) return true;
            var backpack = world.Player.FindItemByLayer(Layer.Backpack);
            if ((backpack != null && serial == backpack.Serial) || IsRecordedContent(world, serial))
            {
                OpenContainer(world, serial);
                return true;
            }
            return false;
        }
        // Label provenance is restricted to the same live item object, graphic and replay prefix.
        public static void Observe(World world, JsonElement delta)
        {
            if (!Active) return;
            foreach (var id in delta.GetProperty("items_remove").EnumerateArray()) Labels.Remove(id.GetUInt32());
            foreach (var row in delta.GetProperty("items_upsert").EnumerateArray())
            {
                uint serial = Id(row);
                if (Labels.TryGetValue(serial, out var old) && (!world.Items.TryGetValue(serial, out var item) || item.IsDestroyed || !ReferenceEquals(item, old.Item) || item.Graphic != old.Art)) Labels.Remove(serial);
            }
            if (delta.TryGetProperty("recorded_message", out var m) && m.GetProperty("type").GetByte() == 6)
            {
                uint serial = m.GetProperty("serial").GetUInt32();
                if (world.Items.TryGetValue(serial, out var item) && !item.IsDestroyed && item.Graphic == m.GetProperty("graphic").GetUInt16())
                {
                    string text = null;
                    if (m.TryGetProperty("text", out var literal)) text = literal.GetString();
                    else if (m.TryGetProperty("cliloc", out var cliloc))
                    {
                        try
                        {
                            text = Client.Game.UO.FileManager.Clilocs.Translate(cliloc.GetInt32(), m.GetProperty("arguments").GetString());
                            string affix = m.GetProperty("affix").GetString() ?? "";
                            if (text != null) text = (m.GetProperty("affix_flags").GetByte() & 1) != 0 ? affix + text : text + affix;
                        }
                        catch (Exception ex) { Console.WriteLine("RPV item label unavailable: " + ex.Message); }
                    }
                    if (!string.IsNullOrWhiteSpace(text)) Labels[serial] = (item, item.Graphic, text);
                }
            }
            foreach (uint serial in OpenRemote.ToArray())
            {
                var gump = UIManager.GetGump<PaperDollGump>(serial);
                if (gump == null || gump.IsDisposed) { OpenRemote.Remove(serial); continue; }
                var mobile = world.Mobiles.Get(serial);
                if (mobile == null || mobile.IsDestroyed || OfflineVisibilityV146.Suppress(serial))
                { gump.Dispose(); OpenRemote.Remove(serial); continue; }
                if (delta.GetProperty("items_upsert").GetArrayLength() != 0 || delta.GetProperty("items_remove").GetArrayLength() != 0 || delta.TryGetProperty("recorded_status", out _)) gump.RequestUpdateContents();
            }
        }
        public static bool TryDescribe(World world, uint serial, Gump owner = null)
        {
            if (!Active || !world.Items.TryGetValue(serial, out var item) || item.IsDestroyed) return false;
            // A plain corpse has no meaningful jewelry/armor-like item stats.
            // Consume accidental delayed single-clicks silently, without a
            // [Replay] corpse message or a network property request.
            if (item.IsCorpse || item.Graphic == 0x2006) return true;
            string text;
            if (Labels.TryGetValue(serial, out var label) && ReferenceEquals(label.Item, item) && label.Art == item.Graphic)
                text = "[Recorded] " + label.Text;
            else
            {
                string name = item.ItemData.Name;
                if (string.IsNullOrWhiteSpace(name)) name = $"Item 0x{item.Graphic:X4}";
                text = $"[Replay] {name} (base artwork; specific properties not recorded)";
            }
            Console.WriteLine($"RPV item inspection {serial:X8}: {text}");
            if (owner != null && !owner.IsDisposed)
            {
                _clickLabel?.Dispose();
                _clickLabel = new ItemClickLabel(world, owner, item, text, Mouse.Position);
                UIManager.Add(_clickLabel);
                _clickLabel.BringOnTop();
            }
            else GameActions.Print(world, text);
            return true;
        }
        // A screen-space, noninteractive label follows the parent window, not the
        // equipment graphic (which can be replaced during paperdoll refresh).
        // A real-time deadline lets inspection work while playback is paused.
        private sealed class ItemClickLabel : Gump
        {
            private readonly Gump _owner;
            private readonly Item _item;
            private readonly uint _container;
            private readonly ushort _art;
            private readonly Point _offset;
            private readonly long _deadline;
            public ItemClickLabel(World world, Gump owner, Item item, string text, Point click)
                : base(world, 0, 0)
            {
                _owner = owner;
                _item = item;
                _container = item.Container;
                _art = item.Graphic;
                _offset = new Point(click.X - owner.X + 10, click.Y - owner.Y + 14);
                _deadline = Environment.TickCount64 + 5000;
                AcceptMouseInput = false;
                AcceptKeyboardInput = false;
                CanMove = false;
                CanCloseWithRightClick = false;
                var label = new Label(text, true, 0x0035, 250, font: 1, style: FontStyle.BlackBorder);
                label.AcceptMouseInput = false;
                Add(label);
                Width = label.Width;
                Height = label.Height;
                WantUpdateSize = false;
                PositionLabel();
            }
            private void PositionLabel()
            {
                var bounds = Client.Game.ClientBounds;
                X = Math.Clamp(_owner.X + _offset.X, 0, Math.Max(0, bounds.Width - Width));
                Y = Math.Clamp(_owner.Y + _offset.Y, 0, Math.Max(0, bounds.Height - Height));
            }
            public override void Update()
            {
                if (IsDisposed) return;
                if (!Active || _owner.IsDisposed || !_owner.IsVisible ||
                    Environment.TickCount64 >= _deadline ||
                    !World.Items.TryGetValue(_item.Serial, out var actual) ||
                    !ReferenceEquals(actual, _item) || actual.IsDestroyed ||
                    actual.Container != _container || actual.Graphic != _art)
                {
                    Dispose();
                    return;
                }
                PositionLabel();
                base.Update();
            }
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
