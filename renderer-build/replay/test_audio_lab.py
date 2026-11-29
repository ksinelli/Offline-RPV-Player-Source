import json, math, struct, subprocess, tempfile, unittest, shutil, zipfile, os
from pathlib import Path
from fractions import Fraction
from mux_native_audio import mux
from native_audio_capture_v226 import apply


def schedule(start,end,fps):
    first=start*fps; count=((end-start)*fps+999)//1000;last=first+(count-1)*1000
    grid=0;sample=first%1000
    while sample<=last:
        if grid<sample:yield grid,False;grid+=4*fps
        else:
            yield sample,sample>=first
            if grid==sample:grid+=4*fps
            sample+=1000
    while grid<end*fps:yield grid,False;grid+=4*fps
    yield end*fps,False


def capture_blocks(start,end,fps,rate,quantum):
    first=(start*rate+999)//1000;last=(end*rate+999)//1000;cursor=0;spans=[]
    for n,_ in schedule(start,end,fps):
        ticks=n*10000//fps;target=(ticks*rate+9999999)//10000000
        while cursor<target and cursor<last:
            lo=max(cursor,first);hi=min(cursor+quantum,last)
            if hi>lo:spans.append((lo,hi))
            cursor+=quantum
    return first,last,spans

class Clock(unittest.TestCase):
    def test_exact_ranges(self):
        for start,end in [(0,1000),(1,2),(17,149),(1001,12345),(0,30000),(89991,90000)]:
            for fps in (15,25,30,50,60):
                for rate,quantum in ((48000,480),(44100,441),(48000,1024)):
                    first,last,s=capture_blocks(start,end,fps,rate,quantum)
                    self.assertEqual(s[0][0],first);self.assertEqual(s[-1][1],last)
                    self.assertEqual(sum(hi-lo for lo,hi in s),last-first)
                    self.assertTrue(all(a[1]==b[0] for a,b in zip(s,s[1:])))
    def test_frame_schedule_unchanged(self):
        for fps in (15,25,30,50,60):
            for start,end in ((0,1000),(1,2),(17,149),(1001,12345)):
                s=list(schedule(start,end,fps));captures=[n for n,b in s if b]
                self.assertEqual(captures,[start*fps+i*1000 for i in range(((end-start)*fps+999)//1000)])
                self.assertTrue(all(a[0]<b[0] for a,b in zip(s,s[1:])))
                self.assertEqual(s[-1],(end*fps,False))
    def test_past_not_future(self):
        # 10ms mixer quantum: an event dispatched at 13ms can't affect the 10ms block.
        events=[0,4,8,12,13,16,20,24,28,30];cursor=0;starts=[]
        for t in events:
            while cursor<t: starts.append((cursor,t));cursor+=10
        self.assertEqual(starts,[(0,4),(10,12),(20,24)])

@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'requires FFmpeg and ffprobe')
class Mux(unittest.TestCase):
    def test_mux_keeps_h264_and_adds_audio(self):
        with tempfile.TemporaryDirectory() as d:
            d=Path(d);v=d/'video.mp4';p=d/'mix.f32';out=d/'result.mp4'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=blue:s=64x64:r=30:d=1','-c:v','libx264','-an',str(v)],check=True)
            p.write_bytes(b''.join(struct.pack('<ff',0.15*math.sin(2*math.pi*440*i/48000),0.15*math.sin(2*math.pi*440*i/48000)) for i in range(48000)))
            m=dict(rate=48000,channels=2,frames=48000,quantum=480,first_frame=0,last_frame=48000);Path(str(p)+'.json').write_text(json.dumps(m))
            mux(v,p,out)
            def raw(x):return subprocess.check_output(['ffmpeg','-v','error','-i',str(x),'-map','0:v:0','-c','copy','-f','h264','-'])
            self.assertEqual(raw(v),raw(out))
            s=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(out)]))['streams'];self.assertEqual([x['codec_name'] for x in s],['h264','aac']);self.assertAlmostEqual(float(s[1]['duration']),1,places=3)
            data=subprocess.check_output(['ffmpeg','-v','error','-i',str(out),'-map','0:a:0','-f','f32le','-'])
            self.assertGreater(max(abs(x[0]) for x in struct.iter_unpack('<f',data)),0.1)
            with self.assertRaises(ValueError):mux(v,p,out)
            p.write_bytes(b'bad')
            with self.assertRaises(ValueError):mux(v,p,d/'bad.mp4')

if __name__=='__main__':unittest.main()
