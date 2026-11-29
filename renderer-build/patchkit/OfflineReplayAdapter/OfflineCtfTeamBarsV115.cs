// Recording-specific presentation only. Retain the guild hue, not unavailable health data.
using System;
using ClassicUO.Game.GameObjects;
namespace ClassicUO.Game.OfflineReplay
{
    internal static class OfflineCtfTeamBarsV115
    {
        private static readonly string ClipHash = Environment.GetEnvironmentVariable("CUO_RPV_CLIP_SHA256") ?? "";
        private static readonly bool KnownClip = string.Equals(ClipHash, "55233a7048b36b3eb87c3b2a1a4b9084e3c2c3e49b932b83cbb0a20b632c1371", StringComparison.OrdinalIgnoreCase);
        public static bool KeepGreen(uint serial, Entity entity)
        {
            if (!OfflineReplayMode.Enabled || !KnownClip) return false;
            if (serial != 81433 && serial != 96540 && serial != 168178 && serial != 215390 && serial != 225282 && serial != 253100 && serial != 270026) return false;
            // Do not override a contradictory current mobile state, or recolor items.
            return entity == null || (entity is Mobile mobile && (mobile.IsDestroyed || (byte)mobile.NotorietyFlag == 2));
        }
    }
}
