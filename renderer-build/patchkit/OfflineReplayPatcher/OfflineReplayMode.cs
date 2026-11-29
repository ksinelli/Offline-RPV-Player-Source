// Offline RPV Player v0.59, source-only integration candidate.
// SPDX-License-Identifier: BSD-2-Clause
using System;
using System.IO;

namespace ClassicUO.Game.OfflineReplay
{
    /// <summary>
    /// Explicitly selected, local-only replay mode. The main game controller
    /// skips live-socket initialization and the normal login scene in this mode.
    /// This is a prototype and is NOT a complete audit of all possible send paths.
    /// </summary>
    internal static class OfflineReplayMode
    {
        public static bool Enabled =>
            string.Equals(Environment.GetEnvironmentVariable("CUO_RPV_OFFLINE"), "1", StringComparison.Ordinal);

        public static string BootstrapPath
        {
            get
            {
                if (!Enabled)
                    throw new InvalidOperationException("Offline replay mode is not enabled");
                string? path = Environment.GetEnvironmentVariable("CUO_RPV_BOOTSTRAP");
                if (string.IsNullOrWhiteSpace(path) || !File.Exists(path))
                    throw new FileNotFoundException("A validated offline RPV bootstrap JSON is required", path);
                return Path.GetFullPath(path);
            }
        }
    }
}
