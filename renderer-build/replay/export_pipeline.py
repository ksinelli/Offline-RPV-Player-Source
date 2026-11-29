"""Native export transport prototype. No desktop capture or game simulation.
The renderer supplies one complete top-down RGBA canvas per scheduled frame.
"""
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
import os, subprocess, tempfile, time, json, argparse

@dataclass(frozen=True)
class ExportSpec:
    start_ms: int
    end_ms: int
    width: int
    height: int
    fps: int = 30
    quality: str = 'sharp'
    def __post_init__(self):
        if any(type(x) is not int for x in (self.start_ms,self.end_ms,self.width,self.height,self.fps)):
            raise ValueError('Integer range, dimensions and FPS required')
        if not 0 <= self.start_ms < self.end_ms <= 86_400_000: raise ValueError('Invalid range (maximum 24 hours)')
        if not 2 <= self.width <= 4096 or not 2 <= self.height <= 4096: raise ValueError('Invalid canvas size')
        if self.fps not in (15,25,30,50,60): raise ValueError('Unsupported FPS')
        if self.quality not in ('standard','sharp','extra-sharp','full-color'): raise ValueError('Unsupported quality')
    @property
    def frame_count(self): return ((self.end_ms-self.start_ms)*self.fps+999)//1000
    @property
    def frame_bytes(self): return self.width*self.height*4
    def timestamp(self,i):
        if not 0<=i<self.frame_count: raise IndexError(i)
        return Fraction(self.start_ms)+Fraction(i*1000,self.fps)
    def packet_cutoff_ms(self,i): return int(self.timestamp(i))
    def simulation_steps(self, step_ms=4):
        """Pre-roll from time zero; schedule updates and exact frame samples on one clock.
        Yield (time in ms as Fraction, capture index or None). No backwards seeks.
        Packet dispatch must use floor(time), native clock uses the same instant.
        """
        if type(step_ms) is not int or not 1<=step_ms<=16: raise ValueError('Invalid step')
        i=0; step=0
        while i<self.frame_count:
            capture=self.timestamp(i)
            if step<capture:
                yield Fraction(step),None; step+=step_ms
            else:
                yield capture,i; i+=1
                if step==capture: step+=step_ms

class Encoder:
    """Stream frames in order with bounded memory, backpressure and atomic publication.
    Existing destination is not overwritten unless explicitly authorized.
    """
    def __init__(self,spec,output,ffmpeg='ffmpeg',overwrite=False,input_format='rgba'):
        if input_format not in ('rgba','rgb0'): raise ValueError('Unsupported input pixel format')
        self.spec=spec; self.output=Path(output).resolve(); self.overwrite=overwrite
        if self.output.suffix.lower()!='.mp4': raise ValueError('Output must be MP4')
        if self.output.exists() and not overwrite: raise FileExistsError(self.output)
        self.output.parent.mkdir(parents=True,exist_ok=True)
        fd,tmp=tempfile.mkstemp(prefix='.rpv-export-',suffix='.mp4',dir=self.output.parent); os.close(fd)
        self.tmp=Path(tmp); self.log=tempfile.TemporaryFile(); self.count=0; self.closed=False
        crf={'standard':22,'sharp':17,'extra-sharp':12,'full-color':12}[spec.quality]
        args=[ffmpeg,'-hide_banner','-loglevel','error','-nostdin','-y','-f','rawvideo','-pixel_format',input_format,'-video_size',f'{spec.width}x{spec.height}','-framerate',str(spec.fps),'-i','pipe:0','-an','-vf','pad=ceil(iw/2)*2:ceil(ih/2)*2:0:0:black','-c:v','libx264','-preset','fast','-crf',str(crf),'-pix_fmt','yuv444p' if spec.quality=='full-color' else 'yuv420p','-movflags','+faststart',str(self.tmp)]
        try: self.proc=subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=self.log,bufsize=0)
        except BaseException: self.log.close(); self.tmp.unlink(missing_ok=True); raise
    def submit(self,index,rgba):
        if self.closed: raise RuntimeError('Encoder closed')
        if index!=self.count or index>=self.spec.frame_count: raise ValueError('Out-of-order or excess frame')
        data=memoryview(rgba).cast('B')
        if len(data)!=self.spec.frame_bytes: raise ValueError('Incorrect frame length')
        while data:
            n=self.proc.stdin.write(data)
            if not n: raise BrokenPipeError('Encoder closed input')
            data=data[n:]
        self.count+=1
    def finish(self):
        if self.closed: raise RuntimeError('Encoder closed')
        try:
            if self.count!=self.spec.frame_count: raise ValueError('Incomplete export')
            self.proc.stdin.close(); code=self.proc.wait(timeout=120)
            if code:
                self.log.seek(0); raise RuntimeError(self.log.read().decode(errors='replace')[-4000:])
            if not self.tmp.stat().st_size: raise RuntimeError('Empty MP4')
            if self.overwrite: os.replace(self.tmp,self.output)
            else:
                # Atomic, no-clobber publication on the same filesystem.
                os.link(self.tmp,self.output); self.tmp.unlink()
            self.closed=True; self.log.close(); return self.output
        except BaseException: self.cancel(); raise
    def cancel(self):
        if self.closed: return
        self.closed=True
        if self.proc.poll() is None:
            self.proc.kill(); self.proc.wait()
        try: self.proc.stdin.close()
        except OSError: pass
        self.log.close(); self.tmp.unlink(missing_ok=True)
    def __enter__(self): return self
    def __exit__(self,*exc): self.cancel()

def main():
    p=argparse.ArgumentParser(description='Encode raw native RGBA frame stream (not an RPV player)')
    p.add_argument('manifest',type=Path); p.add_argument('output',type=Path); p.add_argument('--ffmpeg',default='ffmpeg'); p.add_argument('--overwrite',action='store_true'); p.add_argument('--input-format',choices=('rgba','rgb0'),default='rgba')
    a=p.parse_args(); spec=ExportSpec(**json.loads(a.manifest.read_text())); import sys
    with Encoder(spec,a.output,a.ffmpeg,a.overwrite,a.input_format) as e:
        start=time.perf_counter(); read=submit=0.0
        for i in range(spec.frame_count):
            t=time.perf_counter(); buf=sys.stdin.buffer.read(spec.frame_bytes); read+=time.perf_counter()-t
            t=time.perf_counter(); e.submit(i,buf); submit+=time.perf_counter()-t
            if i%spec.fps==0: print(f'{i+1}/{spec.frame_count}',file=sys.stderr,flush=True)
        t=time.perf_counter()
        if sys.stdin.buffer.read(1): raise ValueError('Unexpected additional frame data')
        read+=time.perf_counter()-t
        t=time.perf_counter(); e.finish(); finalize=time.perf_counter()-t
        print('RPV EXPORT204 ENCODER '+json.dumps(dict(schema=1,frames=e.count,read_ms=read*1000,submit_ms=submit*1000,finalize_ms=finalize*1000,elapsed_ms=(time.perf_counter()-start)*1000)),file=sys.stderr,flush=True)
if __name__=='__main__': main()
