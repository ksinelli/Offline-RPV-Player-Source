// Offline presentation only; never mutate world entities or collision data.
using System;
using System.Collections.Generic;
using System.Text.Json;
namespace ClassicUO.Game.OfflineReplay
{
    internal static class OfflineVisibilityV146
    {
        private static readonly HashSet<uint> Hidden = new HashSet<uint>();
        internal static void Reset() => Hidden.Clear();
        internal static bool Suppress(uint serial) => OfflineReplayMode.Enabled && Hidden.Contains(serial);
        internal static void Apply(JsonElement delta, uint player)
        {
            if (!OfflineReplayMode.Enabled || !delta.TryGetProperty("visibility_v146", out var changes)) return;
            foreach (var entry in changes.GetProperty("show").EnumerateArray()) Hidden.Remove(entry.GetUInt32());
            foreach (var entry in changes.GetProperty("hide").EnumerateArray())
            {
                uint serial = entry.GetUInt32();
                if (serial == player) throw new System.IO.InvalidDataException("Cannot hide recording character");
                Hidden.Add(serial);
            }
        }
    }
}
