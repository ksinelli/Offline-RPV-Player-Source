"""Finalize private beta.3 assembly inputs from the matching GitHub build and Windows smoke report.
This never marks distribution approved. The old video-only encoder cannot be substituted.
Run with an extracted private-audio-encoder artifact and encoder-smoke.json.
"""
from pathlib import Path, PurePosixPath
import argparse, hashlib, json, shutil, os, subprocess, tarfile, gzip, zipfile, re, struct, tempfile
ROOT=Path(__file__).resolve().parent
SHA=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def tar_entries(path):
    result={}
    with tarfile.open(path, 'r:gz') as tar:
        for member in tar:
            p=PurePosixPath(member.name)
            if p.is_absolute() or '..' in p.parts: raise ValueError('Unsafe source archive path')
            if member.isdir():continue
            if not member.isfile() or member.name in result:raise ValueError('Unexpected archive entry: '+member.name)
            with tar.extractfile(member) as stream:
                result[member.name]=hashlib.file_digest(stream,'sha256').hexdigest()
    return result

def validate(artifact,report):
    exe=artifact/'bin/ffmpeg.exe'; src=artifact/'source-materials'
    with exe.open('rb') as f:
        if f.read(2)!=b'MZ':raise ValueError('Expected Windows executable')
        f.seek(60); offset=struct.unpack('<I',f.read(4))[0];f.seek(offset)
        if f.read(6)!=b'PE\0\0\x64\x86':raise ValueError('Expected Windows amd64 PE')
    h=SHA(exe); check=json.loads(report.read_text(encoding='utf-8-sig'))
    if check['exe_sha256']!=h:raise ValueError('Windows smoke report is for another binary')
    expected={(q,s,e) for q in ('standard','sharp','extra-sharp','full-color') for s,e in ((0,1000),(137,1234))}
    actual=set()
    for r in check['results']:
        q,s,e=r['quality'],r['start_ms'],r['end_ms']; actual.add((q,s,e))
        frames=((e-s)*30+999)//1000; samples=(e*44100+999)//1000-(s*44100+999)//1000
        if not r['video_packet_hashes_identical'] or r['video_packets']!=frames or r['input_samples']!=samples or abs(r['decoded_samples']-samples)>1024 or not .08<r['peak']<.4:
            raise ValueError('Windows encoder smoke check failed')
    if actual!=expected or len(check['results'])!=8:raise ValueError('Incomplete Windows encoder smoke results')
    with gzip.open(ROOT/'encoder-reference-source-entries.json.gz','rt') as f:reference=json.load(f)
    for name, entries in reference.items():
        if tar_entries(src/name)!=entries:raise ValueError('Pinned source content mismatch: '+name)
    build=src/'build_encoder_audio.sh'; config=set((src/'ffmpeg-config.mak').read_text(errors='replace').splitlines())
    for opt in ('CONFIG_AAC_ENCODER=yes','CONFIG_PCM_F32LE_DEMUXER=yes','CONFIG_PCM_F32LE_DECODER=yes','CONFIG_LIBX264_ENCODER=yes','CONFIG_MOV_MUXER=yes'):
        # FFmpeg's config.mak identifies MP4 as CONFIG_MP4_MUXER; allow either MOV/MP4 flag only for this test.
        if opt=='CONFIG_MOV_MUXER=yes' and 'CONFIG_MP4_MUXER=yes' in config:continue
        if opt not in config:raise ValueError('Missing required encoder configuration: '+opt)
    if 'CONFIG_NETWORK=yes' in config:raise ValueError('Network-enabled encoder not expected')
    for n in ('LICENSE.md','COPYING.GPLv2','COPYING.GPLv3','COPYING.LGPLv2.1','COPYING.LGPLv3','x264-COPYING','toolchain.txt','config.log','config.mak','ffmpeg-config.log','ffmpeg-config.mak','windows-imports.txt','SOURCE_SHA256SUMS.txt','build_encoder_audio.sh'):
        if not (src/n).is_file():raise ValueError('Missing source build material: '+n)
    binary_line=(artifact/'BINARY_SHA256SUMS.txt').read_text().strip().split()
    if len(binary_line)!=2 or binary_line!=[h,'bin/ffmpeg.exe']:raise ValueError('Encoder artifact hash mismatch')
    return exe,src,check

def finalize(artifact,report,dependencies,out):
    exe,src,check=validate(artifact,report)
    out=out.resolve()
    if out.exists():raise FileExistsError(out)
    shutil.copytree(ROOT,out,ignore=shutil.ignore_patterns('__pycache__'))
    P=out/'payload-source'; upstream=out/'upstream-source'; I=out/'installer'; D=out.parent/(out.name+'-binary-inputs')
    shutil.copytree(dependencies,D)
    if (D/'ffmpeg/ffmpeg.exe').exists():raise ValueError('Staged input must not include the old encoder')
    (D/'ffmpeg').mkdir(exist_ok=True);shutil.copyfile(exe,D/'ffmpeg/ffmpeg.exe')
    materials={p.name:SHA(p) for p in sorted(src.iterdir()) if p.is_file()}
    # Include the entire corresponding source build artifact and matching Windows evidence.
    archive=upstream/'encoder-corresponding-source.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
        for p in sorted(src.iterdir()):
            if p.is_file():z.write(p,'source-materials/'+p.name)
        z.write(report,'source-materials/encoder-smoke.json')
    encoder={'ffmpeg_sha256':SHA(exe),'source_revision':'74e4393595cf2b5857f0da925c4e0dd74ea306e5','x264_revision':'b35605ace3ddf7c1a5d67a2eb553f034aef41d55','build_recipe':'source-materials/build_encoder_audio.sh','license_expression':'GPL-3.0-or-later','source_archive_name':archive.name,'source_archive_sha256':SHA(archive),'source_material_sha256':materials,'windows_smoke_report_sha256':SHA(report),'manual_review_required':True,'public_distribution_approved':False}
    for p in (upstream/'encoder-source.json',P/'ffmpeg/licenses/encoder-source.json'):p.write_text(json.dumps(encoder,indent=2)+'\n')
    for name in ('LICENSE.md','COPYING.GPLv2','COPYING.GPLv3','COPYING.LGPLv2.1','COPYING.LGPLv3','x264-COPYING'):shutil.copyfile(src/name,P/'ffmpeg/licenses'/name)
    shutil.copyfile(report,out/'encoder-smoke.json')
    # Previous video-only build recipe is replaced by the actual audio-enabled recipe.
    tool=upstream/'tools';tool.mkdir(exist_ok=True)
    shutil.copyfile(src/'build_encoder_audio.sh',tool/'build_encoder_audio.sh')
    env=dict(os.environ,GOOS='windows',GOARCH='amd64',CGO_ENABLED='0',GOAMD64='v1')
    with tempfile.TemporaryDirectory() as td:
        temp=Path(td); wrappers={}
        for name,code in [('setup.exe','installer.go'),('Offline_RPV_Player.exe','release_runtime.go'),('Uninstall.exe','uninstaller.go')]:
            subprocess.run(['go','build','-trimpath','-ldflags=-H=windowsgui -s -w','-o',str(temp/name),code,'install_windows.go','install_safety.go'],cwd=I,env=env,check=True);wrappers[name]=SHA(temp/name)
    source={p.relative_to(P).as_posix():SHA(p) for p in sorted(P.rglob('*')) if p.is_file() and '__pycache__' not in p.parts}
    binary={p.relative_to(D).as_posix():SHA(p) for p in sorted(D.rglob('*')) if p.is_file()}
    expected=json.loads((out/'accepted-renderer-sha256.json').read_text())
    if any((binary if n.endswith('.dll') else source).get('renderer/'+n)!=h for n,h in expected.items()):raise ValueError('Accepted native renderer inputs changed')
    sources={p.name:SHA(p) for p in sorted(upstream.glob('*.zip'))}
    stub=wrappers.pop('setup.exe'); manifest=source|binary|wrappers
    data=dict(source_payload=source,external_binary_runtime_inputs=binary,source_archives=sources,wrapper_reference_hashes=wrappers,setup_stub_sha256=stub,payload_count=len(manifest))
    (out/'assembly-inputs.json').write_text(json.dumps(data,indent=2)+'\n');(out/'reference-payload-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print('Verified encoder and all staged inputs. Run:',f'python "{out/"assemble.py"}" "{D}" OUTPUT.exe')
    print('Private candidate only; Windows application acceptance and distribution review required.')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('artifact',type=Path);p.add_argument('smoke_report',type=Path);p.add_argument('binary_inputs',type=Path);p.add_argument('output_source',type=Path);a=p.parse_args();finalize(a.artifact.resolve(),a.smoke_report.resolve(),a.binary_inputs.resolve(),a.output_source)
