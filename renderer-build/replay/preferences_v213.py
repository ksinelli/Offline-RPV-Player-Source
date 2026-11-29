"""Presentation preferences only; no playback cursor, packet state or video data."""
from pathlib import Path
import json, os, tempfile, re
from integration_v208 import Layout, SINGLETON

MARKER='viewer-layout-v213.txt'
def atomic_write(path,data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix='.prefs-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as out:out.write(data)
        os.replace(tmp,path)
    finally:Path(tmp).unlink(missing_ok=True)

def read_layout(path):
    try:
        with Path(path).open('rb') as f:raw=f.read(33001)
        if len(raw)>33000: return None
        head=raw.split(b'\n',1)[0]
        if not re.fullmatch(rb'[0-9]+(?:,[0-9]+){7}',head):return None
        result=Layout.read(path,int(head.split(b',')[-1]))
        return result if result.gumps is not None else None
    except (OSError,ValueError,TypeError,OverflowError):return None

def layout_bytes(layout, rows, duration):
    # Cursor deliberately set to zero, and duration is the current recording's.
    return (','.join(map(str,(layout.width,layout.height,layout.x,layout.y,layout.world_width,layout.world_height,0,duration)))+'\nGUMPS210'+''.join('\n'+','.join(map(str,e)) for e in rows)).encode('ascii')

def recording_path(root,identity):
    if not re.fullmatch('[0-9a-f]{64}',identity):raise ValueError('Invalid recording identity')
    return Path(root)/'layouts'/ (identity+'.txt')

def save_layout(root,identity,marker,duration):
    layout=read_layout(marker)
    if layout is None or layout.duration!=duration:return False
    atomic_write(recording_path(root,identity),layout_bytes(layout,layout.gumps,duration))
    atomic_write(Path(root)/'layout-default.txt',layout_bytes(layout,[e for e in layout.gumps if e[0] in SINGLETON],duration))
    return True

def restore_layout(root,identity,ctrl,duration):
    layout=read_layout(recording_path(root,identity))
    if layout is None:
        layout=read_layout(Path(root)/'layout-default.txt')
        if layout is None:return {}
        rows=[e for e in layout.gumps if e[0] in SINGLETON]
    else:rows=layout.gumps
    target=Path(ctrl)/'restore-layout-v213.txt'
    atomic_write(target,layout_bytes(layout,rows,duration))
    return {'CUO_RPV_LAYOUT_RESTORE_V213':str(target)}

def load_export(root):
    defaults={'width':'1920','height':'1080','fps':'30','quality':'extra-sharp'}
    try:
        with (Path(root)/'export-preferences.json').open('rb') as f: raw=f.read(8193)
        if len(raw)>8192:return defaults
        data=json.loads(raw)
        if not isinstance(data,dict):return defaults
        for key in ('width','height'):
            v=data.get(key)
            if type(v) is int and (640 if key=='width' else 480)<=v<=4096 and not v%2:defaults[key]=str(v)
        if type(data.get('fps')) is int and data['fps'] in (15,25,30,50,60):defaults['fps']=str(data['fps'])
        if data.get('quality') in ('standard','sharp','extra-sharp','full-color'):defaults['quality']=data['quality']
        folder=data.get('folder')
        if isinstance(folder,str) and Path(folder).is_dir():defaults['folder']=folder
    except (OSError,ValueError,TypeError):pass
    return defaults

def save_export(root,spec,output,viewer):
    old=load_export(root)
    payload={'width':int(old['width']) if viewer else spec.width,'height':int(old['height']) if viewer else spec.height,'fps':spec.fps,'quality':spec.quality,'folder':str(Path(output).parent)}
    atomic_write(Path(root)/'export-preferences.json',json.dumps(payload,indent=2).encode('utf-8'))
