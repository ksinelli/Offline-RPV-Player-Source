#!/usr/bin/env python3
"""Export Razor RPV v4 timed packets into a simple transport for a future renderer.

Output format RPT1 (little endian): magic 'RPT1'; uint32 duration_ms; uint32 count;
then count records [uint32 time_ms][uint16 packet_len][packet bytes].
Use this as a *data exchange* only, not as a claim of a working ClassicUO adapter.
"""
import argparse
from pathlib import Path
import struct
from rpv_inspector import inspect,parse_events


def export(input_file,output_file):
    info=inspect(input_file)
    if not info['md5_valid']:
        raise ValueError('RPV checksum invalid')
    res=parse_events(info)
    if not res['complete']:
        raise ValueError(f'Incomplete RPV decode: {res["error"]}')
    with Path(output_file).open('wb') as f:
        f.write(struct.pack('<4sII',b'RPT1',info['duration_ms'],len(res['events'])))
        for e in res['events']:
            p=info['raw'][e['raw_offset']:e['raw_offset']+e['packet_size']]
            f.write(struct.pack('<IH',e['time_ms'],len(p)))
            f.write(p)
    return len(res['events'])


def validate(path):
    buf=Path(path).read_bytes()
    if len(buf)<12:raise ValueError('Short tape header')
    magic,duration,count=struct.unpack_from('<4sII',buf)
    if magic!=b'RPT1':raise ValueError('Incorrect magic')
    pos=12;prev=-1
    for ix in range(count):
        if pos+6>len(buf):raise ValueError('Truncated record')
        t,n=struct.unpack_from('<IH',buf,pos)
        pos+=6
        if n<1 or pos+n>len(buf):raise ValueError(f'Invalid length for packet {ix}')
        if t<prev:raise ValueError('Timestamps not sorted')
        prev=t;pos+=n
    if pos!=len(buf):raise ValueError('Trailing tape bytes')
    return {'packet_count':count,'duration_ms':duration,'last_packet_time_ms':prev,'bytes':len(buf)}

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('input');ap.add_argument('output')
    a=ap.parse_args();n=export(a.input,a.output)
    print('Exported',n,'packets; verified:',validate(a.output))
