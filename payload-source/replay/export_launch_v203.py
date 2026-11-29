"""Supervise isolated native export, report progress, and publish only a verified output."""
import os,re,shutil,subprocess,tempfile,time,json,math
from dataclasses import asdict
from pathlib import Path
from export_ui_v203 import Cancelled,format_time,output_identity
from export_launch_v202 import configure as configure_v202

FRAME=re.compile(r'^RPV EXPORT202 frames=(\d+)/(\d+) replay_ms=(\d+)$')
PREROLL=re.compile(r'^RPV EXPORT203 PREROLL replay_ms=(\d+)$')

PROFILE_PREFIX='RPV EXPORT204 PROFILE '
ENCODER_PREFIX='RPV EXPORT204 ENCODER '
WORKER_TIMES=('worker_ms','update_interval_ms','composition_cpu_ms','gpu_readback_ms','rgba_copy_ms','pipe_write_ms','encoder_start_ms','encoder_finalize_ms','other_ms')
ENCODER_TIMES=('read_ms','submit_ms','finalize_ms','elapsed_ms')

def profile_record(line,spec):
    """Accept only matching, finite, nonnegative stage totals. No timing affects playback."""
    for prefix,kind,keys in ((PROFILE_PREFIX,'native',WORKER_TIMES),(ENCODER_PREFIX,'encoder',ENCODER_TIMES)):
        if not line.startswith(prefix):continue
        try:
            value=json.loads(line[len(prefix):]);
            if value['schema']!=1 or value['frames']!=spec.frame_count:return None
            if any(type(value[k]) not in (int,float) or not math.isfinite(value[k]) or value[k]<0 for k in keys):return None
            if kind=='native':
                if (value['width'],value['height'],value['fps'])!=(spec.width,spec.height,spec.fps):return None
                if any(type(value[k]) is not int or value[k]<0 for k in ('updates','draws','preroll_draws')):return None
                if value['draws']!=value['frames']+value['preroll_draws'] or value['updates']<value['draws']:return None
                if abs(sum(value[k] for k in keys[1:])-value['worker_ms'])>1:return None
            return kind,value
        except (ValueError,TypeError,KeyError,OverflowError):return None
    return None

def progress_line(line,spec,elapsed):
    m=FRAME.fullmatch(line.strip());p=PREROLL.fullmatch(line.strip())
    if m:
        done,total,t=map(int,m.groups())
        if total!=spec.frame_count or not 1<=done<=total:return None
        status='Finalizing MP4…' if done==total else f'Encoding frame {done:,} / {total:,}'
        # Progress includes preroll, not just captured frames.
        fraction=(spec.start_ms+(spec.end_ms-spec.start_ms)*done/total)/spec.end_ms
        return {'percent':min(99,100*done/total),'status':status,'detail':f'Recorded time {format_time(t)} • elapsed {elapsed:.1f} s'}
    if p:
        t=int(p[1])
        if not 0<=t<spec.start_ms:return None
        return {'percent':100*t/spec.start_ms,'status':'Recreating world state…','detail':f'{format_time(t)} / {format_time(spec.start_ms)} • elapsed {elapsed:.1f} s'}
    return None

def check_destination(request):
    output=request[1];approved=request[3] if len(request)==4 else None
    if output_identity(output)!=approved:
        raise FileExistsError('Destination changed since confirmation; choose the file again: '+str(output))
    return approved


def publish_video(stage,request):
    approved=check_destination(request)
    output=request[1]
    if approved is None:
        os.link(stage,output) # no-clobber if a destination appears concurrently
    else:
        os.replace(stage,output) # same-volume replacement only after successful encoding


def configure(env,session,settings,request):
    spec,output,ffmpeg=request[:3]
    check_destination(request)
    # Stage on destination volume for atomic publication.
    output.parent.mkdir(parents=True,exist_ok=True)
    staging=Path(tempfile.mkdtemp(prefix='.rpv-export-job-',dir=output.parent))
    try:
        revised=configure_v202(env,session,settings,(spec,staging/'video.mp4',ffmpeg))
        # Capture the same native FAudio mix during each export. Interactive playback is unaffected.
        revised['CUO_RPV_EXPORT_NATIVE_PCM']=str(staging/'native-mix.f32')
        revised['CUO_RPV_EXPORT_FULL_PREROLL']='1' if os.environ.get('RPV_V228_REFERENCE')=='1' else '0'
        revised['RPV_AUDIO_MUX_FFMPEG']=str(Path(ffmpeg).resolve())
        revised['CUO_RPV_EXPORT_DEFER_SHOW']='1'
        return revised,staging
    except BaseException:shutil.rmtree(staging,ignore_errors=True);raise

def stop_tree(child):
    if child.poll() is not None:return
    if os.name=='nt':
        subprocess.run(['taskkill','/PID',str(child.pid),'/T','/F'],capture_output=True,timeout=10,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    else:child.kill()
    if child.poll() is None:child.kill()
    child.wait(timeout=10)

def launch(cmd,cwd,env,session,request,report,progress,cancel,staging):
    spec,output,_=request[:3];log=Path(session)/'native-export-v208.log';stage=Path(env['CUO_RPV_EXPORT_OUTPUT'])
    marker=Path(env['CUO_RPV_EXPORT_MANIFEST']+'.cancel');start=time.monotonic();complete=False;cancel_since=None;child=None;profiles={}
    def handle(line):
        nonlocal complete
        line=line.decode('utf-8',errors='replace').strip()
        record=profile_record(line,spec)
        if record:profiles[record[0]]=record[1]
        if line==f'RPV EXPORT202 COMPLETE frames={spec.frame_count} file={stage}':complete=True
        p=progress_line(line,spec,time.monotonic()-start)
        if p:progress(p)
    try:
        if cancel.is_set():raise Cancelled()
        report('Recreating world state…' if spec.start_ms else 'Starting native renderer…')
        with log.open('wb') as stream,log.open('rb') as reader:
            child=subprocess.Popen(cmd,cwd=cwd,env=env,stdout=stream,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            pending=b''
            while True:
                # Read incrementally, retaining a possibly incomplete log line.
                chunk=reader.read(65536)
                if chunk:
                    lines=(pending+chunk).split(b'\n');pending=lines.pop()
                    for line in lines:handle(line)
                if cancel.is_set() and cancel_since is None:
                    marker.touch();cancel_since=time.monotonic();report('Stopping export…')
                if child.poll() is not None and not chunk:
                    if pending:handle(pending)
                    break
                if cancel_since is not None and time.monotonic()-cancel_since>15:stop_tree(child)
                if not chunk:time.sleep(.05)
        if cancel.is_set():raise Cancelled()
        if child.returncode or not complete or not stage.is_file() or stage.stat().st_size==0:
            raise RuntimeError('Native export incomplete; diagnostic log: '+str(log))
        # C# only emits completion after encoder exit and exact frame count.
        audio_mux_ms=None
        if env.get('CUO_RPV_EXPORT_NATIVE_PCM'):
            from mux_native_audio import mux
            report('Adding captured native audio (no video re-encoding)…')
            mux_start=time.monotonic()
            stage=mux(stage,Path(env['CUO_RPV_EXPORT_NATIVE_PCM']),staging/'audio-video.mp4',env['RPV_AUDIO_MUX_FFMPEG'],expected_range=(spec.start_ms,spec.end_ms),cancel=cancel)
            audio_mux_ms=(time.monotonic()-mux_start)*1000
            if cancel.is_set():raise Cancelled()
        publish_video(stage,request)
        elapsed=time.monotonic()-start
        progress({'percent':100,'status':'Export complete','detail':f'{spec.frame_count:,} frames • {elapsed:.2f} s • {spec.frame_count/spec.fps/elapsed:.2f}× real-time (including preroll)'})
        profile_path=Path(session)/'export_profile_v208.json'
        profile={'spec':asdict(spec),'supervisor_elapsed_ms':elapsed*1000,'output_bytes':output.stat().st_size,'native':profiles.get('native'),'encoder':profiles.get('encoder'),'audio_mux_ms':audio_mux_ms,
                 'notes':['Native stage times are exclusive main-thread intervals, not GPU utilization.', 'Update interval includes framework scheduling; readback can include queued GPU rendering.', 'Pipe timings include transfer and backpressure; encoder times overlap native wall time and must not be added.']}
        try:profile_path.write_text(json.dumps(profile,indent=2)+'\n',encoding='utf-8')
        except OSError:profile_path=None # completed video must remain usable
        report('Saved '+str(output));return {'output':str(output),'seconds':elapsed,'frames':spec.frame_count,'log':str(log),'profile':str(profile_path) if profile_path else None}
    finally:
        try:
            if child is not None and child.poll() is None:stop_tree(child)
        finally:shutil.rmtree(staging,ignore_errors=True)
