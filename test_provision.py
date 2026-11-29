import io, tempfile, unittest, shutil, json, importlib.util
from pathlib import Path
root=Path(__file__).resolve().parent/'payload-source'
spec=importlib.util.spec_from_file_location('provision',root/'provision_runtime.py'); mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
class Tests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup); self.root=Path(self.temp.name);(self.root/'renderer').mkdir();shutil.copyfile(root/'native-dependencies.json',self.root/'native-dependencies.json');self.calls=[]; self.contents={n:('synthetic fixture '+n).encode() for n in ('FAudio.dll','FNA3D.dll','SDL3.dll')}; p=self.root/'native-dependencies.json'; m=json.loads(p.read_text()); import hashlib; [v.update(sha256=hashlib.sha256(self.contents[n]).hexdigest()) for n,v in m.items()]; p.write_text(json.dumps(m))
 def opener(self,url,timeout):
  self.calls.append(url);return io.BytesIO(self.contents[url.rsplit('/',1)[1]])
 def test_verified(self):
  self.assertEqual(mod.fetch_native(self.root,self.opener),3);self.assertEqual(len(self.calls),3)
  for n,h in json.loads((self.root/'native-dependencies.json').read_text()).items():self.assertEqual(mod.digest(self.root/'renderer'/n),h['sha256'])
 def test_idempotent(self):
  mod.fetch_native(self.root,self.opener);self.calls.clear();mod.fetch_native(self.root,self.opener);self.assertEqual(self.calls,[])
 def test_reject_wrong(self):
  with self.assertRaisesRegex(ValueError,'Downloaded hash mismatch'):mod.fetch_native(self.root,lambda url,timeout:io.BytesIO(b'wrong'))
  self.assertEqual(list((self.root/'renderer').iterdir()),[])
 def test_preserve_modified(self):
  path=self.root/'renderer'/'FAudio.dll';path.write_bytes(b'user replacement')
  with self.assertRaisesRegex(ValueError,'not overwriting'):mod.fetch_native(self.root,self.opener)
  self.assertEqual(path.read_bytes(),b'user replacement')
 def test_reject_unexpected_url(self):
  p=self.root/'native-dependencies.json';m=json.loads(p.read_text());m['FAudio.dll']['url']='https://example.org/bad';p.write_text(json.dumps(m))
  with self.assertRaisesRegex(ValueError,'Unexpected download URL'):mod.fetch_native(self.root,self.opener)
  self.assertEqual(self.calls,[])
class PythonSelectionTests(unittest.TestCase):
 def test_supported(self):
  for n in (13,14,15):
   lock=mod.lock_name((3,n),'cpython','win-amd64',False,64)
   self.assertEqual(lock,f'runtime-requirements-3.{n}.txt')
   self.assertRegex((root/lock).read_text(),r'numpy==2\.5\.5 --hash=sha256:[0-9a-f]{64}\nPillow==13\.0\.0 --hash=sha256:[0-9a-f]{64}\n')
 def test_unsupported_version(self):
  for n in (12,16):
   with self.assertRaises(ValueError):mod.lock_name((3,n),'cpython','win-amd64',False,64)
 def test_unsupported_builds(self):
  for implementation,target,free,bits in [('pypy','win-amd64',False,64),('cpython','win-arm64',False,64),('cpython','win32',False,32),('cpython','win-amd64',True,64),('cpython','linux-x86_64',False,64)]:
   with self.assertRaises(ValueError):mod.lock_name((3,15),implementation,target,free,bits)
 def test_distinct_locks(self):
  contents=[(root/f'runtime-requirements-3.{n}.txt').read_text() for n in (13,14,15)]
  self.assertEqual(len(set(contents)),3)
if __name__=='__main__':unittest.main(verbosity=2)
