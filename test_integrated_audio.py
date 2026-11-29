"""Host synthetic checks; not Windows or real-recording acceptance."""
from pathlib import Path
import json, tempfile, threading, unittest, sys, os, struct, math, subprocess, shutil
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'payload-source/replay'))
from export_pipeline import ExportSpec,Encoder
from export_launch_v203 import configure
from export_ui_v203 import Cancelled,verify_ffmpeg
from mux_native_audio import mux

class Integration(unittest.TestCase):
    def test_default_capture_uses_single_encoder(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); session=root/'session'; session.mkdir(); settings=session/'settings.json'; settings.write_text('{}')
            env={'CUO_RPV_OFFLINE':'1','CUO_RPV_NATIVE_PACKET_EXPERIMENT':'1','RPV_NATIVE_AUDIO_TEST':'0','RPV_AUDIO_MUX_FFMPEG':'invalid'}
            for key in ('CUO_RPV_BOOTSTRAP','CUO_RPV_CLIP','CUO_RPV_NATIVE_TAPE'):
                p=root/key;p.touch();env[key]=str(p)
            exe=root/'ffmpeg.exe';exe.touch()
            s=ExportSpec(137,1234,64,64,30,'full-color')
            revised,stage=configure(env,session,settings,(s,root/'out.mp4',str(exe),None))
            self.assertEqual(revised['RPV_AUDIO_MUX_FFMPEG'],revised['CUO_RPV_EXPORT_FFMPEG'])
            self.assertEqual(Path(revised['CUO_RPV_EXPORT_NATIVE_PCM']).parent,stage)
            self.assertNotIn('CUO_RPV_EXPORT_NATIVE_PCM',env)

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'host FFmpeg and ffprobe required')
    def test_ranges_and_qualities(self):
        exe=verify_ffmpeg(shutil.which('ffmpeg'))
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            for quality in ('standard','sharp','extra-sharp','full-color'):
                for start,end in ((0,1000),(137,1234)):
                    with self.subTest(quality=quality,start=start,end=end):
                        s=ExportSpec(start,end,63,65,30,quality);v=root/'video.mp4';p=root/'pcm.f32';out=root/'muxed.mp4'; rate=44100
                        first,last=((t*rate+999)//1000 for t in (start,end));frames=last-first
                        with Encoder(s,v,exe) as encoder:
                            for i in range(s.frame_count):encoder.submit(i,bytes((20,90,210,255))*s.width*s.height)
                            encoder.finish()
                        p.write_bytes(b''.join(struct.pack('<ff',.15*math.sin(2*math.pi*440*i/rate),.1*math.sin(2*math.pi*660*i/rate)) for i in range(frames)))
                        Path(str(p)+'.json').write_text(json.dumps(dict(rate=rate,channels=2,frames=frames,quantum=441,first_frame=first,last_frame=last)))
                        with self.assertRaises(ValueError):mux(v,p,out,exe,expected_range=(start,end+1))
                        self.assertFalse(out.exists())
                        cancel=threading.Event();cancel.set()
                        with self.assertRaises(Cancelled):mux(v,p,out,exe,expected_range=(start,end),cancel=cancel)
                        self.assertFalse(out.exists());self.assertFalse(list(root.glob('.rpv-audio-*')))
                        mux(v,p,out,exe,expected_range=(start,end))
                        def packet_hashes(path):return [l.split(',')[-1].strip() for l in subprocess.check_output([exe,'-v','error','-i',str(path),'-map','0:v:0','-c:v','copy','-f','framehash','-']).decode().splitlines() if l and not l.startswith('#')]
                        self.assertEqual(len(packet_hashes(v)),s.frame_count);self.assertEqual(packet_hashes(v),packet_hashes(out))
                        streams=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(out)]))['streams']
                        self.assertEqual([x['codec_name'] for x in streams],['h264','aac']);self.assertEqual(streams[0]['pix_fmt'],'yuv444p' if quality=='full-color' else 'yuv420p')
                        self.assertAlmostEqual(float(streams[1]['duration']),frames/rate,delta=.002)
                        v.unlink();out.unlink()

if __name__=='__main__':unittest.main(verbosity=2)
