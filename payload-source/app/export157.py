"""Optional native MP4 exporter. Ordinary playback remains the v156 renderer."""
from external_dotnet import dotnet_host
import hashlib,json,math,os,re,shutil,subprocess,tempfile,uuid,zipfile,urllib.request,urllib.parse
from pathlib import Path

FFMPEG_VERSION='0.8.1'
WHEEL=f'imageio_ffmpeg-{FFMPEG_VERSION}-py3-none-win_amd64.whl'
WHEEL_HASH='f27ca4cb85e2d4946deedbce1a81245dfd942a2bcf94b53676fb3956aa95bf1b'

def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def expected_frames(ms,fps):
    if type(ms) is not int or ms<=0 or fps not in (15,30):raise ValueError('Invalid export length or FPS')
    return (ms*fps+999)//1000

def parse_timestamp(text):
    """Seconds, MM:SS, or HH:MM:SS, with optional milliseconds."""
    parts=text.strip().split(':')
    if not 1<=len(parts)<=3 or not re.fullmatch(r'[0-9]+(?:\.[0-9]{1,3})?',parts[-1]) or any(not re.fullmatch(r'[0-9]+',x) for x in parts[:-1]):
        raise ValueError('Use SS, MM:SS or HH:MM:SS with optional milliseconds.')
    sec,_,fraction=parts[-1].partition('.')
    if len(parts)>1 and int(sec)>=60 or len(parts)==3 and int(parts[-2])>=60:raise ValueError('Minute/second fields must be below 60.')
    total=int(sec)+sum(int(n)*60**i for i,n in enumerate(reversed(parts[:-1]),1))
    return total*1000+int(fraction.ljust(3,'0') or '0')

def export_range(scope, start_text, end_text, length):
    if type(length) is not int or length<=0:raise ValueError('Recording duration is invalid.')
    if scope=='full':return 0,length
    if scope=='test':return 0,min(30000,length)
    if scope!='range':raise ValueError('Unknown export range.')
    start=parse_timestamp(start_text);end=parse_timestamp(end_text)
    if not 0<=start<end<=length:raise ValueError('Choose an end time after the start, within the recording.')
    return start,end-start

def format_time(ms):
    return f'{ms//3600000:02d}:{ms//60000%60:02d}:{ms//1000%60:02d}.{ms%1000:03d}'

def check_encoder(p):
    p=Path(p).resolve()
    if not p.is_file():raise ValueError('FFmpeg executable not found.')
    proc=subprocess.run([str(p),'-hide_banner','-encoders'],capture_output=True,text=True,timeout=30,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if proc.returncode or not all(re.search(r'(?m)^\s*[A-Z.]{6}\s+'+n+r'\s',proc.stdout) for n in ('libx264','aac')):raise ValueError('FFmpeg must support H.264 (libx264) and AAC encoding.')
    return p

def find_encoder(root,config):
    for candidate in (config.get('export_ffmpeg'),root/'tools/ffmpeg-v157/ffmpeg.exe',shutil.which('ffmpeg')):
        if candidate:
            try:return check_encoder(candidate)
            except (OSError,ValueError,subprocess.SubprocessError):pass
    return None

def download_encoder(root,progress):
    """User-authorized one-time download only. Pin file digest; never execute wheel code."""
    root=Path(root);tools=root/'tools';tools.mkdir(exist_ok=True);stage=Path(tempfile.mkdtemp(prefix='ffmpeg-',dir=tools))
    target=tools/'ffmpeg-v157'
    try:
        progress('Downloading verified Windows FFmpeg package from PyPI…')
        with urllib.request.urlopen(f'https://pypi.org/pypi/imageio-ffmpeg/{FFMPEG_VERSION}/json',timeout=60) as r:data=json.load(r)
        match=[x for x in data['urls'] if x['filename']==WHEEL and x['digests']['sha256']==WHEEL_HASH]
        if len(match)!=1:raise ValueError('Pinned encoder package not found.')
        url=match[0]['url'];u=urllib.parse.urlparse(url)
        if u.scheme!='https' or u.hostname!='files.pythonhosted.org':raise ValueError('Unexpected download host.')
        wheel=stage/'package.whl';n=0
        with urllib.request.urlopen(url,timeout=60) as src,wheel.open('wb') as f:
            while True:
                block=src.read(1024*1024)
                if not block:break
                n+=len(block)
                if n>70*1024*1024:raise ValueError('Unexpected encoder download size.')
                f.write(block)
        if digest(wheel)!=WHEEL_HASH:raise ValueError('Encoder package checksum failed.')
        with zipfile.ZipFile(wheel) as z:
            exes=[x for x in z.namelist() if re.fullmatch(r'imageio_ffmpeg/binaries/ffmpeg[^/]*\.exe',x,re.I)]
            if len(exes)!=1 or z.getinfo(exes[0]).file_size>160*1024*1024:raise ValueError('Unexpected encoder package contents.')
            with z.open(exes[0]) as src,(stage/'ffmpeg.exe').open('wb') as dst:shutil.copyfileobj(src,dst)
            for i,name in enumerate(z.namelist()):
                if not name.endswith('/') and ('license' in name.lower() or 'copying' in name.lower()) and z.getinfo(name).file_size<1024*1024:
                    (stage/f'license-{i}.txt').write_bytes(z.read(name))
        wheel.unlink();check_encoder(stage/'ffmpeg.exe')
        if target.exists():target=tools/('ffmpeg-v157-'+uuid.uuid4().hex)
        stage.rename(target);return target/'ffmpeg.exe'
    finally:shutil.rmtree(stage,ignore_errors=True)

def export_renderer(root,config):
    slot=config.get('export_renderer_slot','')
    if not isinstance(slot,str) or not re.fullmatch(r'renderer-export-v159-[0-9a-f]{32}',slot):return None
    folder=root/slot;manifest=config.get('export_renderer_manifest',{})
    if not isinstance(manifest,dict) or set(manifest)!={'cuo.dll','cuo.runtimeconfig.json','cuo.deps.json'}:return None
    try:
        if all(digest(folder/n)==h for n,h in manifest.items()):return folder/'cuo.dll'
    except OSError:pass
    return None

def audio_track(prepared,assets,out,duration,start_offset=0):
    # Derive listener locations from the already validated playback feed. They
    # are provisional between absolute positions. The original packet triggers
    # are exact, but attenuation is the older approximate offline mix.
    from uo_sound import SoundBank,SoundEvent,mix_sounds
    bootstrap=json.loads((prepared/'bootstrap.json').read_text(encoding='utf-8-sig'))['world']
    serial=bootstrap['player_serial'];mobile=next(m for m in bootstrap['mobiles'] if m['serial']==serial)
    loc=(mobile['x'],mobile['y'],mobile['z']);events=[]
    clip=json.loads((prepared/'clip.json').read_text(encoding='utf-8-sig'));start=clip['start_ms']+start_offset;end=start+duration
    for event in clip['events']:
        t=event['time_ms']
        if t>=end:break
        for m in event.get('mobiles_upsert',[]):
            if m['serial']==serial:loc=(m['x'],m['y'],m['z'])
        s=event.get('recorded_sound')
        if s is not None:events.append(SoundEvent(t,s['sound_id'],s['flags'],s['x'],s['y'],s['z'],*loc))
    del clip
    if not events or not any(e.flags for e in events):return {'events':len(events),'mixed':0,'no_recorded_one_shots':True}
    with SoundBank(assets) as bank:stats=mix_sounds(events,bank,out,start,end)
    if not stats['mixed'] and any(start<=e.time_ms<end and e.flags for e in events) and stats.get('missing_asset',0)+stats.get('invalid_asset',0)>0:raise ValueError('No recorded sound samples could be mixed. Check your UO sound assets or disable sound for this export.')
    return stats

def finalize(staged,destination,marker,duration,fps):
    values=marker.read_text(encoding='utf-8').splitlines()
    if len(values)!=3:raise ValueError('Invalid export completion marker.')
    frames,width,height=map(int,values)
    if frames!=expected_frames(duration,fps) or not (0<width<=4096 and 0<height<=4096):raise ValueError('Incomplete video export.')
    if not staged.is_file() or staged.stat().st_size<100:raise ValueError('MP4 output is missing or incomplete.')
    with staged.open('rb') as f:
        if f.read(12)[4:8]!=b'ftyp':raise ValueError('Video output has no MP4 header.')
    os.replace(staged,destination)
    return dict(frames=frames,width=width+(width%2),height=height+(height%2),fps=fps,duration_ms=duration)

QUALITY_LABELS = {
    'high': 'High quality (recommended; widely compatible)',
    'sharp': 'Extra sharp (full color detail; limited player compatibility)',
    'lossless': 'Lossless RGB (very large; limited player compatibility)',
    'standard': 'Standard (smaller files; previous quality)',
}

def quality_encoder(root, encoder, quality):
    if quality not in QUALITY_LABELS:raise ValueError('Invalid export quality.')
    encoder=Path(encoder).resolve()
    if quality=='standard':return encoder
    proxy=root/'app'/'rpv_quality_encoder.exe'
    if not proxy.is_file():raise ValueError('Quality encoder helper is missing. Reinstall the v160 update.')
    if quality=='lossless':
        p=subprocess.run([str(encoder),'-hide_banner','-encoders'],capture_output=True,text=True,timeout=30,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if p.returncode or not re.search(r'(?m)^\s*[A-Z.]{6}\s+libx264rgb\s',p.stdout):raise ValueError('This FFmpeg build does not support lossless RGB. Choose another quality.')
    return proxy

def run_export(player,path,prepared,report,assets,dll,encoder,destination,duration,fps,with_audio,progress,start_offset=0,mode='fast',cancel=None,quality='high'):
    if type(start_offset) is not int or not 0<=start_offset<start_offset+duration<=report['duration_ms'] or mode not in ('fast','paced'):raise ValueError('Invalid export range or mode.')
    expected_frames(duration,fps)
    root=player.ROOT;proxy=quality_encoder(root,encoder,quality);run=root/'sessions'/('export-'+uuid.uuid4().hex);run.mkdir(parents=True)
    control=run/'control';control.mkdir();profile=run/'profiles';profile.mkdir();settings=run/'settings.json'
    destination=Path(destination).resolve();staged=destination.with_name('.rpv-export-'+uuid.uuid4().hex+'.mp4')
    if destination.suffix.lower()!='.mp4' or destination==path.resolve():raise ValueError('Choose an MP4 output file.')
    if (prepared/'clip.json').stat().st_size>player.read(root/'installed.json')['max_clip_bytes']:raise ValueError('Recording exceeds renderer feed limit.')
    audio=run/'effects.wav';stats={};marker=run/'done.txt'
    try:
        if with_audio:
            progress('Mixing recorded sound effects…');stats=audio_track(prepared,assets,audio,duration,start_offset)
        if cancel is not None and cancel.is_set():raise RuntimeError('Export cancelled. No output was saved.')
        native=player.legacy.baseline.make_settings(assets,'',profile);native['is_win_maximized']=True;native['fps']=30
        settings.write_text(json.dumps(native,indent=2),encoding='utf-8')
        env=player.legacy.environment(prepared,report,control)
        for k in list(env):
            if k.upper().startswith(('DOTNET_','CORECLR_','CUO_RPV_EXPORT')):env.pop(k,None)
        env.update(CUO_RPV_DOCKED='0',CUO_RPV_FILENAME='Exporting '+path.name,DOTNET_ROOT=str(dotnet_host().parent),DOTNET_MULTILEVEL_LOOKUP='0',DOTNET_CLI_TELEMETRY_OPTOUT='1',CUO_RPV_EXPORT='1',CUO_RPV_EXPORT_ENCODER=str(proxy),CUO_RPV_EXPORT_REAL_ENCODER=str(Path(encoder).resolve()),CUO_RPV_EXPORT_QUALITY=quality,CUO_RPV_EXPORT_OUTPUT=str(staged),CUO_RPV_EXPORT_DONE=str(marker),CUO_RPV_EXPORT_AUDIO=str(audio) if audio.is_file() else '',CUO_RPV_EXPORT_DURATION=str(duration),CUO_RPV_EXPORT_FPS=str(fps),CUO_RPV_EXPORT_START=str(start_offset),CUO_RPV_EXPORT_MODE=mode,CUO_RPV_EXPORT_PROGRESS=str(run/'progress.txt'),CUO_RPV_EXPORT_CANCEL=str(run/'cancel.txt'))
        env.pop('CUO_RPV_RESUME_MS',None)
        logpath=run/'export.log';progress('Starting native export; do not resize or seek.');import time
        begin=time.monotonic()
        with logpath.open('w',encoding='utf-8') as log:
            child=subprocess.Popen([str(dotnet_host()),str(dll),'-settings',str(settings),'-no_server_ping'],cwd=dll.parent,env=env,stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            cancelled_at=None
            while child.poll() is None:
                if cancel is not None and cancel.is_set():
                    (run/'cancel.txt').touch(exist_ok=True)
                    if cancelled_at is None:cancelled_at=time.monotonic()
                    if time.monotonic()-cancelled_at>15:
                        if os.name=='nt':subprocess.run(['taskkill','/PID',str(child.pid),'/T','/F'],capture_output=True,timeout=10,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                        if child.poll() is None:child.kill()
                        child.wait();break
                try:
                    pos,frames,total=map(int,(run/'progress.txt').read_text().splitlines())
                    if not 0<=frames<=total or total!=expected_frames(duration,fps):raise ValueError('Progress counters')
                    elapsed=max(.001,time.monotonic()-begin)
                    if pos<start_offset:progress(f'Preparing historical state: {format_time(pos)} / {format_time(start_offset)}')
                    else:progress(f'Encoding: {frames:,} / {total:,} frames ({frames/total:.1%}) • {frames/fps/elapsed:.2f}× overall speed')
                except (OSError,ValueError):pass
                time.sleep(.25)
            returncode=child.returncode
        if (cancel is not None and cancel.is_set()) or returncode or not marker.is_file():raise RuntimeError('Export cancelled or renderer failed. No output was saved. See '+str(logpath))
        result=finalize(staged,destination,marker,duration,fps);result['audio']=stats;result['log']=str(logpath);result['wall_seconds']=time.monotonic()-begin;result['start_ms']=start_offset;result['mode']=mode;result['quality']=quality;return result
    finally:
        staged.unlink(missing_ok=True);audio.unlink(missing_ok=True)
