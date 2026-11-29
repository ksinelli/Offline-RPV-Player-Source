// Recording-scoped appearance policy based on explicit name packets and player testimony.
// Does not alter packet-world state, flags, item lifetime or collision.
using System;
namespace ClassicUO.Game.OfflineReplay
{
    internal static class OfflineCtfVisibilityV109
    {
        private static readonly string ClipHash = Environment.GetEnvironmentVariable("CUO_RPV_CLIP_SHA256") ?? "";
        private static readonly bool ShowCollectors = Environment.GetEnvironmentVariable("CUO_RPV_SHOW_GARBAGE_COLLECTORS") == "1";
        private static readonly bool KnownClip =
            string.Equals(ClipHash, "55233a7048b36b3eb87c3b2a1a4b9084e3c2c3e49b932b83cbb0a20b632c1371", StringComparison.OrdinalIgnoreCase) ||
            string.Equals(ClipHash, "cab675ed22cba1dcc5691daf8b6e0fe3149335d00ab6f0263a316e91e91e02fd", StringComparison.OrdinalIgnoreCase);
        public static bool Suppress(uint serial, ushort graphic) =>
            OfflineReplayMode.Enabled && KnownClip && !ShowCollectors && graphic == 777 &&
            (serial == 38675 || serial == 38689 || serial == 38697 || serial == 38703);
    }
}
