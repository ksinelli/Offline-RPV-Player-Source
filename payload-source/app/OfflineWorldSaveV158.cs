// Read-only replay presentation. Never instantiate server buttons or clickable HTML.
using System;
using System.Text.Json;
using ClassicUO.Game.UI.Gumps;
using ClassicUO.Game.UI.Controls;
using ClassicUO.Game.Managers;
using ClassicUO.Game.Data;
using ClassicUO.Assets;
using ClassicUO.Utility;
namespace ClassicUO.Game.OfflineReplay
{
    internal sealed class OfflineWorldSaveV158 : Gump
    {
        private readonly uint _recordedId;
        internal static void Reset()
        {
            UIManager.GetGump<OfflineWorldSaveV158>()?.Dispose();
        }
        internal static void Apply(World world, JsonElement delta)
        {
            if (!OfflineReplayMode.Enabled || !delta.TryGetProperty("world_save_v158", out var data)) return;
            try
            {
                uint id = data.GetProperty("id").GetUInt32();
                var current = UIManager.GetGump<OfflineWorldSaveV158>();
                if (data.GetProperty("action").GetString() == "close")
                { if (current != null && current._recordedId == id) current.Dispose(); return; }
                current?.Dispose();
                var gump = new OfflineWorldSaveV158(world, data, id);
                UIManager.Add(gump); gump.SetInScreen(); gump.BringOnTop();
            }
            catch (Exception ex) { Console.WriteLine("Offline world-save gump withheld: " + ex.Message); }
        }
        private OfflineWorldSaveV158(World world, JsonElement data, uint id) : base(world, 0, 0)
        {
            _recordedId = id;
            CanMove = true; CanCloseWithRightClick = false; AcceptMouseInput = true;
            var rows = data.GetProperty("controls");
            if (rows.GetArrayLength() > 100) throw new InvalidOperationException("Too many controls");
            int left = 1800, top = 1800, right = 0, bottom = 0;
            foreach (var r in rows.EnumerateArray())
            {
                int x = r.GetProperty("x").GetInt32(), y = r.GetProperty("y").GetInt32();
                int w = r.GetProperty("w").GetInt32(), h = r.GetProperty("h").GetInt32();
                if (x < 0 || x > 1800 || y < 0 || y > 1800 || w <= 0 || w > 1600 || h <= 0 || h > 1600) throw new InvalidOperationException("Invalid control bounds");
                left = Math.Min(left, x); top = Math.Min(top, y); right = Math.Max(right, x + w); bottom = Math.Max(bottom, y + h);
            }
            Width = right - left; Height = bottom - top; WantUpdateSize = false;
            X = checked((int)data.GetProperty("x").GetUInt32()) + left; Y = checked((int)data.GetProperty("y").GetUInt32()) + top;
            foreach (var r in rows.EnumerateArray())
            {
                int x = r.GetProperty("x").GetInt32() - left, y = r.GetProperty("y").GetInt32() - top;
                int w = r.GetProperty("w").GetInt32(), h = r.GetProperty("h").GetInt32();
                switch (r.GetProperty("kind").GetString())
                {
                    case "panel": Add(new ResizePic(r.GetProperty("art").GetUInt16()) { X = x, Y = y, Width = w, Height = h, AcceptMouseInput = false }); break;
                    case "art": Add(new GumpPic(x, y, r.GetProperty("art").GetUInt16(), 0) { AcceptMouseInput = false }); break;
                    case "text":
                        var label = new Label(r.GetProperty("text").GetString() ?? "", true, r.GetProperty("hue").GetUInt16(), w, font: 1) { X = x, Y = y, AcceptMouseInput = false };
                        Add(label); break;
                }
            }
        }
    }
}
