// Opt-in development worker. Never enabled for ordinary playback.
// No desktop capture, network connection, interpolation or seek shortcuts.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text.Json;
using System.Runtime.InteropServices;
using System.Runtime.CompilerServices;
using UIntVector = System.Numerics.Vector<uint>;
using Microsoft.Xna.Framework;
using Microsoft.Xna.Framework.Graphics;

namespace ClassicUO.Game.OfflineReplay
{
    internal sealed class OfflineNativeExportV202 : IDisposable
    {
        // Nonzero fixed epoch avoids uint walking-delay underflow at time zero.
        public const uint EpochMs = 10000;
        private readonly long _start, _end, _count;
        private readonly int _fps;
        public readonly int Width, Height;
        private readonly string _manifest, _python, _encoder, _output, _ffmpeg, _cancel;
        private readonly IEnumerator<(long numerator, bool draw, long capture)> _steps;
        private long _previousTicks, _capture = -1, _written;
        private bool _pending, _complete, _disposed;
        private long _pendingSince;
        private long _lastPrerollReport = -1000;
        // Stopwatch measures wall time only; never feeds the replay clock.
        private readonly long _profileStart = Stopwatch.GetTimestamp();
        private long _updateStart, _drawStart, _updateTicks, _drawTicks, _readbackTicks,
            _copyTicks, _pipeTicks, _encoderStartTicks, _finalizeTicks;
        private long _updates, _draws, _prerollDraws;
        private static double Milliseconds(long ticks) => 1000.0 * ticks / Stopwatch.Frequency;
        private void FinishUpdateInterval(long now)
        {
            if (_updateStart == 0) return;
            _updateTicks += now - _updateStart;
            _updateStart = 0;
        }
        public void BeginComposition()
        {
            long now = Stopwatch.GetTimestamp();
            FinishUpdateInterval(now);
            _drawStart = now;
        }
        private void ReportProfile()
        {
            long now = Stopwatch.GetTimestamp();
            long total = now - _profileStart;
            long measured = _updateTicks + _drawTicks + _readbackTicks + _copyTicks + _pipeTicks + _encoderStartTicks + _finalizeTicks;
            // Explicit JSON writing works with trimmed/NativeAOT builds without reflection.
            using var buffer = new MemoryStream();
            using (var writer = new Utf8JsonWriter(buffer))
            {
                writer.WriteStartObject();
                writer.WriteNumber("schema", 1);
                writer.WriteNumber("width", Width);
                writer.WriteNumber("height", Height);
                writer.WriteNumber("fps", _fps);
                writer.WriteNumber("frames", _written);
                writer.WriteNumber("updates", _updates);
                writer.WriteNumber("draws", _draws);
                writer.WriteNumber("preroll_draws", _prerollDraws);
                writer.WriteNumber("worker_ms", Milliseconds(total));
                writer.WriteNumber("update_interval_ms", Milliseconds(_updateTicks));
                writer.WriteNumber("composition_cpu_ms", Milliseconds(_drawTicks));
                writer.WriteNumber("gpu_readback_ms", Milliseconds(_readbackTicks));
                writer.WriteNumber("rgba_copy_ms", Milliseconds(_copyTicks));
                writer.WriteString("pixel_path", _directPixels ? "direct-rgb0" : (_packedPixels ? "packed-vector" : "scalar-fallback"));
                writer.WriteNumber("pipe_write_ms", Milliseconds(_pipeTicks));
                writer.WriteNumber("encoder_start_ms", Milliseconds(_encoderStartTicks));
                writer.WriteNumber("encoder_finalize_ms", Milliseconds(_finalizeTicks));
                writer.WriteNumber("other_ms", Milliseconds(Math.Max(0L, total - measured)));
                writer.WriteEndObject();
                writer.Flush();
            }
            Console.WriteLine("RPV EXPORT204 PROFILE " + System.Text.Encoding.UTF8.GetString(buffer.ToArray()));
        }
        private Process _process;
        private Color[] _colors;
        private byte[] _rgba;
        private bool _packedPixels, _directPixels;
        public GameTime VirtualTime { get; private set; }
        public long TargetMs { get; private set; }
        public bool NeedsDraw => _pending;
        public bool Complete => _complete;

        private static string Required(string name)
        {
            string value = Environment.GetEnvironmentVariable(name);
            if (string.IsNullOrWhiteSpace(value)) throw new InvalidDataException("Missing " + name);
            return value;
        }
        public static OfflineNativeExportV202 TryCreate()
        {
            string manifest = Environment.GetEnvironmentVariable("CUO_RPV_EXPORT_MANIFEST");
            if (string.IsNullOrEmpty(manifest)) return null;
            if (!OfflineReplayMode.Enabled || !OfflineNativePacketsV164.Enabled ||
                Environment.GetEnvironmentVariable("CUO_RPV_DOCKED") == "1")
                throw new InvalidOperationException("Export requires an isolated offline native session without playback controls");
            return new OfflineNativeExportV202(manifest);
        }
        private OfflineNativeExportV202(string manifest)
        {
            _manifest = Path.GetFullPath(manifest);
            _python = Required("CUO_RPV_EXPORT_PYTHON");
            _encoder = Path.GetFullPath(Required("CUO_RPV_EXPORT_ENCODER"));
            _output = Path.GetFullPath(Required("CUO_RPV_EXPORT_OUTPUT"));
            _ffmpeg = Environment.GetEnvironmentVariable("CUO_RPV_EXPORT_FFMPEG") ?? "ffmpeg";
            _cancel = _manifest + ".cancel";
            using var document = JsonDocument.Parse(File.ReadAllBytes(_manifest));
            var root = document.RootElement;
            _start = root.GetProperty("start_ms").GetInt64();
            _end = root.GetProperty("end_ms").GetInt64();
            _fps = root.GetProperty("fps").GetInt32();
            Width = root.GetProperty("width").GetInt32();
            Height = root.GetProperty("height").GetInt32();
            string quality = root.GetProperty("quality").GetString();
            if (_start < 0 || _end <= _start || _end > 86400000 ||
                (_fps != 15 && _fps != 25 && _fps != 30 && _fps != 50 && _fps != 60) ||
                Width < 2 || Width > 4096 || Height < 2 || Height > 4096 ||
                (quality != "standard" && quality != "sharp" && quality != "extra-sharp" && quality != "full-color") ||
                !string.Equals(Path.GetExtension(_output), ".mp4", StringComparison.OrdinalIgnoreCase) ||
                File.Exists(_output) || File.Exists(_cancel))
                throw new InvalidDataException("Invalid export request or destination already exists");
            _count = checked(((_end - _start) * _fps + 999) / 1000);
            _steps = Steps().GetEnumerator();
        }
        // Both the update grid and the draw lattice begin at recording time zero
        // (or the first nonnegative phase instant). Draw during preroll too,
        // so partial exports with aligned sample phases have the same work history.
        private IEnumerable<(long numerator, bool draw, long capture)> Steps()
        {
            long first = _start * _fps;
            long last = first + (_count - 1) * 1000;
            long grid = 0, sample = first % 1000;
            while (sample <= last)
            {
                if (grid < sample) { yield return (grid, false, -1); grid += 4L * _fps; }
                else
                {
                    yield return (sample, true, sample < first ? -1 : (sample - first) / 1000);
                    if (grid == sample) grid += 4L * _fps;
                    sample += 1000;
                }
            }
        }
        public void ValidateClip(OfflineClipPlayerV62 clip)
        {
            if (clip == null || clip.StartMs != 0 || _end > clip.EndMs || clip.PositionMs != 0 || clip.IsSeeking)
                throw new InvalidDataException("Export requires the complete recording from its initial snapshot");
        }
        public bool TryStep()
        {
            FinishUpdateInterval(Stopwatch.GetTimestamp());
            if (File.Exists(_cancel)) throw new OperationCanceledException("RPV export cancelled");
            if (_complete) return false;
            if (_pending)
            {
                if (Environment.TickCount64 - _pendingSince > 15000)
                    throw new IOException("Native draw did not complete within 15 seconds");
                return false; // no world mutation until required draw has succeeded
            }
            if (!_steps.MoveNext()) throw new InvalidDataException("Export schedule ended prematurely");
            var step = _steps.Current;
            long ticks = checked(step.numerator * TimeSpan.TicksPerMillisecond / _fps);
            TargetMs = step.numerator / _fps;
            if (TargetMs < _start && TargetMs - _lastPrerollReport >= 1000)
            {
                _lastPrerollReport = TargetMs;
                Console.WriteLine($"RPV EXPORT203 PREROLL replay_ms={TargetMs}");
            }
            VirtualTime = new GameTime(TimeSpan.FromTicks(EpochMs * (long)TimeSpan.TicksPerMillisecond + ticks),
                TimeSpan.FromTicks(ticks - _previousTicks));
            _previousTicks = ticks;
            _pending = step.draw;
            _capture = step.capture;
            _pendingSince = Environment.TickCount64;
            ++_updates;
            _updateStart = Stopwatch.GetTimestamp();
            return true;
        }
        // Preserve the v205 byte stream exactly (RGBA with opaque alpha).
        // Use a packed vector path only after a runtime layout and parity check.
        private static void PackRgba(Color[] colors, byte[] rgba, bool packed)
        {
            if (packed)
            {
                var source = MemoryMarshal.Cast<Color, uint>(colors.AsSpan());
                var destination = MemoryMarshal.Cast<byte, uint>(rgba.AsSpan());
                var alpha = new UIntVector(0xFF000000u);
                int i = 0;
                for (; i <= source.Length - UIntVector.Count; i += UIntVector.Count)
                    (new UIntVector(source.Slice(i, UIntVector.Count)) | alpha).CopyTo(destination.Slice(i, UIntVector.Count));
                for (; i < source.Length; ++i) destination[i] = source[i] | 0xFF000000u;
                return;
            }
            for (int i = 0, j = 0; i < colors.Length; ++i)
            {
                Color c = colors[i];
                rgba[j++] = c.R; rgba[j++] = c.G; rgba[j++] = c.B; rgba[j++] = 255;
            }
        }
        private static bool VerifyDirectPixels()
        {
            if (!BitConverter.IsLittleEndian || RuntimeHelpers.IsReferenceOrContainsReferences<Color>()) return false;
            var probe = new Color[2 * UIntVector.Count + 3];
            for (int i = 0; i < probe.Length; ++i)
                probe[i] = new Color((byte)(17 + i), (byte)(53 + 3*i), (byte)(137 - i), (byte)(7*i));
            var bytes = MemoryMarshal.AsBytes(probe.AsSpan());
            if (bytes.Length != probe.Length * 4) return false;
            for (int i = 0; i < probe.Length; ++i)
            {
                Color c = probe[i];
                if (bytes[4*i] != c.R || bytes[4*i+1] != c.G || bytes[4*i+2] != c.B || bytes[4*i+3] != c.A)
                    return false;
            }
            return true;
        }
        private static bool VerifyPackedPixels()
        {
            if (!VerifyDirectPixels() || !System.Numerics.Vector.IsHardwareAccelerated) return false;
            var probe = new Color[2 * UIntVector.Count + 3];
            for (int i = 0; i < probe.Length; ++i)
                probe[i] = new Color((byte)(17 + i), (byte)(53 + 3*i), (byte)(137 - i), (byte)(7*i));
            var bytes = MemoryMarshal.AsBytes(probe.AsSpan());
            var expected = new byte[bytes.Length];
            var actual = new byte[bytes.Length];
            PackRgba(probe, expected, false);
            PackRgba(probe, actual, true);
            return expected.AsSpan().SequenceEqual(actual);
        }
        private void StartEncoder()
        {
            // RGB0 explicitly discards the fourth byte. The encoder has no alpha output.
            // Readback stays on the already validated Color[] path; only the extra copy is removed.
            _directPixels = Environment.GetEnvironmentVariable("CUO_RPV_EXPORT_FORCE_COPY") != "1" && VerifyDirectPixels();
            _packedPixels = !_directPixels && VerifyPackedPixels();
            var info = new ProcessStartInfo(_python) { UseShellExecute = false, RedirectStandardInput = true, CreateNoWindow = true, StandardInputEncoding = new System.Text.UTF8Encoding(false) };
            foreach (string arg in new[] { "-u", _encoder, _manifest, _output, "--ffmpeg", _ffmpeg, "--input-format", _directPixels ? "rgb0" : "rgba" }) info.ArgumentList.Add(arg);
            _process = Process.Start(info) ?? throw new IOException("Could not start MP4 encoder");
            _colors = new Color[checked(Width * Height)];
            if (!_directPixels) _rgba = new byte[checked(_colors.Length * 4)];
            Console.WriteLine("RPV EXPORT207 pixel_path=" + (_directPixels ? "direct-rgb0" : (_packedPixels ? "packed-vector" : "scalar-fallback")));
        }
        // Invoked after the final client composition, before the backbuffer is presented.
        public void AcceptDraw(GraphicsDevice device)
        {
            if (!_pending || _complete) throw new InvalidOperationException("Unscheduled native draw");
            long now = Stopwatch.GetTimestamp();
            if (_drawStart == 0) throw new InvalidOperationException("Missing composition timing start");
            _drawTicks += now - _drawStart;
            _drawStart = 0;
            ++_draws;
            if (_capture < 0) ++_prerollDraws;
            var pp = device.PresentationParameters;
            if (pp.BackBufferWidth != Width || pp.BackBufferHeight != Height || pp.BackBufferFormat != SurfaceFormat.Color)
                throw new InvalidDataException("Backbuffer size/format changed; refusing distorted export");
            if (_capture >= 0)
            {
                if (_capture != _written) throw new InvalidDataException("Nonsequential export frame");
                if (_process == null)
                {
                    long started = Stopwatch.GetTimestamp();
                    StartEncoder();
                    _encoderStartTicks += Stopwatch.GetTimestamp() - started;
                }
                if (_process.HasExited) throw new IOException("MP4 encoder terminated early");
                long stage = Stopwatch.GetTimestamp();
                device.GetBackBufferData(_colors); // same typed readback as ClassicUO's screenshots
                _readbackTicks += Stopwatch.GetTimestamp() - stage;
                stage = Stopwatch.GetTimestamp();
                // No alpha normalization or second frame allocation on the direct path.
                if (!_directPixels) PackRgba(_colors, _rgba, _packedPixels);
                _copyTicks += Stopwatch.GetTimestamp() - stage;
                stage = Stopwatch.GetTimestamp();
                if (_directPixels)
                    _process.StandardInput.BaseStream.Write(MemoryMarshal.AsBytes(_colors.AsSpan()));
                else
                    _process.StandardInput.BaseStream.Write(_rgba, 0, _rgba.Length);
                _pipeTicks += Stopwatch.GetTimestamp() - stage;
                ++_written;
                if (_written == 1 || _written % _fps == 0 || _written == _count)
                    Console.WriteLine($"RPV EXPORT202 frames={_written}/{_count} replay_ms={TargetMs}");
            }
            _pending = false;
            if (_written == _count)
            {
                long finalizeStart = Stopwatch.GetTimestamp();
                _process.StandardInput.Close();
                if (!_process.WaitForExit(120000) || _process.ExitCode != 0 || !File.Exists(_output))
                    throw new IOException("MP4 encoder failed to finalize");
                _finalizeTicks += Stopwatch.GetTimestamp() - finalizeStart;
                _complete = true;
                // Optional diagnostics must never turn a verified video into a failed export.
                try { ReportProfile(); }
                catch (Exception error)
                {
                    Console.WriteLine("RPV EXPORT204 PROFILE FAILED " + error.GetType().Name + ": " + error.Message);
                }
                Console.WriteLine($"RPV EXPORT202 COMPLETE frames={_written} file={_output}");
            }
        }
        public void Dispose()
        {
            if (_disposed) return;
            _disposed = true;
            _steps.Dispose();
            if (_process != null)
            {
                try { _process.StandardInput.Close(); } catch (IOException) { } catch (InvalidOperationException) { }
                try
                {
                    // EOF lets the Python encoder remove an incomplete output.
                    if (!_process.WaitForExit(5000)) { _process.Kill(entireProcessTree: true); _process.WaitForExit(5000); }
                }
                finally { _process.Dispose(); }
            }
        }
    }
}
