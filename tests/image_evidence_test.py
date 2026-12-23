import copy,hashlib,io,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'adapters/python'))
from image_evidence import ImageEvidence,ImageEvidenceUnavailable
try:from PIL import Image,PngImagePlugin
except ImportError:Image=None
@unittest.skipIf(Image is None,'optional Pillow unavailable')
class ImageEvidenceTests(unittest.TestCase):
    def setUp(self):
        im=Image.new('RGB',(8,6));im.putdata([(x*10,y*20,(x+y)*8) for y in range(6) for x in range(8)]);b=io.BytesIO();im.save(b,format='PNG');self.raw=b.getvalue();self.sha=hashlib.sha256(self.raw).hexdigest();self.e=ImageEvidence('source',self.raw,authorized=True)
    def test_exact_coordinates_and_recall(self):
        raw,r=self.e.crop([2,1,7,5],source_sha256=self.sha);self.assertTrue(self.e.verify(raw,r));self.assertEqual(self.e.recall(self.sha),self.raw)
        self.assertEqual(self.e.source_point([4,3],r,raw),[6,4]);self.assertEqual(Image.open(io.BytesIO(raw)).getpixel((4,3)),Image.open(io.BytesIO(self.raw)).getpixel((6,4)))
        d=copy.deepcopy(r);d['box'][0]=3;self.assertFalse(self.e.verify(raw,d));self.assertFalse(self.e.verify(raw+b'x',r))
        for box in ([0,0,9,6],[2,0,2,6],[False,0,2,3]):
            with self.assertRaises(ImageEvidenceUnavailable):self.e.crop(box,source_sha256=self.sha)
        with self.assertRaises(ImageEvidenceUnavailable):self.e.crop([0,0,1,1],source_sha256='0'*64)
        with self.assertRaises(ImageEvidenceUnavailable):self.e.source_point([5,0],r,raw)
    def test_unauthorized_and_malformed_reject(self):
        for data in (self.raw+b'trailing',self.raw[:-1],b'not png',self.raw[:24]+b'\xff'+self.raw[25:]):
            with self.assertRaises(ImageEvidenceUnavailable):ImageEvidence('source',data,authorized=True)
        with self.assertRaises(ImageEvidenceUnavailable):ImageEvidence('source',self.raw,authorized=False)
        b=io.BytesIO();m=PngImagePlugin.PngInfo();m.add_text('hidden','data');Image.new('RGB',(4,4)).save(b,format='PNG',pnginfo=m)
        with self.assertRaises(ImageEvidenceUnavailable):ImageEvidence('source',b.getvalue(),authorized=True)
if __name__=='__main__':unittest.main()
