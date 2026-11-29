#!/usr/bin/env python3
"""Lossless, read-only Razor packet transport for an experimental ClassicUO native dispatcher.

RPN1 stores *every* recorded packet, byte-for-byte, alongside its original
absolute timestamp and original packet-stream index. The Razor SaveState
snapshot is not reconstructed here; ClassicUO's existing offline bootstrap
will supply the initial world until a native SaveState loader is implemented.

Binary layout, little endian:
 header: <4sIQQ32s32s32s> magic, version=1, duration_ms, count,
         SHA256(original RPV), SHA256(Razor snapshot), SHA256(record payload)
 records: <QIBB> time_ms, packet_len, offset_to_payload(1 or 3), reserved=0;
          followed by the complete original packet bytes.
"""
from __future__ import annotations
import argparse, collections, hashlib, json, os, struct, sys
from pathlib import Path

MAGIC=b'RPN1'
HEADER=struct.Struct('<4sIQQ32s32s32s')
RECORD=struct.Struct('<QIBB')
MAX_PACKET=65535


def sha(data):return hashlib.sha256(data).digest()


def make_tape(rpv: Path, dest: Path, inspector_path: Path | None = None) -> dict:
    # inspector_path remains accepted for historical callers, but cannot change the parser.
    from recording_preparation_v199 import read_recording
    from calibration_rpv_reader_v185 import VARIABLE
    rpv=Path(rpv).resolve(); dest=Path(dest).resolve()
    info,container_length,result=read_recording(rpv)
    events=result['events']; raw=info['raw']; offset=info['packet_data_offset']
    if len(events)>2_000_000:raise ValueError('Recording exceeds supported event count')
    if not 0<=info['duration_ms']<=2**63-1:raise ValueError('Invalid recording duration')
    payload=bytearray();counts=collections.Counter();prev=-1
    for i,e in enumerate(events):
        tm=e['time_ms']; st=e['raw_offset'];length=e['packet_size']
        packet=raw[st:st+length]; op=packet[0]
        if len(packet)!=length or not 1<=length<=MAX_PACKET:
            raise ValueError(f'Invalid packet length at index {i}')
        if tm<prev or tm>info['duration_ms']:raise ValueError(f'Invalid packet timing at index {i}')
        prefix=3 if op in VARIABLE else 1
        if prefix==3 and (len(packet)<3 or int.from_bytes(packet[1:3],'big')!=length):
            raise ValueError(f'Invalid variable packet length at index {i}')
        payload.extend(RECORD.pack(tm,length,prefix,0));payload.extend(packet)
        counts[f'0x{op:02X}']+=1;prev=tm
    # A new temporary target prevents leaving an apparently valid partial tape.
    rpvdigest=hashlib.sha256(rpv.read_bytes()).digest()
    head=HEADER.pack(MAGIC,1,info['duration_ms'],len(events),rpvdigest,sha(info['world']),sha(payload))
    dest.parent.mkdir(parents=True,exist_ok=True)
    temp=dest.with_name(dest.name+'.partial')
    try:
        with temp.open('wb') as output:output.write(head);output.write(payload)
        validate_tape(temp)
        os.replace(temp,dest)
    finally:temp.unlink(missing_ok=True)
    return {'format':'RPN1','source_name':rpv.name,'source_sha256':rpvdigest.hex(),
            'snapshot_sha256':sha(info['world']).hex(),'packet_payload_sha256':sha(payload).hex(),
            'duration_ms':info['duration_ms'],'packet_count':len(events),
            'first_packet_ms':events[0]['time_ms'] if events else None,
            'last_packet_ms':prev if events else None,
            'tape_size_bytes':dest.stat().st_size,'packet_types':dict(sorted(counts.items())),
            'native_handlers_executed':False, 'classicuo_rendered':False,
            'source_unchanged':True,
            'timestamp_policy':('validated_clock_recovery' if info.get('timing_recovery') else 'original_recorded_delays'),
            'timing_recovery':info.get('timing_recovery'), 'container_item_length':container_length}


def validate_tape(filename: Path, expected_rpv_sha: str | None = None) -> dict:
    data=Path(filename).read_bytes()
    if len(data)<HEADER.size:raise ValueError('Short RPN1 header')
    magic,ver,duration,count,rpvdigest,snapshotdigest,digest=HEADER.unpack_from(data)
    if magic!=MAGIC or ver!=1:raise ValueError('Unrecognized RPN1 tape version')
    if count>2_000_000 or duration>2**63-1:raise ValueError('Invalid recording timeline')
    if expected_rpv_sha and rpvdigest.hex()!=expected_rpv_sha.lower():raise ValueError('Source SHA256 mismatch')
    if sha(data[HEADER.size:])!=digest:raise ValueError('Recorded packet payload SHA256 mismatch')
    pos=HEADER.size; last=-1; types=collections.Counter()
    for i in range(count):
        if pos+RECORD.size>len(data):raise ValueError(f'Truncated packet record {i}')
        t,n,offset,res=RECORD.unpack_from(data,pos);pos+=RECORD.size
        if not 1<=n<=MAX_PACKET or offset not in (1,3) or res or t<last or t>duration or pos+n>len(data):
            raise ValueError(f'Invalid record {i}')
        pkt=data[pos:pos+n]
        if offset==3 and (n<3 or int.from_bytes(pkt[1:3],'big')!=n):raise ValueError('Bad variable packet')
        types[pkt[0]]+=1;pos+=n;last=t
    if pos!=len(data):raise ValueError('Trailing bytes in tape')
    return {'duration_ms':duration,'packet_count':count,'last_packet_ms':last,'source_sha256':rpvdigest.hex(),
            'snapshot_sha256':snapshotdigest.hex(),'payload_sha256':digest.hex(),'packet_types':dict(sorted((f'0x{k:02X}',v) for k,v in types.items()))}


def main():
    p=argparse.ArgumentParser(description='Extract original RPV packets without modifying them')
    p.add_argument('rpv',type=Path);p.add_argument('tape',type=Path)
    p.add_argument('--inspector',type=Path,help='Deprecated; bundled parser is always used')
    p.add_argument('--report',type=Path)
    a=p.parse_args();report=make_tape(a.rpv,a.tape,a.inspector)
    if a.report:a.report.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,indent=2))
if __name__=='__main__':main()
