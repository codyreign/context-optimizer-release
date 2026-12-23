"""Host-authorized, lossless PNG screenshot region evidence.

Only simple static 8-bit truecolor PNGs accepted, with bounded bytes/pixels,
no ancillary metadata or animation. No screenshots, filesystem, or UI actions.
The original remains recoverable; region evidence cannot establish off-crop state.
"""
from __future__ import annotations
import hashlib,io,re,struct,warnings,zlib
MAX_BYTES=8*1024*1024
MAX_PIXELS=16*1024*1024
MAX_DIM=8192
_SIGNATURE=b'\x89PNG\r\n\x1a\n'
_ID=re.compile(r'[A-Za-z0-9_-]{1,64}\Z')
class ImageEvidenceUnavailable(ValueError):pass

def _sha(raw):return hashlib.sha256(raw).hexdigest()

def _preflight(raw):
    if type(raw) is not bytes or not 45<=len(raw)<=MAX_BYTES or not raw.startswith(_SIGNATURE):
        raise ImageEvidenceUnavailable('unsupported_png_bytes')
    i=8;count=0;seen_idat=False;dimensions=None
    while i<len(raw):
        if i+12>len(raw) or count>=4096:raise ImageEvidenceUnavailable('invalid_png_chunks')
        size,kind=struct.unpack_from('>I4s',raw,i);end=i+12+size
        if end>len(raw) or kind not in (b'IHDR',b'IDAT',b'IEND'):
            raise ImageEvidenceUnavailable('unsupported_png_chunk_or_metadata')
        payload=raw[i+8:end-4]
        if zlib.crc32(kind+payload)&0xffffffff!=struct.unpack_from('>I',raw,end-4)[0]:raise ImageEvidenceUnavailable('invalid_png_crc')
        if count==0:
            if kind!=b'IHDR' or size!=13:raise ImageEvidenceUnavailable('invalid_png_header')
            w,h,depth,color,compression,filtering,interlace=struct.unpack('>IIBBBBB',payload)
            if (not 1<=w<=MAX_DIM or not 1<=h<=MAX_DIM or w*h>MAX_PIXELS or depth!=8 or color not in (2,6) or compression!=0 or filtering!=0 or interlace!=0):raise ImageEvidenceUnavailable('unsupported_png_dimensions_or_mode')
            dimensions=(w,h,'RGB' if color==2 else 'RGBA')
        elif kind==b'IHDR':raise ImageEvidenceUnavailable('duplicate_png_header')
        elif kind==b'IDAT':seen_idat=True
        elif kind==b'IEND':
            if size!=0 or end!=len(raw) or not seen_idat:raise ImageEvidenceUnavailable('invalid_png_end')
            return dimensions
        i=end;count+=1
    raise ImageEvidenceUnavailable('missing_png_end')

class ImageEvidence:
    def __init__(self,source_id,raw,*,authorized):
        if authorized is not True or type(source_id) is not str or not _ID.fullmatch(source_id):raise ImageEvidenceUnavailable('unauthorized_image')
        w,h,mode=_preflight(raw)
        try:
            from PIL import Image
        except ImportError:raise ImageEvidenceUnavailable('optional_pillow_unavailable') from None
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error',Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(raw),formats=['PNG']) as im:
                    if im.size!=(w,h) or im.mode!=mode or getattr(im,'is_animated',False) or im.info:raise ImageEvidenceUnavailable('unexpected_png_metadata_or_mode')
                    im.load();pixels=im.tobytes()
            self._image=Image.frombytes(mode,(w,h),pixels)
        except (OSError,ValueError,Image.DecompressionBombError,Image.DecompressionBombWarning) as exc:
            if isinstance(exc,ImageEvidenceUnavailable):raise
            raise ImageEvidenceUnavailable('unsupported_png_decode') from None
        self._id=source_id;self._raw=raw;self._sha=_sha(raw);self._size=(w,h);self._mode=mode
    def recall(self,sha):
        if sha!=self._sha:raise ImageEvidenceUnavailable('stale_screenshot')
        return self._raw
    def crop(self,box,*,source_sha256):
        if source_sha256!=self._sha:raise ImageEvidenceUnavailable('stale_screenshot')
        if type(box) not in (tuple,list) or len(box)!=4 or any(type(v) is not int for v in box):raise ImageEvidenceUnavailable('invalid_crop_box')
        x0,y0,x1,y1=box;w,h=self._size
        if not 0<=x0<x1<=w or not 0<=y0<y1<=h:raise ImageEvidenceUnavailable('crop_outside_source')
        cut=self._image.crop(tuple(box));buf=io.BytesIO();cut.save(buf,format='PNG');raw=buf.getvalue()
        if len(raw)>MAX_BYTES:raise ImageEvidenceUnavailable('crop_output_limit')
        receipt={'source_id':self._id,'source_sha256':self._sha,'source_size':[w,h],'mode':self._mode,'box':list(box),'crop_size':[x1-x0,y1-y0],
                 'crop_sha256':_sha(raw),'pixel_sha256':_sha(cut.tobytes()),'scope':'Exact pixels within crop only. Coordinates refer to immutable screenshot; not current UI state or action authority.'}
        return raw,receipt
    def verify(self,raw,receipt):
        if type(receipt) is not dict or type(raw) is not bytes:return False
        try:
            expected,r=self.crop(receipt['box'],source_sha256=receipt['source_sha256']);return expected==raw and r==receipt
        except (ImageEvidenceUnavailable,KeyError,TypeError):return False
    def source_point(self,point,receipt,raw):
        if not self.verify(raw,receipt):raise ImageEvidenceUnavailable('invalid_crop_receipt')
        if type(point) not in (tuple,list) or len(point)!=2 or any(type(v) is not int for v in point):raise ImageEvidenceUnavailable('invalid_crop_point')
        x,y=point;w,h=receipt['crop_size'];x0,y0,_,_=receipt['box']
        if not 0<=x<w or not 0<=y<h:raise ImageEvidenceUnavailable('point_outside_crop')
        return [x+x0,y+y0]
