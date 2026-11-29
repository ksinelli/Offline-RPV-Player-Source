"""Synthetic malformed-container tests, using no historical recordings."""
import hashlib
from contextlib import nullcontext
import importlib.util
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import zlib
import calibration_rpv_reader_v185 as native

spec = importlib.util.spec_from_file_location('legacy_inspector_bounds', Path(__file__).resolve().parents[1]/'legacy/app/source/rpv_inspector.py')
legacy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(legacy)


def block(data, declared=None):
    compressed = zlib.compress(data)
    return struct.pack('<II',len(compressed),len(data) if declared is None else declared)+compressed


def recording(*blocks):
    payload = struct.pack('<QI',0,200)+b''.join(blocks)
    return b'\x04'+hashlib.md5(payload).digest()+payload


# Two empty .NET strings, IP bytes, world length, then two ping packets.
RAW = bytes(10)+struct.pack('<I',100)+b'\x73\x01'+struct.pack('<I',100)+b'\x73\x02'+bytes(4)+b'\xff'


class Bounds(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'synthetic.rpv'

    def reject(self,data,**limits):
        self.path.write_bytes(data)
        for reader in (native,legacy):
            with self.subTest(reader=reader.__name__), (patch.multiple(reader,**limits) if limits else nullcontext()), self.assertRaises(reader.FormatError):
                reader.inspect(self.path)

    def test_valid_multiblock_and_clock(self):
        self.path.write_bytes(recording(block(RAW[:12]),block(RAW[12:])))
        for reader in (native,legacy):
            info=reader.inspect(self.path);parsed=reader.parse_events(info)
            self.assertEqual(info['raw'],RAW);self.assertTrue(info['md5_valid'])
            self.assertTrue(parsed['complete']);self.assertEqual([e['time_ms'] for e in parsed['events']],[100,200])

    def test_file_limit(self):self.reject(recording(block(RAW)),MAX_FILE_BYTES=40)
    def test_expansion_limit(self):self.reject(recording(block(b'A'*100_000,1)))
    def test_total_expansion(self):self.reject(recording(block(RAW[:12]),block(RAW[12:])),MAX_RAW_BYTES=20)
    def test_block_limit(self):self.reject(recording(block(RAW[:12]),block(RAW[12:])),MAX_BLOCKS=1)
    def test_truncated_zlib(self):
        compressed=zlib.compress(RAW)[:-1]
        self.reject(recording(struct.pack('<II',len(compressed),len(RAW))+compressed))
    def test_trailing_zlib(self):
        compressed=zlib.compress(RAW)+b'trailing'
        self.reject(recording(struct.pack('<II',len(compressed),len(RAW))+compressed))
    def test_metadata_truncated(self):self.reject(recording(block(bytes(2))))
    def test_event_limit_and_missing_delay(self):
        self.path.write_bytes(recording(block(RAW)))
        for reader in (native,legacy):
            info=reader.inspect(self.path)
            with patch.object(reader,'MAX_EVENTS',1),self.assertRaises(reader.FormatError):reader.parse_events(info)
            with self.assertRaises(reader.FormatError):reader.parse_events(dict(info,packet_data_offset=len(RAW)))

if __name__=='__main__':unittest.main()
