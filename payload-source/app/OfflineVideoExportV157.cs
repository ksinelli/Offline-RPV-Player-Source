// Export-only virtual clock; normal playback and its native renderer are unchanged.
using System;
using System.Diagnostics;
using System.IO;
using System.Threading;
using Microsoft.Xna.Framework.Graphics;

namespace ClassicUO.Game.OfflineReplay
{
    internal static class OfflineVideoExportV157
    {
        internal static bool Enabled => OfflineReplayMode.Enabled && Environment.GetEnvironmentVariable("CUO_RPV_EXPORT") == "1";
        internal static bool ClockActive => Enabled && _started && !_finished;
        internal static bool DrawDue => _sim == _nextDraw;
        private static Process _encoder;
        private static byte[] _buffer;
        private static bool _started, _finished, _clockOriginSet, _paced;
        private static int _width, _height, _fps, _observedWidth, _observedHeight;
        private static long _start, _duration, _expected, _frames, _sim, _nextDraw, _prerollFrame, _stableSince, _lastProgress;
        private static uint _origin;
        private static double _delta;
        private static Stopwatch _pace;
        private static string Setting(string key) => Environment.GetEnvironmentVariable(key) ?? throw new InvalidOperationException("Missing export setting: " + key);
        internal static double ReplayDelta(double real) => ClockActive ? _delta : real;
        // Advance at most 10 ms per simulation update, align exactly to each draw boundary.
        // The client uses Time.Ticks and Time.Delta for its animation/effect clocks.
        internal static bool Advance(OfflineClipPlayerV62 clip, uint realTicks, out uint ticks, out float delta)
        {
            ticks = realTicks; delta = 0;
            if (!ClockActive) return false;
            if (!_clockOriginSet) { _origin = realTicks; _clockOriginSet = true; _delta = 0; }
            else
            {
                long step = Math.Min(10, _nextDraw - _sim);
                if (step < 0) step = 0;
                _sim += step; _delta = step;
            }
            ticks = unchecked(_origin + (uint)_sim); delta = (float)(_delta / 1000.0);
            return true;
        }
        private static void Prepare(GraphicsDevice graphics, OfflineClipPlayerV62 clip)
        {
            if (clip.PositionMs != clip.StartMs || clip.Playing || clip.IsSeeking) throw new InvalidOperationException("Export must start at beginning of recording.");
            _start = long.Parse(Setting("CUO_RPV_EXPORT_START"), System.Globalization.CultureInfo.InvariantCulture);
            _duration = long.Parse(Setting("CUO_RPV_EXPORT_DURATION"), System.Globalization.CultureInfo.InvariantCulture);
            _fps = int.Parse(Setting("CUO_RPV_EXPORT_FPS"), System.Globalization.CultureInfo.InvariantCulture);
            _paced = Setting("CUO_RPV_EXPORT_MODE") == "paced";
            if (_start < 0 || _duration <= 0 || _start > clip.EndMs - clip.StartMs - _duration || (_fps != 15 && _fps != 30)) throw new InvalidOperationException("Invalid export range/frame rate.");
            _expected = checked((_duration * _fps + 999) / 1000);
            var p = graphics.PresentationParameters;
            _width = p.BackBufferWidth; _height = p.BackBufferHeight;
            if (p.BackBufferFormat != SurfaceFormat.Color || _width <= 0 || _height <= 0 || _width > 4096 || _height > 4096) throw new InvalidOperationException("Unsupported framebuffer. Use a window no larger than 4096 pixels per side.");
            _buffer = new byte[checked(_width * _height * 4)];
            _started = true; _sim = _nextDraw = 0;
            clip.Toggle();
        }
        private static void StartEncoder()
        {
            var psi = new ProcessStartInfo(Setting("CUO_RPV_EXPORT_ENCODER")) { UseShellExecute = false, RedirectStandardInput = true, CreateNoWindow = true };
            string[] args = {"-hide_banner", "-loglevel", "error", "-nostdin", "-n", "-f", "rawvideo", "-pixel_format", "rgba", "-video_size", $"{_width}x{_height}", "-framerate", _fps.ToString(System.Globalization.CultureInfo.InvariantCulture), "-i", "pipe:0"};
            foreach (string arg in args) psi.ArgumentList.Add(arg);
            string wav = Environment.GetEnvironmentVariable("CUO_RPV_EXPORT_AUDIO") ?? "";
            if (wav.Length > 0) { foreach (string arg in new [] {"-i",wav,"-map","0:v:0","-map","1:a:0","-c:a","aac","-b:a","96k"}) psi.ArgumentList.Add(arg); }
            else psi.ArgumentList.Add("-an");
            foreach (string arg in new [] {"-vf","pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v","libx264","-preset","veryfast","-crf","20","-pix_fmt","yuv420p","-movflags","+faststart",Setting("CUO_RPV_EXPORT_OUTPUT")}) psi.ArgumentList.Add(arg);
            _encoder = Process.Start(psi) ?? throw new InvalidOperationException("Could not start MP4 encoder.");
            _pace = Stopwatch.StartNew();
        }
        private static void PublishProgress()
        {
            if (Environment.TickCount64 - _lastProgress < 500) return;
            _lastProgress = Environment.TickCount64;
            string path = Setting("CUO_RPV_EXPORT_PROGRESS");
            try { File.WriteAllText(path + ".tmp", $"{_sim}\n{_frames}\n{_expected}\n"); File.Move(path + ".tmp", path, true); }
            catch (IOException) {} catch (UnauthorizedAccessException) {}
        }
        internal static bool Capture(GraphicsDevice graphics, OfflineClipPlayerV62 clip)
        {
            if (!Enabled || _finished || clip == null) return false;
            try
            {
                if (!_started)
                {
                    var p = graphics.PresentationParameters;
                    if (p.BackBufferWidth != _observedWidth || p.BackBufferHeight != _observedHeight || _stableSince == 0)
                    { _observedWidth = p.BackBufferWidth; _observedHeight = p.BackBufferHeight; _stableSince = Environment.TickCount64; return false; }
                    if (Environment.TickCount64 - _stableSince < 750) return false;
                    Prepare(graphics, clip); return false;
                }
                if (!_clockOriginSet || !DrawDue) return false;
                if (File.Exists(Setting("CUO_RPV_EXPORT_CANCEL"))) throw new OperationCanceledException("Export cancelled by user.");
                var pp = graphics.PresentationParameters;
                if (pp.BackBufferWidth != _width || pp.BackBufferHeight != _height || pp.BackBufferFormat != SurfaceFormat.Color) throw new InvalidOperationException("Window resized during export. Restart export without resizing.");
                if (clip.IsSeeking || clip.PositionMs != clip.StartMs + _sim || (!clip.Playing && clip.PositionMs < clip.EndMs)) throw new InvalidOperationException("Export interrupted or replay clock diverged. Restart without seeking or pausing.");
                if (_sim < _start)
                {
                    // Reproduce the history leading to the range, but never encode its frames.
                    _nextDraw = Math.Min(_start, (++_prerollFrame * 1000) / 30);
                    PublishProgress(); return false;
                }
                if (_encoder == null) StartEncoder();
                if (_encoder.HasExited) throw new IOException("MP4 encoder exited early.");
                // Sample at floor(n * 1000 / fps), with exactly ceil(duration * fps / 1000) frames.
                graphics.GetBackBufferData(_buffer);
                _encoder.StandardInput.BaseStream.Write(_buffer, 0, _buffer.Length);
                ++_frames; PublishProgress();
                if (_frames == _expected)
                {
                    _encoder.StandardInput.Close();
                    if (!_encoder.WaitForExit(120000) || _encoder.ExitCode != 0) throw new IOException("MP4 encoder failed to finalize.");
                    _finished = true;
                    File.WriteAllText(Setting("CUO_RPV_EXPORT_DONE"), $"{_frames}\n{_width}\n{_height}\n");
                    _encoder.Dispose(); _encoder = null; return true;
                }
                _nextDraw = _start + (_frames * 1000) / _fps;
                if (_paced)
                {
                    long remaining = (_nextDraw - _start) - _pace.ElapsedMilliseconds;
                    if (remaining > 0) Thread.Sleep((int)remaining);
                }
                return false;
            }
            catch (Exception ex)
            { Console.WriteLine("RPV export failed: " + ex); _finished = true; Cancel(); return true; }
        }
        internal static void Cancel()
        {
            if (_encoder == null) return;
            try { if (!_encoder.HasExited) { _encoder.Kill(true); _encoder.WaitForExit(5000); } } catch (Exception ex) { Console.WriteLine("RPV encoder cleanup: " + ex.Message); }
            finally { _encoder.Dispose(); _encoder = null; }
        }
    }
}
