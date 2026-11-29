// Preserve the archived protocol's flag semantics independently of installed asset version.
using System;
using ClassicUO.Game.Data;
namespace ClassicUO.Game.OfflineReplay
{
    internal static class OfflineLegacyStatusV116
    {
        private static bool Ctf => OfflineReplayMode.Enabled && string.Equals(Environment.GetEnvironmentVariable("CUO_RPV_CLIP_SHA256"), "55233a7048b36b3eb87c3b2a1a4b9084e3c2c3e49b932b83cbb0a20b632c1371", StringComparison.OrdinalIgnoreCase);
        public static bool Active => Ctf || (OfflineReplayMode.Enabled && Environment.GetEnvironmentVariable("CUO_RPV_GENERIC") == "1" && Environment.GetEnvironmentVariable("CUO_RPV_LEGACY_POISON") == "1");
        public static NotorietyFlag Notoriety(uint serial, NotorietyFlag raw)
        {
            if (!Ctf || ((byte)raw != 0 && (byte)raw != 3 && (byte)raw != 4)) return raw;
            return serial switch
            {
                81433 or 96540 or 168178 or 215390 or 225282 or 253100 or 270026 or 523245 => (NotorietyFlag)2,
                23359 or 61374 or 69895 or 91389 or 181652 or 193694 or 218563 or 295726 => (NotorietyFlag)5,
                _ => raw
            };
        }
    }
}
