"""Explicit one-time local prerequisite preparation. No downloads at playback time."""
import hashlib, json, os, platform, subprocess, sys, sysconfig, tempfile, urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parent

def digest(p):
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def fetch_native(root, opener=urllib.request.urlopen):
    manifest=json.loads((root/'native-dependencies.json').read_text())
    expected={'FAudio.dll','FNA3D.dll','SDL3.dll'}
    if set(manifest)!=expected: raise ValueError('Unexpected native dependency list')
    folder=root/'renderer'
    if folder.is_symlink() or not folder.is_dir(): raise ValueError('Invalid renderer directory')
    with tempfile.TemporaryDirectory(dir=folder) as td:
        pending=[]
        for name, spec in sorted(manifest.items()):
            target=folder/name
            if target.is_symlink(): raise ValueError('Linked native dependency: '+name)
            if target.exists():
                if digest(target)!=spec['sha256']: raise ValueError('Existing dependency differs; not overwriting '+name)
                continue
            print('Fetching',name,flush=True)
            url='https://raw.githubusercontent.com/ClassicUO/ClassicUO/ee79d7ebc1cc0e53ff84fe6cae17d389e2737f93/external/x64/'+name
            if spec['url']!=url: raise ValueError('Unexpected download URL')
            part=Path(td)/name
            with opener(url,timeout=60) as response, part.open('xb') as f:
                data=response.read(16*1024*1024+1)
                if len(data)>16*1024*1024: raise ValueError('Dependency exceeds download limit')
                f.write(data)
            if digest(part)!=spec['sha256']: raise ValueError('Downloaded hash mismatch: '+name)
            pending.append((part,target))
        for part,target in pending:
            # Never replace an existing file, even if it appeared during download.
            with target.open('xb') as f: f.write(part.read_bytes())
    return len(manifest)

def lock_name(version, implementation, target, free_threaded, bits):
    if (version not in ((3,13),(3,14),(3,15)) or implementation != 'cpython'
            or target != 'win-amd64' or free_threaded or bits != 64):
        raise ValueError('Use standard 64-bit Windows CPython 3.13, 3.14 or 3.15 (not free-threaded).')
    return f'runtime-requirements-{version[0]}.{version[1]}.txt'

def current_lock():
    return lock_name(sys.version_info[:2], sys.implementation.name,
                     sysconfig.get_platform(), bool(sysconfig.get_config_var('Py_GIL_DISABLED')),
                     64 if sys.maxsize > 2**32 else 32)

def probe():
    lock = current_lock()
    import tkinter, ensurepip, venv
    if not (ROOT/lock).is_file(): raise RuntimeError('Missing pinned dependency lock: '+lock)
    return lock

def main():
    lock = probe()
    local=Path(os.environ['LOCALAPPDATA'])
    runtime=local/'Offline RPV Player'/'release-1.0.0-beta.4-data'/'runtime'
    runtime.parent.mkdir(parents=True,exist_ok=True)
    python=runtime/'Scripts'/'python.exe'
    if not python.is_file():
        if runtime.exists() and not (runtime/'pyvenv.cfg').is_file():
            raise RuntimeError('Existing runtime folder is not a recognized virtual environment; not overwriting it.')
        subprocess.run([sys.executable,'-I','-m','venv',str(runtime)],check=True)
    # Use the existing environment's version, not the version of an unrelated base interpreter.
    check=subprocess.check_output([str(python),'-I',str(Path(__file__).resolve()),'--probe'],text=True).strip()
    if check not in {f'runtime-requirements-3.{n}.txt' for n in (13,14,15)}:
        raise RuntimeError('Unexpected virtual environment lock selection: '+check)
    if check != lock: print('Reusing existing compatible application environment:',check,flush=True)
    print('Using',check,flush=True)
    subprocess.run([str(python),'-I','-m','pip','--isolated','install','--index-url','https://pypi.org/simple','--only-binary=:all:','--require-hashes','--no-deps','--force-reinstall','--disable-pip-version-check','-r',str(ROOT/check)],check=True)
    subprocess.run([str(python),'-I','-c',"import tkinter,numpy,PIL; assert numpy.__version__=='2.5.5' and PIL.__version__=='13.0.0'; t=tkinter.Tk();t.withdraw();t.destroy()"],check=True)
    fetch_native(ROOT)
    print('Runtime and native dependency checks completed.')

if __name__=='__main__':
    if sys.argv[1:]==['--probe']:
        try: print(probe())
        except (ValueError,ImportError,RuntimeError) as exc:
            print(str(exc),file=sys.stderr);sys.exit(1)
    else: main()
