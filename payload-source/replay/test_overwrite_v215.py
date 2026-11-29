import tempfile, unittest, threading, sys, os
from pathlib import Path
from unittest.mock import patch
from export_ui_v203 import output_path, output_identity, confirm_output, Cancelled
from export_launch_v203 import publish_video, check_destination, configure, launch
from export_pipeline import ExportSpec

class Overwrite(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.out=self.root/'old.mp4';self.stage=self.root/'stage.mp4';self.stage.write_bytes(b'new video');self.spec=ExportSpec(0,1000,640,480,30,'extra-sharp')
    def request(self, approved=None):return self.spec,self.out,'ffmpeg',approved
    def test_new_path(self):
        self.assertIsNone(confirm_output(self.out,lambda _:self.fail('unexpected prompt')))
        publish_video(self.stage,self.request());self.assertEqual(self.out.read_bytes(),b'new video')
    def test_no(self):
        self.out.write_bytes(b'old video')
        with self.assertRaises(Cancelled):confirm_output(self.out,lambda _:False)
        self.assertEqual(self.out.read_bytes(),b'old video')
    def test_yes(self):
        self.out.write_bytes(b'old video');request=self.request(confirm_output(self.out,lambda _:True))
        self.assertEqual(self.out.read_bytes(),b'old video');publish_video(self.stage,request);self.assertEqual(self.out.read_bytes(),b'new video')
    def test_changed(self):
        self.out.write_bytes(b'old video');request=self.request(confirm_output(self.out,lambda _:True));self.out.write_bytes(b'other version')
        with self.assertRaises(FileExistsError):publish_video(self.stage,request)
        self.assertEqual(self.out.read_bytes(),b'other version')
    def test_appeared(self):
        request=self.request();self.out.write_bytes(b'other video')
        with self.assertRaises(FileExistsError):publish_video(self.stage,request)
        self.assertEqual(self.out.read_bytes(),b'other video')
    def test_v214_tuple_no_clobber(self):
        self.out.write_bytes(b'old video')
        with self.assertRaises(FileExistsError):publish_video(self.stage,self.request()[:3])
    def test_extension(self):
        self.assertEqual(output_path(str(self.root/'video')),self.root/'video.mp4')
        self.assertEqual(output_path(str(self.root/'video.MP4')),self.root/'video.MP4')
        with self.assertRaises(ValueError):output_path(str(self.root/'video.avi'))
    def test_link_and_directory(self):
        self.out.symlink_to(self.stage)
        with self.assertRaises(ValueError):confirm_output(self.out,lambda _:True)
        self.out.unlink();self.out.mkdir()
        with self.assertRaises(ValueError):confirm_output(self.out,lambda _:True)
    def test_replace_failure(self):
        self.out.write_bytes(b'old video');request=self.request(output_identity(self.out))
        with patch('export_launch_v203.os.replace',side_effect=PermissionError('locked')):
            with self.assertRaises(PermissionError):publish_video(self.stage,request)
        self.assertEqual(self.out.read_bytes(),b'old video')
    def test_supervisor_success_failure_cancel(self):
        for outcome in ('success','fail','cancel'):
            with self.subTest(outcome=outcome):
                self.out.write_bytes(b'old video');request=self.request(output_identity(self.out));session=self.root/outcome;session.mkdir();settings=session/'settings.json';settings.write_text('{}')
                env=dict(os.environ,CUO_RPV_OFFLINE='1',CUO_RPV_NATIVE_PACKET_EXPERIMENT='1')
                for key in ('CUO_RPV_BOOTSTRAP','CUO_RPV_CLIP','CUO_RPV_NATIVE_TAPE'):
                    path=session/key;path.touch();env[key]=str(path)
                revised,staging=configure(env,session,settings,request);video=Path(revised['CUO_RPV_EXPORT_OUTPUT']);self.assertEqual(self.out.read_bytes(),b'old video')
                cmd=[sys.executable,'-c',f'from pathlib import Path; Path({str(video)!r}).write_bytes(b"new video"); '+(f'print({("RPV EXPORT202 COMPLETE frames=30 file="+str(video))!r})' if outcome=='success' else 'raise SystemExit(1)')]
                cancel=threading.Event()
                if outcome=='cancel':cancel.set()
                if outcome=='success':launch(cmd,self.root,revised,session,request,lambda _:None,lambda _:None,cancel,staging)
                else:
                    with self.assertRaises(Cancelled if outcome=='cancel' else RuntimeError):launch(cmd,self.root,revised,session,request,lambda _:None,lambda _:None,cancel,staging)
                self.assertEqual(self.out.read_bytes(),b'new video' if outcome=='success' else b'old video');self.assertFalse(staging.exists())
if __name__=='__main__':unittest.main()
