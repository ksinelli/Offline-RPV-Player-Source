using System;
using System.IO;
using Microsoft.Xna.Framework;
using Microsoft.Xna.Framework.Audio;

// Synthetic smoke test of the same native engine procedure, without game assets.
internal static class NativeMixProbe
{
    static void Main()
    {
        using var sound=new DynamicSoundEffectInstance(22050,AudioChannels.Mono);
        NativeMixCapture.Begin(0,1000);
        var pcm=new byte[22050/4*2];
        for(int i=0;i<pcm.Length/2;i++)
        {
            short s=(short)(8000*Math.Sin(2*Math.PI*440*i/22050));
            pcm[i*2]=(byte)s;pcm[i*2+1]=(byte)(s>>8);
        }
        for(int t=0;t<=1000;t+=4)
        {
            NativeMixCapture.AdvanceTo(t*TimeSpan.TicksPerMillisecond);
            if(t==100){sound.SubmitBuffer(pcm);sound.Volume=0.5f;sound.Play();}
            FrameworkDispatcher.Update();
        }
        NativeMixCapture.Finish(1000);
    }
}
