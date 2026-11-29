import unittest
from native_export_fast_range_v228 import patch_worker, patch_controller, patch_weather, patch_scene

def steps(start,end,fps,reference=False):
    first=start*fps;last=first+(((end-start)*fps+999)//1000-1)*1000
    grid=0;sample=first%1000
    while sample<=last:
        if grid<sample:yield grid,False,False,-1;grid+=4*fps
        else:
            capture=-1 if sample<first else (sample-first)//1000
            draw=reference or capture>=0 or sample>=max(0,start-2000)*fps
            yield sample,True,draw,capture
            if grid==sample:grid+=4*fps
            sample+=1000
    while grid<end*fps:yield grid,False,False,-1;grid+=4*fps
    yield end*fps,False,False,-1

class FastRange(unittest.TestCase):
    def test_exact_update_audio_and_capture_schedule(self):
        for fps in (15,25,30,50,60):
            for a,b in ((0,1000),(1,2),(137,1234),(2501,3000),(314000,390000),(330001,374001)):
                ref=list(steps(a,b,fps,True));fast=list(steps(a,b,fps))
                self.assertEqual([(n,s,c) for n,s,d,c in ref],[(n,s,c) for n,s,d,c in fast])
                self.assertEqual([n for n,s,d,c in fast if c>=0],[a*fps+i*1000 for i in range(((b-a)*fps+999)//1000)])
                self.assertTrue(all(d for n,s,d,c in fast if c>=0))
                self.assertTrue(all(not d for n,s,d,c in fast if n<max(0,a-2000)*fps))
                self.assertLessEqual(sum(d and c<0 for n,s,d,c in fast),2*fps+1)
    def test_44_second_example(self):
        ref=list(steps(330000,374000,30,True));fast=list(steps(330000,374000,30))
        self.assertEqual(sum(d and c<0 for n,s,d,c in ref),9900)
        self.assertEqual(sum(d and c<0 for n,s,d,c in fast),60)
        self.assertEqual(sum(d and c>=0 for n,s,d,c in fast),1320)
        self.assertEqual(sum(s and not d for n,s,d,c in fast),9840)
    def test_weather_graphics_only(self):
        source='                        batcher.DrawLine\n                        batcher.Draw\n                        PlayThunder();'
        revised=patch_weather(source)
        self.assertEqual(revised.replace('if (batcher != null) ',''),source)
    def test_reject_bad_anchors(self):
        for f in (patch_worker,patch_controller,patch_weather,patch_scene):
            with self.assertRaises(ValueError): f('')

if __name__=='__main__':unittest.main()
