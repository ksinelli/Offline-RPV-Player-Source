"""Assemble the 1.0.0 installer from exact source payload and separately supplied dependency files."""
import argparse, hashlib, json, os, shutil, subprocess, tempfile, zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent

def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def validated(root, entries):
    root=root.resolve()
    result={}
    for name, expected in entries.items():
        path=root/name
        if not path.resolve().is_relative_to(root) or path.is_symlink() or not path.is_file() or sha(path)!=expected:
            raise ValueError(f'Missing or mismatched input: {name}')
        result[name]=path
    return result

def assemble(dependencies, output):
    m=json.loads((ROOT/'assembly-inputs.json').read_text())
    files=validated(ROOT/'payload-source',m['source_payload'])
    files.update(validated(dependencies,m['external_binary_runtime_inputs']))
    validated(ROOT/'upstream-source',m['source_archives'])
    output=output.resolve()
    if output.exists():raise FileExistsError(output)
    go=shutil.which('go')
    if not go:raise RuntimeError('Go toolchain required')
    env=dict(os.environ,GOOS='windows',GOARCH='amd64',CGO_ENABLED='0',GOAMD64='v1')
    with tempfile.TemporaryDirectory() as td:
        temp=Path(td)
        for name,src in [('setup.exe','installer.go'),('Offline_RPV_Player.exe','release_runtime.go'),('Uninstall.exe','uninstaller.go')]:
            subprocess.run([go,'build','-trimpath','-ldflags=-H=windowsgui -s -w','-o',str(temp/name),src,'install_windows.go','install_safety.go',*(['automatic_runtime.go','repair_manifest.go'] if src=='installer.go' else [])],cwd=ROOT/'installer',env=env,check=True)
        for name in m['wrapper_reference_hashes']:files[name]=temp/name
        result={n:sha(p) for n,p in sorted(files.items())}
        if len(result)!=m['payload_count']:raise ValueError('Unexpected payload count')
        setup=temp/'candidate.exe';shutil.copyfile(temp/'setup.exe',setup)
        with zipfile.ZipFile(setup,'a',compression=zipfile.ZIP_DEFLATED,compresslevel=1) as z:
            for n,p in sorted(files.items()):z.writestr(n,p.read_bytes())
            z.writestr('release-manifest.json',json.dumps(result,indent=2))
        with zipfile.ZipFile(setup) as z:
            if z.testzip() is not None or set(z.namelist())!=set(result)|{'release-manifest.json'} or any(hashlib.sha256(z.read(n)).hexdigest()!=h for n,h in result.items()):raise ValueError('Assembly integrity failure')
        with output.open('xb') as dst,setup.open('rb') as src:shutil.copyfileobj(src,dst)
        return {'payload_count':len(result),'reference_wrapper_matches':{n:result[n]==h for n,h in m['wrapper_reference_hashes'].items()},'reference_stub_matches':sha(temp/'setup.exe')==m['setup_stub_sha256'],'assembled_sha256':sha(output),'public_distribution_approved':False}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('dependencies',type=Path);p.add_argument('output',type=Path);a=p.parse_args();print(json.dumps(assemble(a.dependencies,a.output),indent=2))
