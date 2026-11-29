"""Development launch bridge. Existing v199 recording preparation stays authoritative."""
from pathlib import Path
from dataclasses import asdict
from export_pipeline import ExportSpec
import json,os,sys,subprocess,shutil

HERE=Path(__file__).resolve().parent

def request_from_environment():
    raw=os.environ.get('CUO_RPV_DEV_EXPORT_REQUEST')
    if not raw:raise ValueError('Development export request JSON path is required')
    request=json.loads(Path(raw).read_text(encoding='utf-8'))
    spec=ExportSpec(**request['spec']);output=Path(request['output']).resolve()
    if output.suffix.lower()!='.mp4' or output.exists():raise ValueError('Output must be a new MP4 path')
    ffmpeg=shutil.which(request.get('ffmpeg','ffmpeg'))
    if not ffmpeg:raise FileNotFoundError('FFmpeg not found')
    return spec,output,ffmpeg

def configure(env,session,settings,request):
    spec,output,ffmpeg=request
    session=Path(session).resolve();settings=Path(settings).resolve()
    if settings.parent!=session:raise ValueError('Export settings must be session-local')
    if env.get('CUO_RPV_OFFLINE')!='1' or env.get('CUO_RPV_NATIVE_PACKET_EXPERIMENT')!='1':raise ValueError('Offline native preparation required')
    for key in ('CUO_RPV_BOOTSTRAP','CUO_RPV_CLIP','CUO_RPV_NATIVE_TAPE'):
        if not Path(env.get(key,'')).is_file():raise FileNotFoundError(key)
    manifest=session/'export-spec.json';manifest.write_text(json.dumps(asdict(spec),indent=2)+'\n',encoding='utf-8')
    profile=json.loads(settings.read_text(encoding='utf-8'));profile['is_win_maximized']=False
    settings.write_text(json.dumps(profile,indent=2),encoding='utf-8')
    revised={k:v for k,v in env.items() if not k.upper().startswith('CUO_RPV_LAYOUT_')}
    revised.update(CUO_RPV_DOCKED='0',CUO_RPV_CONTROL='',CUO_RPV_EXPORT_MANIFEST=str(manifest),
                   CUO_RPV_EXPORT_PYTHON=sys.executable,CUO_RPV_EXPORT_ENCODER=str(HERE/'export_pipeline.py'),
                   CUO_RPV_EXPORT_OUTPUT=str(output),CUO_RPV_EXPORT_FFMPEG=str(ffmpeg),
                   CUO_RPV_REFERENCE_TRACE_V184='0',CUO_RPV_VERBOSE_STEPS='0')
    # Keep v193 animation evidence and v194 continuity enabled; they affect state.
    return revised

def launch(cmd,cwd,env,session,request,report):
    spec,output,_=request;log=Path(session)/'native-export-v202.log'
    report('Experimental video-only export starting; see '+str(log))
    with log.open('wb') as stream:
        child=subprocess.Popen(cmd,cwd=cwd,env=env,stdout=stream,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        try: code=child.wait()
        except KeyboardInterrupt:
            Path(env['CUO_RPV_EXPORT_MANIFEST']+'.cancel').touch()
            try:child.wait(timeout=8)
            except subprocess.TimeoutExpired:child.kill();child.wait()
            raise
    # Completion must come from the worker, not merely a successful native process exit.
    # Scan without reading the entire potentially large native log into memory.
    complete=False
    with log.open('rb') as stream:
        for line in stream:
            if line.startswith(f'RPV EXPORT202 COMPLETE frames={spec.frame_count} '.encode()):complete=True
    if code or not complete or not output.is_file():raise RuntimeError('Native export incomplete; see '+str(log))
    report('Export completed: '+str(output))
    return session,False
