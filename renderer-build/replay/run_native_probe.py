import json,os,shutil,subprocess,struct,math
from pathlib import Path

def run(root, native_out, work, dotnet, log):
    root,native_out,work=map(Path,(root,native_out,work))
    out=work/'native-mix-probe';out.mkdir()
    with log.open('a',encoding='utf-8') as f:
        subprocess.run([str(dotnet),'build',str(root/'NativeMixProbe.csproj'),'-o',str(out),'-p:FnaAssembly='+str(native_out/'FNA.dll'),'--nologo','-v','minimal'],cwd=work,stdout=f,stderr=subprocess.STDOUT,check=True)
        for name in ('FAudio.dll','FNA3D.dll','SDL3.dll'):
            shutil.copyfile(native_out/name,out/name)
        pcm=out/'probe.f32';env={**os.environ,'CUO_RPV_EXPORT_NATIVE_PCM':str(pcm)}
        subprocess.run([str(dotnet),str(out/'NativeMixProbe.dll')],cwd=out,env=env,stdout=f,stderr=subprocess.STDOUT,check=True,timeout=60)
    m=json.loads(Path(str(pcm)+'.json').read_text());rate=m['rate'];channels=m['channels'];frames=m['frames'];data=pcm.read_bytes()
    if frames!=rate or len(data)!=rate*channels*4:raise ValueError('Invalid probe sample count')
    samples=[x[0] for x in struct.iter_unpack('<f',data)]
    if any(not math.isfinite(x) for x in samples):raise ValueError('Invalid PCM samples')
    pre=max(abs(x) for x in samples[:rate*channels//20]);peak=max(abs(x) for x in samples)
    first=next((i//channels for i,x in enumerate(samples) if abs(x)>0.001),-1)
    if pre>0.001 or peak<0.005 or not int(rate*0.095)<=first<=int(rate*0.15):raise ValueError(f'Probe onset/level mismatch: {first}, {pre}, {peak}')
    return dict(m,peak=peak,first_nonzero_frame=first,probe_passed=True)
