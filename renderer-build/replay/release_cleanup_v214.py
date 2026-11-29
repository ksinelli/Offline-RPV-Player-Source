"""Release-only session hygiene. Never recursively delete a session or user media."""
from pathlib import Path
import os, stat

COPY_DIRS=('legacy-converted-input','calibrated-input','movement-calibrated-input','effect-calibrated-input','clock-recovered-input')
MAX_LOG=2*1024*1024

def ordinary(path):
    try:
        s=Path(path).lstat()
        if stat.S_ISLNK(s.st_mode) or getattr(s,'st_file_attributes',0)&0x400:return None
        return s
    except OSError:return None

def fingerprint(path):
    s=ordinary(path)
    if s is None or not stat.S_ISREG(s.st_mode) or s.st_nlink!=1:return None
    return (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns)

def capture(session,source):
    """Capture only files produced by known preparation routes, before renderer launch."""
    session=Path(session);source=Path(source)
    if not all(ordinary(p) for p in (session,session.parent,session.parent.parent)):return ()
    if session.parent.name!='sessions' or not session.name.startswith('native-v210-integrated-'):return ()
    candidates=[session/'effective-packets.rpn']+[session/d/source.name for d in COPY_DIRS]
    rows=[]
    for p in candidates:
        if not ordinary(p.parent) or p.resolve()==source.resolve():continue
        f=fingerprint(p)
        if f is not None:rows.append((p,f))
    return tuple(rows)

def cleanup(rows):
    removed=0
    for p,expected in rows:
        try:
            if not ordinary(p.parent) or not ordinary(p.parent.parent):continue
            if fingerprint(p)!=expected:continue
            p.unlink();removed+=1
            if p.parent.name in COPY_DIRS:
                try:p.parent.rmdir()
                except OSError:pass
        except OSError:pass
    return removed

def compact_log(path):
    """Keep last 2 MiB of closed, successful logs; leave errors and active logs alone."""
    p=Path(path)
    if not ordinary(p.parent) or not ordinary(p.parent.parent):return False
    f=fingerprint(p)
    if f is None or f[2]<=MAX_LOG:return False
    try:
        with p.open('rb') as inp:
            inp.seek(-MAX_LOG,os.SEEK_END);inp.readline();tail=inp.read(MAX_LOG)
        if fingerprint(p)!=f:return False
        from preferences_v213 import atomic_write
        atomic_write(p,b'[Earlier diagnostic output omitted after successful session.]\n'+tail)
        return True
    except OSError:return False

def diagnostic_mode():return os.environ.get('RPV_PLAYER_DIAGNOSTICS')=='1'

def finish(rows,session):
    if diagnostic_mode():return
    cleanup(rows)
    compact_log(Path(session)/'native-preview.log')
    compact_log(Path(session)/'native-export-v208.log')

def friendly_error(details,action):
    lines=[s.strip() for s in str(details).splitlines() if s.strip()]
    last=lines[-1] if lines else ''
    lower=last.casefold()
    if 'fileexistserror' in lower:return 'The destination file already exists or changed after confirmation. Choose the destination again to confirm replacement. Existing files were not overwritten.'
    if 'permissionerror' in lower:return 'Windows denied access to a required file or folder. Check permissions and whether another program has the file open.'
    if 'no space' in lower or 'disk full' in lower or 'winerror 112' in lower:return 'The disk is full. Free some space or choose another destination.'
    if any(x in lower for x in ('rpv checksum','rpv version','truncated','rpv stop marker','rpv clock','clock discontinuity','packet layout','packet count')):
        return 'This recording could not be decoded reliably. It may be damaged or use an unsupported RPV format. The original file was not changed.'
    if 'renderer' in lower and ('missing' in lower or 'corrupt' in lower):return 'The installed renderer is missing or damaged. Reinstall Offline RPV Player.'
    if 'ffmpeg' in lower:return 'The video encoder could not start or complete the export. Check the installation and available disk space.'
    return f'{action} could not finish. The original recording was not changed. See the diagnostic log for details.'
