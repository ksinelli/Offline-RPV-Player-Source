"""Neutralize only the CodeView RSDS PDB path of an unsigned managed PE.
Preserves file length, debug GUID/age, all other bytes, CLR IL and resources.
Run on a COPY of a rebuilt renderer DLL; never on a signed binary.
"""
import hashlib, struct, sys
from pathlib import Path

def scrub(path):
    old=path.read_bytes(); b=bytearray(old)
    u16=lambda x:struct.unpack_from('<H',old,x)[0]
    u32=lambda x:struct.unpack_from('<I',old,x)[0]
    p=u32(0x3c); o=p+24
    if old[:2]!=b'MZ' or old[p:p+4]!=b'PE\0\0': raise ValueError('Not PE')
    magic=u16(o)
    if magic not in (0x10b,0x20b): raise ValueError('Unknown PE format')
    d=o+(112 if magic==0x20b else 96); sh=o+u16(p+20)
    secs=[struct.unpack_from('<IIII',old,sh+40*i+8) for i in range(u16(p+6))]
    def rva(a): return next(raw+a-va for vs,va,sz,raw in secs if va<=a<va+sz)
    dr,ds=struct.unpack_from('<II',old,d+6*8); cert=struct.unpack_from('<II',old,d+4*8); clr,cs=struct.unpack_from('<II',old,d+14*8)
    if cert!=(0,0) or not clr or u32(rva(clr)+16)&8 or u32(o+64)!=0: raise ValueError('Signed, checksummed or non-managed PE; refusing')
    if not dr or ds%28: raise ValueError('Missing/invalid debug directory')
    ranges=[]
    for x in range(rva(dr),rva(dr)+ds,28):
        _,_,_,_,t,s,addr,off=struct.unpack_from('<IIHHIIII',old,x)
        if t!=2: continue
        if s<25 or off!=rva(addr) or off+s>len(old) or old[off:off+4]!=b'RSDS': raise ValueError('Unknown CodeView entry')
        start=off+24; end=off+s
        orig=old[start:end].split(b'\0',1)[0]
        if not orig.lower().endswith(b'.pdb'): raise ValueError('Unexpected PDB path')
        name=orig.replace(b'\\',b'/').rsplit(b'/',1)[-1]
        b[start:end]=name+b'\0'*(end-start-len(name))
        ranges.append((start,end,name.decode('ascii')))
    if len(ranges)!=1: raise ValueError('Expected exactly one CodeView entry')
    a,z,name=ranges[0]
    if old[:a]!=b[:a] or old[z:]!=b[z:] or len(old)!=len(b): raise ValueError('Unexpected mutation')
    path.write_bytes(b)
    return {'file':path.name,'old_sha256':hashlib.sha256(old).hexdigest(),'new_sha256':hashlib.sha256(b).hexdigest(),'offset':a,'length':z-a,'relative_pdb':name,'outside_range_identical':True,'file_size_unchanged':True}

if __name__=='__main__':
    import json
    print(json.dumps([scrub(Path(p)) for p in sys.argv[1:]],indent=2))
