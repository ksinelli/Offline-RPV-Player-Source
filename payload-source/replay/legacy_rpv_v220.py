"""Strict legacy RPV -> v4 structural bridge; original never modified.
Historical format reference: Razor-1, Core/Player.cs, Mobile.cs, Item.cs,
UOEntity.cs. Unknown v1 shard address represented by four zero bytes.
No game state inferred; ambiguous v3 skill layout rejected.
"""
import argparse,hashlib,json,struct,tempfile,zlib
from pathlib import Path
import calibration_rpv_reader_v185 as reader
from recording_preparation_v199 import read_recording

def convert_snapshot(world,version,skills):
    pos=0;out=bytearray();items=0;mobiles=0
    def copy(n):
        nonlocal pos
        if n<0 or pos+n>len(world):raise ValueError('Truncated snapshot field')
        b=world[pos:pos+n];out.extend(b);pos+=n;return b
    def string():
        nonlocal pos
        _,end=reader.read_dotnet_string(world,pos);copy(end-pos)
    def count():
        c=struct.unpack('<i',copy(4))[0]
        if not 0<=c<10000:raise ValueError('Bad object count')
        copy(4*c)
    def mobile():
        copy(18+3);string();copy(7);count()
    def item():
        copy(18+7);string();copy(4);count()
        if version<=2:out.extend(b'\x00'*4)
        else:
            rev=struct.unpack('<i',copy(4))[0]
            if rev:copy(struct.unpack('<H',copy(2))[0])
    mobile();copy(23);out.append(skills)
    for _ in range(skills):
        base,cap,val,lock=struct.unpack('<HHHB',copy(7))
        if max(base,cap,val)>2000 or lock>2:raise ValueError('Implausible recorded skill values')
    copy(15);out.append(8);copy(32)
    while pos<len(world):
        kind=copy(1)[0]
        if kind==1:mobile();mobiles+=1
        elif kind==0:item();items+=1
        else:raise ValueError('Invalid object discriminator')
    result=bytes(out);snap=reader.parse_world_snapshot({'format_version':4,'world':result})
    if not snap['snapshot_fully_decoded'] or snap['item_count']!=items or snap['other_mobile_count']!=mobiles:raise ValueError('Converted snapshot mismatch')
    return result,dict(skill_count=skills,item_count=items,other_mobile_count=mobiles)

def prepare_legacy(source,session):
    source=Path(source);session=Path(session);original=reader.read_bounded(source)
    if not original or original[0] not in (1,3):return source,{'policy':'unchanged'}
    ver=original[0]
    if len(original)<37 or hashlib.md5(original[17:]).digest()!=original[1:17]:raise ValueError('Invalid legacy RPV checksum')
    if ver==3:
        info=reader.inspect(source);raw=info['raw'];world=info['world'];offset=info['packet_data_offset'];prefix=raw[:offset-len(world)-4]
    else:
        raw=original[29:];_,i=reader.read_dotnet_string(raw,0);_,i=reader.read_dotnet_string(raw,i)
        if i+4>len(raw):raise ValueError('Missing legacy world length')
        wlen=reader.uint32(raw,i);offset=i+4+wlen
        if offset>len(raw):raise ValueError('Legacy snapshot extends beyond input')
        world=raw[i+4:offset];prefix=raw[:i]+b'\0'*4
    candidates=[]
    for skills in ([52] if ver==1 else range(49,55)):
        try:converted,details=convert_snapshot(world,ver,skills);candidates.append((converted,details))
        except (ValueError,struct.error,IndexError):pass
    if len(candidates)!=1:raise ValueError(f'Legacy snapshot layout ambiguous/invalid: {len(candidates)} candidates')
    converted,details=candidates[0];tape=raw[offset:];newraw=prefix+struct.pack('<I',len(converted))+converted+tape
    blocks=[]
    for at in range(0,len(newraw),65536):
        chunk=newraw[at:at+65536];c=zlib.compress(chunk);blocks.append(struct.pack('<II',len(c),len(chunk))+c)
    payload=original[17:29]+b''.join(blocks);out=b'\x04'+hashlib.md5(payload).digest()+payload
    folder=session/'legacy-converted-input';folder.mkdir(parents=True,exist_ok=True);dest=folder/source.name
    with dest.open('xb') as f:f.write(out)
    try:
        info,layout,p=read_recording(dest)
        if info['raw'][info['packet_data_offset']:]!=tape or info['world']!=converted:raise ValueError('Packet/delay or converted snapshot identity mismatch')
        if source.read_bytes()!=original:raise ValueError('Source changed during conversion')
        audit=dict(policy='legacy_structural_conversion',source_version=ver,effective_version=4,source_sha256=hashlib.sha256(original).hexdigest(),effective_sha256=hashlib.sha256(out).hexdigest(),packet_stream_sha256=hashlib.sha256(tape).hexdigest(),packet_stream_unchanged=True,source_unchanged=True,packet_count=len(p['events']),duration_ms=info['duration_ms'],container_item_length=layout,metadata_address_placeholder=ver==1,**details)
        return dest,audit
    except Exception:dest.unlink(missing_ok=True);raise

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);p.add_argument('output_directory',type=Path);args=p.parse_args();dest,a=prepare_legacy(args.source,args.output_directory);print(json.dumps(dict(output=str(dest),**a),indent=2))
if __name__=='__main__':main()
