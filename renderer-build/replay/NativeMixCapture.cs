// Experimental RPV export extension to FNA (Microsoft Public License).
// This is a modified source version; normal FNA output is unchanged unless explicitly enabled.
using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;

namespace Microsoft.Xna.Framework.Audio
{
    public static class NativeMixCapture
    {
        [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
        private delegate void EngineProcedure(IntPtr mix, IntPtr engine, IntPtr output, IntPtr user);
        [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
        private delegate void MixProcedure(IntPtr engine, IntPtr output);
        [DllImport("FAudio", CallingConvention=CallingConvention.Cdecl)]
        private static extern void FAudio_SetEngineProcedureEXT(IntPtr engine, EngineProcedure callback, IntPtr user);
        private static readonly EngineProcedure Callback = ReceiveProcedure;
        private static readonly ManualResetEventSlim Ready = new ManualResetEventSlim(false);
        private static IntPtr _engine, _procedure;
        private static MixProcedure _mix;
        private static FileStream _file;
        private static float[] _buffer;
        private static int _rate, _channels, _quantum;
        private static long _cursor, _first, _last, _written;
        private static bool _finished;
        public static bool Enabled => !string.IsNullOrEmpty(Environment.GetEnvironmentVariable("CUO_RPV_EXPORT_NATIVE_PCM"));

        internal static void Register(IntPtr engine)
        {
            if (!Enabled) return;
            if (_engine != IntPtr.Zero) throw new InvalidOperationException("Multiple native audio engines in export");
            _engine = engine;
            // Install before the device thread starts. Its SDL3 staging buffer is already zeroed.
            FAudio_SetEngineProcedureEXT(engine, Callback, IntPtr.Zero);
        }
        private static void ReceiveProcedure(IntPtr mix, IntPtr engine, IntPtr output, IntPtr user)
        {
            // No managed I/O or mixing on the device thread; it receives silence.
            // The replay thread alone invokes the same native mix procedure.
            if (engine == _engine && mix != IntPtr.Zero && Interlocked.CompareExchange(ref _procedure, mix, IntPtr.Zero) == IntPtr.Zero)
                Ready.Set();
        }
        internal static void Bind(IntPtr engine, IntPtr master, int channels)
        {
            if (!Enabled) return;
            if (engine != _engine) throw new InvalidOperationException("Native audio engine mismatch");
            FAudio.FAudio_GetProcessingQuantum(engine, out uint frames, out uint rate);
            FAudio.FAudioVoice_GetVoiceDetails(master, out var details);
            // Restrict this prototype to verified mono/stereo output and matching native formats.
            if (channels < 1 || channels > 2 || details.InputChannels != (uint)channels || details.InputSampleRate != rate || rate < 8000 || rate > 192000 || frames == 0 || frames > 8192)
                throw new InvalidOperationException("Unsupported native audio mix format");
            _rate=(int)rate; _channels=channels; _quantum=(int)frames;
            _buffer=new float[checked(_quantum*_channels)];
        }
        public static void Begin(long startMs, long endMs)
        {
            if (!Enabled) return;
            if (_file != null || _finished || _buffer == null || !Ready.Wait(5000)) throw new InvalidOperationException("Native audio mixer not ready");
            if (!BitConverter.IsLittleEndian || startMs < 0 || endMs <= startMs || endMs > 86400000) throw new InvalidOperationException("Invalid capture range");
            _mix=Marshal.GetDelegateForFunctionPointer<MixProcedure>(_procedure);
            _first=checked((startMs*_rate+999)/1000);
            _last=checked((endMs*_rate+999)/1000);
            string path=Environment.GetEnvironmentVariable("CUO_RPV_EXPORT_NATIVE_PCM");
            _file=new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None);
        }
        public static unsafe void AdvanceTo(long elapsedTicks)
        {
            if (!Enabled) return;
            if (_file == null || _finished || elapsedTicks < 0 || elapsedTicks > 86400000L*TimeSpan.TicksPerMillisecond) throw new InvalidOperationException("Invalid native audio capture state");
            // Render every block whose start precedes the next replay update, BEFORE applying that update.
            // This avoids leaking a future event into an earlier block. Onset quantization is one native quantum.
            long target=checked((elapsedTicks*_rate+TimeSpan.TicksPerSecond-1)/TimeSpan.TicksPerSecond);
            while (_cursor < target && _cursor < _last)
            {
                Array.Clear(_buffer,0,_buffer.Length);
                fixed(float* p=_buffer) _mix(_engine,(IntPtr)p);
                long lo=Math.Max(_cursor,_first), hi=Math.Min(_cursor+_quantum,_last);
                if(hi>lo)
                {
                    int offset=checked((int)(lo-_cursor)*_channels), count=checked((int)(hi-lo)*_channels);
                    _file.Write(MemoryMarshal.AsBytes(_buffer.AsSpan(offset,count)));
                    _written+=hi-lo;
                }
                _cursor+=_quantum;
            }
        }
        public static void Finish(long endMs)
        {
            if (!Enabled) return;
            AdvanceTo(checked(endMs*TimeSpan.TicksPerMillisecond));
            if (_written != _last-_first) throw new IOException("Incomplete native PCM capture");
            _file.Dispose(); _file=null; _finished=true;
            string path=Environment.GetEnvironmentVariable("CUO_RPV_EXPORT_NATIVE_PCM");
            // Metadata is the completion marker. An interrupted export has no marker.
            File.WriteAllText(path+".json", FormattableString.Invariant($"{{\"rate\":{_rate},\"channels\":{_channels},\"quantum\":{_quantum},\"frames\":{_written},\"first_frame\":{_first},\"last_frame\":{_last}}}"));
        }
        public static void Abort()
        {
            if (_file != null) { _file.Dispose(); _file=null; }
        }
    }
}
