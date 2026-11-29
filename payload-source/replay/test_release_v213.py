from pathlib import Path
import hashlib,json,os,tempfile,unittest,zipfile,ast
from release_builder_v215 import copy_tree,package,release_script,REQUIRED,sha
ROOT=Path(__file__).resolve().parent
class Release(unittest.TestCase):
    def test_release_script_compiles_and_prebuilt_only(self):
        s=release_script((ROOT/'native_trial_v168.py').read_text());tree=ast.parse(s)
        defs={x.name:x for x in tree.body if isinstance(x,ast.FunctionDef)}
        for k in ('check_existing','build_native','confirm_build'):
            self.assertNotIn('bootstrap_source_v168',ast.unparse(defs[k]));self.assertNotIn('rebuild(',ast.unparse(defs[k]))
        self.assertIn("APPROOT / 'renderer'",ast.unparse(defs['check_existing']));self.assertIn('release-v215-data',s)
        self.assertIn('ffmpeg/ffmpeg.exe',ast.unparse(defs['ask_export']))
        self.assertIn('prepare_native_session',s);self.assertNotIn('player.remember(installed,rpv)',s)
    def test_prebuilt_digest_rejection(self):
        s=release_script((ROOT/'native_trial_v168.py').read_text());tree=ast.parse(s)
        f=next(x for x in tree.body if isinstance(x,ast.FunctionDef) and x.name=='check_existing')
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);r=root/'renderer';r.mkdir();m={}
            for n in ('cuo.dll','cuo.deps.json','cuo.runtimeconfig.json'):
                p=r/n;p.write_text(n);m[n]=sha(p)
            (root/'renderer-manifest.json').write_text(json.dumps({'replay_fidelity_revision':'v213-layout-preferences','manifest':m}))
            scope=dict(APPROOT=root,json=json,digest=sha);exec(compile(ast.Module(body=[f],type_ignores=[]),'fixture','exec'),scope)
            self.assertEqual(scope['check_existing'](),r/'cuo.dll');(r/'cuo.dll').write_text('modified');self.assertIsNone(scope['check_existing']())
    def test_copy_excludes_known_personal_and_build_files(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);src=root/'src';src.mkdir();(src/'a.py').write_text('x');(src/'a.rpv').touch();(src/'map0.mul').touch();(src/'settings.json').touch();(src/'sdk').mkdir();(src/'sdk/a').touch();(src/'sessions').mkdir();(src/'sessions/a').touch();(src/'templates').mkdir();(src/'templates/a.json').touch();copy_tree(src,root/'dest');self.assertEqual({p.relative_to(root/'dest').as_posix() for p in (root/'dest').rglob('*') if p.is_file()},{'a.py','templates/a.json'})
    def test_link_refusal(self):
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);src=r/'src';src.mkdir();(r/'outside').write_text('secret');(src/'linked').symlink_to(r/'outside')
            with self.assertRaises(ValueError):copy_tree(src,r/'dst')
    def test_package_real_stub_and_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);stage=r/'stage';stage.mkdir();dest=r/'setup.exe'
            for n in REQUIRED:
                p=stage/n;p.parent.mkdir(exist_ok=True,parents=True);p.write_bytes(n.encode())
            files,size=package(stage,ROOT/'installer-stub.exe',dest);self.assertEqual(files,len(REQUIRED));self.assertEqual(size,dest.stat().st_size)
            self.assertEqual(dest.read_bytes()[:2],b'MZ')
            with zipfile.ZipFile(dest) as z:
                self.assertIsNone(z.testzip());m=json.loads(z.read('release-manifest.json'));self.assertEqual(set(m),REQUIRED)
                for n,h in m.items():self.assertEqual(hashlib.sha256(z.read(n)).hexdigest(),h)
            original=sha(dest)
            with self.assertRaises(FileExistsError):package(stage,ROOT/'installer-stub.exe',dest)
            self.assertEqual(sha(dest),original);self.assertFalse(list(r.glob('rpv-release-*.tmp')))
    def test_incomplete_release_refused(self):
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);stage=r/'stage';stage.mkdir();dest=r/'setup.exe'
            with self.assertRaises(ValueError):package(stage,ROOT/'installer-stub.exe',dest)
            self.assertFalse(dest.exists())
    def test_encoder_and_renderer_source_unchanged(self):
        for n in ('OfflineNativeExportV202.cs','OfflineExportGumpsV210.cs','OfflineNativePacketsV164.cs','export_pipeline.py','recording_preparation_v199.py','native_export_gumps_v210.py'):
            self.assertEqual(sha(ROOT/n),json.loads((ROOT/'baseline-hashes.json').read_text())[n],n)
    def test_build_launcher_uses_builder_entry(self):
        s=(ROOT/'builder_launcher.go').read_text();self.assertIn('filepath.Join(scratch, "release_builder_v215.py"), root',s)
        for n in ('release_builder_v215.py','installer-stub.exe','Offline_RPV_Player.exe'):self.assertIn('//go:embed '+n,s)
if __name__=='__main__':unittest.main(verbosity=2)
