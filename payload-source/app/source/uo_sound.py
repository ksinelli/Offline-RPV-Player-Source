"""Offline Ultima Online sound effect extraction and timing (prototype v0.5).

Reads legacy soundidx.mul/sound.mul and soundLegacyMUL.uop records, and mixes
0x54 packet-triggered effects into 16-bit mono 22050 Hz WAV. No music is read.

REQUIRES externally obtained game data. The 40-byte legacy record name and
22050 Hz/16-bit/mono assumptions are documented, but UOP variants and precise
client attenuation are not yet validated against a live classic client.
"""
from __future__ import annotations
from array import array
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from io import BytesIO
import csv
import json
import math
import struct
import sys
import wave

try:
    import numpy as np
except ImportError:
    np = None

from uo_assets import UopArchive
from offline_rpv import WorldState

RATE = 22050


@dataclass(frozen=True)
class SoundEvent:
    time_ms: int
    sound_id: int
    flags: int
    x: int
    y: int
    z: int
    player_x: int
    player_y: int
    player_z: int


def decode_sound_packet(p: bytes, t_ms: int, listener: tuple[int, int, int]) -> SoundEvent:
    """Standard 12-byte server->client sound-effect packet (0x54)."""
    if len(p) != 12 or p[0] != 0x54:
        raise ValueError('Expected a 12-byte 0x54 sound packet')
    flags = p[1]
    sound_id = struct.unpack_from('>H', p, 2)[0]
    x, y, z = struct.unpack_from('>HHh', p, 6)
    return SoundEvent(t_ms, sound_id, flags, x, y, z, *listener)


def extract_sound_events(info: dict, parsed: dict, start_ms: int = 0, end_ms: int | None = None) -> list[SoundEvent]:
    """Track listener position by replaying timestamped packets, not OBS frames."""
    if end_ms is None: end_ms = info['duration_ms']
    world = WorldState(info['world'])
    raw = info['raw']
    events = []
    for rec in parsed['events']:
        t = rec['time_ms']
        if t >= end_ms: break
        p = raw[rec['raw_offset']:rec['raw_offset'] + rec['packet_size']]
        world.apply(p, t)
        if p[0] == 0x54 and start_ms <= t < end_ms:
            loc = world.player
            events.append(decode_sound_packet(p, t, (loc.x, loc.y, loc.z)))
    return events


def _parse_legacy_sound(data: bytes) -> tuple[str, bytes]:
    """Parse UO-style sound record: 40-byte ASCII name followed by PCM.

    Some asset tools store a WAV stream instead of raw PCM. Accept RIFF only
    when its stated format matches; never guess audio format from random data.
    """
    if len(data) <= 40: raise ValueError('Short sound record')
    name = data[:40].split(b'\x00',1)[0].decode('latin1','replace').strip()
    pcm = data[40:]
    if pcm.startswith(b'RIFF'):
        with wave.open(BytesIO(pcm), 'rb') as f:
            if (f.getnchannels(), f.getsampwidth(), f.getframerate(), f.getcomptype()) != (1,2,RATE,'NONE'):
                raise ValueError('Unsupported RIFF sample parameters')
            pcm = f.readframes(f.getnframes())
    if len(pcm)%2:
        # Ignore the occasional padding byte at the tail; never discard a full sample.
        pcm=pcm[:-1]
    if not pcm: raise ValueError('Empty PCM data')
    return name,pcm


class SoundBank:
    """Lazy sound reader. UOP lookup pattern is provisional until real-data QA."""
    def __init__(self, root: Path):
        self.root = Path(root)
        self.mode = None
        self.idx = self.mul = self.uop = None
        if (self.root/'soundidx.mul').is_file() and (self.root/'sound.mul').is_file():
            self.mode='MUL'
            self.idx=(self.root/'soundidx.mul').open('rb')
            self.mul=(self.root/'sound.mul').open('rb')
            self.size=(self.root/'sound.mul').stat().st_size
        elif (self.root/'soundLegacyMUL.uop').is_file():
            self.mode='UOP'
            self.uop=UopArchive(self.root/'soundLegacyMUL.uop')
        else:
            raise FileNotFoundError(f'No soundidx.mul + sound.mul or soundLegacyMUL.uop in {root}')

    @lru_cache(maxsize=256)
    def get(self, sound_id: int) -> tuple[str,bytes] | None:
        if sound_id<0 or sound_id>65535:return None
        if self.mode=='MUL':
            self.idx.seek(sound_id*12)
            rec=self.idx.read(12)
            if len(rec)!=12:return None
            off,length,_=struct.unpack('<iii', rec)
            if off<0 or length<=40 or length>4_000_000 or off+length>self.size:return None
            self.mul.seek(off)
            data=self.mul.read(length)
        else:
            # UOP virtual pathname is the likely ClassicUO convention.
            # Real EA sample validation remains a required milestone.
            data=self.uop.get(f'build/soundlegacymul/{sound_id:08d}.dat')
            if data is None:return None
        return _parse_legacy_sound(data)

    def close(self):
        if self.idx:self.idx.close()
        if self.mul:self.mul.close()

    def __enter__(self):return self
    def __exit__(self, *exc):self.close()


def approximate_gain(evt: SoundEvent) -> float:
    """Distance attenuation for prototype; NOT claimed identical to legacy UO.

    The 0x54 volume word is zero in this actual recording, so it is not a
    useful direct gain multiplier. Position (0,0) is treated as global sound.
    """
    if evt.x==0 and evt.y==0:return 0.65
    distance=max(abs(evt.player_x-evt.x),abs(evt.player_y-evt.y))
    if distance>=18:return 0.0
    return .65*max(0.0,1.0-distance/18.0)


def mix_sounds(events: list[SoundEvent], bank: SoundBank, wav_path: Path,
               start_ms:int, end_ms:int, use_attenuation:bool=True) -> dict:
    """Overlay timed effects, with peak-safe clipping, and write PCM WAV.

    All data comes from 0x54 + asset bank. Does not read MIDI/MP3/music files,
    0x6D music events, or OBS audio. Sound flags 0 are omitted as ambient.
    """
    if end_ms <= start_ms: raise ValueError('end_ms must be after start_ms')
    sample_count = math.ceil((end_ms-start_ms)*RATE/1000)
    # NumPy's vectorized sample addition makes a complete 15-minute replay
    # practical. Pure Python is kept for short diagnostics and older machines.
    if np is None and sample_count > RATE*60:
        raise RuntimeError('Long audio export requires NumPy: py -m pip install numpy')
    mix = np.zeros(sample_count, dtype=np.int32) if np is not None else array('i',[0])*sample_count
    stats={'events':len(events),'mixed':0,'missing_asset':0,'invalid_asset':0,
           'ambient_skipped':0,'too_far':0,'clipped_samples':0,
           'sample_rate':RATE,'start_ms':start_ms,'end_ms':end_ms,
           'unique_sound_ids':len(set(e.sound_id for e in events))}
    for event in events:
        if event.flags==0:
            stats['ambient_skipped']+=1;continue
        gain=approximate_gain(event) if use_attenuation else .65
        if gain==0:
            stats['too_far']+=1;continue
        try:record=bank.get(event.sound_id)
        except (ValueError,OSError,NotImplementedError):
            stats['invalid_asset']+=1;continue
        if record is None:
            stats['missing_asset']+=1;continue
        _,pcm=record
        if np is None:
            samples=array('h');samples.frombytes(pcm)
            if sys.byteorder != 'little':samples.byteswap()
        else:
            samples=None
        base=round((event.time_ms-start_ms)*RATE/1000)
        # An effect that began before an excerpt may continue into it. Start
        # with the appropriate part of the sample instead of dropping it.
        source_start=max(0,-base)
        dest_start=max(0,base)
        pcm_length=len(pcm)//2 if np is not None else len(samples)
        overlap=min(pcm_length-source_start,sample_count-dest_start)
        if overlap<=0:continue
        if np is not None:
            # Round to nearest-even, matching Python's round() semantics.
            vals=np.frombuffer(pcm, dtype='<i2',count=overlap,offset=source_start*2)
            gain_samples=np.rint(vals.astype(np.float64)*gain).astype(np.int32)
            mix[dest_start:dest_start+overlap]+=gain_samples
        else:
            for j in range(overlap):
                mix[dest_start+j]+=round(samples[source_start+j]*gain)
        stats['mixed']+=1
    wav_path=Path(wav_path);wav_path.parent.mkdir(parents=True,exist_ok=True)
    # Chunked writing avoids generating an additional whole-video PCM buffer.
    with wave.open(str(wav_path),'wb') as out:
        out.setnchannels(1);out.setsampwidth(2);out.setframerate(RATE)
        for a in range(0,sample_count,131072):
            if np is not None:
                region=mix[a:a+131072]
                stats['clipped_samples']+=int(np.count_nonzero((region>32767)|(region<-32768)))
                out.writeframesraw(np.clip(region,-32768,32767).astype('<i2').tobytes())
            else:
                short=array('h')
                for v in mix[a:a+131072]:
                    if v>32767: v=32767;stats['clipped_samples']+=1
                    elif v<-32768:v=-32768;stats['clipped_samples']+=1
                    short.append(v)
                if sys.byteorder!='little':short.byteswap()
                out.writeframesraw(short.tobytes())
    return stats


def write_event_csv(path:Path,events:list[SoundEvent]):
    path=Path(path)
    with path.open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=list(SoundEvent.__dataclass_fields__))
        w.writeheader()
        for e in events:w.writerow(e.__dict__)
