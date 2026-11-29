// SPDX-License-Identifier: BSD-2-Clause
// Experimental, separately built native-packet playback. Not the production player.
using System;
using System.Buffers.Binary;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text.Json;
using ClassicUO.Network;
using ClassicUO.Game.GameObjects;
using ClassicUO.Game.Data;

namespace ClassicUO.Game.OfflineReplay
{
    /// <summary>
    /// Applies the actual Razor-recorded server packets, in their original order,
    /// via ClassicUO's existing PacketHandlers rather than our normalized scene deltas.
    /// The initial Razor SaveState is still temporarily bootstrapped by our old importer.
    /// No sockets are opened by this adapter.
    /// </summary>
    internal sealed class OfflineNativePacketsV164
    {
        public static bool Enabled => Environment.GetEnvironmentVariable("CUO_RPV_NATIVE_PACKET_EXPERIMENT") == "1";
        private readonly World _world;
        private readonly OfflineBootstrapWorldImporter _importer;
        private readonly Record[] _records;
        private readonly Dictionary<byte, int> _unhandled = new();
        private readonly Dictionary<byte, int> _handledByType = new();
        private int _next = -1, _handled, _ignored;
        private int _lastSummaryIndex = -1;
        private int _offlineLocalDirections;
        internal static long ReplayTextCutoffMs = -1; // -1 outside seek reconstruction
        private int _seekSpeechSkipped;

        private readonly struct Record
        {
            public readonly long Time;
            public readonly int Offset;
            public readonly byte[] Packet;
            public Record(long time, int offset, byte[] packet) { Time = time; Offset = offset; Packet = packet; }
        }

        private static ulong U64(byte[] bytes, int start) => BinaryPrimitives.ReadUInt64LittleEndian(bytes.AsSpan(start, 8));
        private static uint U32(byte[] bytes, int start) => BinaryPrimitives.ReadUInt32LittleEndian(bytes.AsSpan(start, 4));
        private static string Hex(byte[] bytes) => Convert.ToHexString(bytes).ToLowerInvariant();

        // Audit only. Never add/remove equipment based on this count.
        private int PlayerEquipmentCount()
        {
            if (_world.Player == null || _world.Player.IsDestroyed) return -1;
            int count = 0;
            for (int layer = 1; layer <= 25; layer++)
                if (_world.Player.FindItemByLayer((Layer)layer) != null) count++;
            return count;
        }

        public OfflineNativePacketsV164(World world, OfflineBootstrapWorldImporter importer, string tapePath, string bootstrapPath)
        {
            _world = world ?? throw new ArgumentNullException(nameof(world));
            _importer = importer ?? throw new ArgumentNullException(nameof(importer));
            // Payloads are generated locally from a checksum-verified RPV. No network URLs.
            var bytes = File.ReadAllBytes(tapePath);
            if (bytes.Length < 120 || bytes.Length > 512 * 1024 * 1024 ||
                bytes[0] != (byte)'R' || bytes[1] != (byte)'P' || bytes[2] != (byte)'N' || bytes[3] != (byte)'1')
                throw new InvalidDataException("Invalid native RPN1 packet tape");
            if (U32(bytes, 4) != 1) throw new InvalidDataException("Unsupported RPN1 tape version");
            ulong duration = U64(bytes, 8), count = U64(bytes, 16);
            if (duration > long.MaxValue || count > 2_000_000) throw new InvalidDataException("RPN1 timeline exceeds safety bounds");
            string sourceHash = Hex(bytes.AsSpan(24, 32).ToArray());
            using (var snapshot = JsonDocument.Parse(File.ReadAllBytes(bootstrapPath)))
            {
                string expected = snapshot.RootElement.GetProperty("recording_sha256").GetString() ?? "";
                if (!sourceHash.Equals(expected, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("Raw native tape does not match prepared RPV bootstrap");
            }
            if (!SHA256.HashData(bytes.AsSpan(120)).SequenceEqual(bytes.AsSpan(88, 32).ToArray()))
                throw new InvalidDataException("Native RPN1 packet payload integrity failure");
            _records = new Record[(int)count];
            int at = 120; long previous = -1;
            for (int i = 0; i < _records.Length; i++)
            {
                if (bytes.Length - at < 14) throw new InvalidDataException($"Truncated RPN1 record #{i}");
                ulong timestamp = U64(bytes, at);
                uint length = U32(bytes, at + 8);
                int offset = bytes[at + 12], reserved = bytes[at + 13];
                at += 14;
                if (timestamp > duration || timestamp > long.MaxValue || timestamp < (ulong)Math.Max(0, previous)
                    || length < 1 || length > 65535 || offset != 1 && offset != 3 || reserved != 0
                    || length > (ulong)(bytes.Length - at))
                    throw new InvalidDataException($"Invalid RPN1 record #{i}");
                byte[] packet = bytes.AsSpan(at, (int)length).ToArray();
                if (offset == 3 && (packet.Length < 3 || ((packet[1] << 8) | packet[2]) != packet.Length))
                    throw new InvalidDataException($"Invalid variable-length packet #{i}");
                _records[i] = new Record((long)timestamp, offset, packet);
                previous = (long)timestamp; at += (int)length;
            }
            if (at != bytes.Length) throw new InvalidDataException("Trailing RPN1 bytes");
            Console.WriteLine($"RPV NATIVE v164: validated {_records.Length:N0} ORIGINAL recorded packets; SHA256 {sourceHash}; separate experimental renderer");
        }

        public void Reset()
        {
            // Called after the offline initial-world bootstrap has been reloaded.
            // A native handler may also have global caches. We will audit/reset
            // those explicitly before advertising seek equivalence.
            _next = -1; _handled = _ignored = _offlineLocalDirections = 0;
            _handledByType.Clear(); _unhandled.Clear(); _lastSummaryIndex = -1;
            _seekSpeechSkipped = 0;
            Console.WriteLine("RPV NATIVE v164: rewind; replay state rebuilt from original snapshot");
        }

        public void Apply(JsonElement delta)
        {
            int index = delta.GetProperty("index").GetInt32();
            long time = delta.GetProperty("time_ms").GetInt64();
            int id = delta.GetProperty("packet_id").GetInt32();
            if (index < 0 || index >= _records.Length)
                throw new InvalidDataException($"Native packet index out of bounds: {index}");
            if (_next < 0)
            {
                // The first few zero-time packets may already be represented in
                // the initial world snapshot; the prepared clip supplies the index.
                if (index > 0 && _records[index - 1].Time != 0)
                    throw new InvalidDataException("Nonzero native replay start index without a zero-time snapshot");
                _next = index;
            }
            if (index != _next) throw new InvalidDataException($"Native packet cursor {index}, expected {_next}");
            if (!_world.InGame)
                throw new InvalidOperationException("Offline world is not marked InGame. Many native packet handlers would ignore incoming updates; refusing misleading comparison.");
            var record = _records[index];
            if (time != record.Time || id != record.Packet[0])
                throw new InvalidDataException($"Native/normalized packet identity mismatch at {index}: {time}/{id:X2} vs {record.Time}/{record.Packet[0]:X2}");
            // A seek reconstructs the world from packet zero; do not paint all
            // historical overhead messages into a single real-time frame.
            // Only presentation-only speech is suppressed, never world mutations.
            if (ReplayTextCutoffMs >= 0 && time < ReplayTextCutoffMs &&
                (record.Packet[0] == 0x1C || record.Packet[0] == 0xAE ||
                 record.Packet[0] == 0xC1 || record.Packet[0] == 0xCC))
            {
                _seekSpeechSkipped++;
                _next++;
                return;
            }
            // Strict single-threaded dispatch on the ClassicUO game thread.
            // The recorded packet is NOT modified or interpreted by this layer.
            int beforeEquipment = record.Packet[0] == 0x78 ? PlayerEquipmentCount() : -1;
            try
            {
                // A live client's 0x97 handler enters Walk(), which expects
                // client prediction and server ACKs absent in this RPV.
                // Route it through the native offline adapter, not that queue.
                // Keep all original packet bytes, indexes and timestamps intact.
                if (record.Packet[0] == 0x97)
                {
                    _importer.ReplayRecordedLocalDirectionV166(delta);
                    _offlineLocalDirections++;
                }
                else if (PacketHandlers.Handler.ReplayOfflineRecordedPacketV164(_world, record.Packet, record.Offset))
                {
                    _handled++;
                    _handledByType.TryGetValue(record.Packet[0], out int n);
                    _handledByType[record.Packet[0]] = n + 1;
                }
                else
                {
                    _ignored++;
                    _unhandled.TryGetValue(record.Packet[0], out int n);
                    _unhandled[record.Packet[0]] = n + 1;
                    if (n == 0) Console.WriteLine($"RPV NATIVE v164: packet 0x{record.Packet[0]:X2} has no native handler or is blocked for offline safety; no replacement events synthesized");
                }
            }
            catch (Exception ex)
            {
                throw new InvalidDataException($"Native ClassicUO packet 0x{record.Packet[0]:X2}, index {index}, {time} ms failed; stopping experiment (no silent fallback)", ex);
            }
            if (beforeEquipment >= 0)
            {
                int afterEquipment = PlayerEquipmentCount();
                // Record possible native 0x78 equipment losses for offline
                // diagnosis. A real packet could legitimately disrobe a player;
                // do not manufacture replacement equipment here.
                if (afterEquipment < beforeEquipment)
                    Console.WriteLine($"RPV v166 equipment audit: index={index}, time={time}ms, packet=0x78, player layers {beforeEquipment}->{afterEquipment}; recorded data not changed");
            }
            _next++;
            if (index % 10000 == 0 && index != _lastSummaryIndex)
            {
                _lastSummaryIndex = index;
                Console.WriteLine($"RPV NATIVE v167 at {time} ms: {_handled} native handlers, {_offlineLocalDirections} offline local direction commands, {_ignored} unhandled; index {index}; player XYZ {_world.Player.X},{_world.Player.Y},{_world.Player.Z}");
            }
        }
    }
}
