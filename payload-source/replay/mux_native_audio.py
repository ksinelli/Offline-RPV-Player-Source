"""Validate native PCM sidecar and add audio without re-encoding the video.
Uses the same AAC-enabled FFmpeg as the video encoder.
"""
import argparse, json, os, subprocess, tempfile, time
from pathlib import Path


def mux(video, pcm, output, ffmpeg='ffmpeg', expected_range=None, cancel=None):
    video, pcm, output = map(lambda p: Path(p).resolve(), (video, pcm, output))
    m=json.loads(Path(str(pcm)+'.json').read_text(encoding='utf-8'))
    rate, channels, frames, quantum, first, last=(m[k] for k in ('rate','channels','frames','quantum','first_frame','last_frame'))
    if any(type(v) is not int for v in (rate,channels,frames,quantum,first,last)) or not (8000<=rate<=192000 and channels in (1,2) and 0<quantum<=8192 and 0<=first<last<=rate*86400 and frames==last-first and pcm.stat().st_size==frames*channels*4):
        raise ValueError('Invalid or incomplete native PCM capture')
    if expected_range is not None and (first,last)!=tuple((t*rate+999)//1000 for t in expected_range):
        raise ValueError('Native audio range does not match requested export')
    if not video.is_file() or output.suffix.lower()!='.mp4' or output.exists(): raise ValueError('New MP4 destination and existing input required')
    output.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix='.rpv-audio-',suffix='.mp4',dir=output.parent);os.close(fd);tmp=Path(name)
    try:
        args=[str(ffmpeg),'-hide_banner','-loglevel','error','-nostdin','-y','-i',str(video),'-f','f32le','-ar',str(rate),'-ac',str(channels),'-i',str(pcm),'-map','0:v:0','-map','1:a:0','-c:v','copy','-c:a','aac','-b:a','256k' if channels==2 else '128k','-movflags','+faststart',str(tmp)]
        # Keep stderr bounded on disk and support cancellation while muxing.
        with tempfile.TemporaryFile() as log:
            if cancel is not None and cancel.is_set():
                from export_ui_v203 import Cancelled
                raise Cancelled()
            child=subprocess.Popen(args,stdout=subprocess.DEVNULL,stderr=log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            deadline=time.monotonic()+1800
            try:
                while child.poll() is None:
                    if cancel is not None and cancel.is_set():
                        from export_ui_v203 import Cancelled
                        raise Cancelled()
                    if time.monotonic()>deadline: raise TimeoutError('AAC mux exceeded timeout')
                    time.sleep(.05)
                if child.returncode:
                    log.seek(0,os.SEEK_END); log.seek(max(0,log.tell()-4000))
                    raise RuntimeError('AAC mux failed: '+log.read().decode(errors='replace'))
            finally:
                if child.poll() is None: child.kill();child.wait()
        if tmp.stat().st_size==0: raise IOError('Empty muxed video')
        os.link(tmp,output)
    finally: tmp.unlink(missing_ok=True)
    return output

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('video');p.add_argument('pcm');p.add_argument('output');p.add_argument('--ffmpeg',default='ffmpeg');a=p.parse_args();print(mux(a.video,a.pcm,a.output,a.ffmpeg))
