import hashlib,pathlib,sys,unittest,copy
ROOT=pathlib.Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'adapters/python'))
from artifact_ledger import ArtifactLedger,ArtifactUnavailable
class ArtifactTests(unittest.TestCase):
 def setUp(self):
  self.items=[{'id':'original','family':'art','revision':1,'sha256':hashlib.sha256(b'original').hexdigest(),'bytes':b'original'}, {'id':'revised','family':'art','revision':2,'sha256':hashlib.sha256(b'revised').hexdigest(),'bytes':b'revised'}, {'id':'similar','family':'other','revision':1,'sha256':hashlib.sha256(b'decoy').hexdigest(),'bytes':b'decoy'}]
  self.msg=[{'id':'m1','text':'First concept','artifact_refs':['original']},{'id':'m2','text':'delicate hands','artifact_refs':['original']},{'id':'m3','text':'delicate hands revised','artifact_refs':['revised','similar']}];self.l=ArtifactLedger('scope',self.items,self.msg,authorized=True)
 def test_original_vs_revision_and_ambiguity(self):
  r=self.l.search('delicate hands');self.assertEqual(r['hit_count'],2);self.assertEqual(len(r['results'][1]['artifact_refs']),2)
  self.assertEqual(self.l.recall(self.l.resolve('revised','original')),b'original');self.assertEqual(self.l.recall(self.l.resolve('original','latest')),b'revised');self.assertEqual(self.l.recall(self.l.resolve('similar','exact')),b'decoy')
 def test_missing_bytes_never_substitute(self):
  old=self.l.resolve('revised','original');items=copy.deepcopy(self.items);items[0]['bytes']=None;other=ArtifactLedger('scope',items,self.msg,authorized=True);r=other.resolve('revised','original');self.assertEqual(r['artifact']['availability'],'reference_only')
  with self.assertRaises(ArtifactUnavailable):other.recall(old)
  with self.assertRaisesRegex(ArtifactUnavailable,'bytes_unavailable'):other.recall(r)
  self.assertEqual(other.recall(other.resolve('revised','exact')),b'revised')
 def test_reject_unverified_or_invalid_identity(self):
  for items in ([{**self.items[0],'bytes':b'wrong'}],self.items+[dict(self.items[0],id='another')]):
   with self.assertRaises(ArtifactUnavailable):ArtifactLedger('scope',items,[],authorized=True)
  with self.assertRaises(ArtifactUnavailable):ArtifactLedger('scope',self.items,self.msg,authorized=False)
  r=self.l.resolve('original');r['artifact']['id']='similar'
  with self.assertRaises(ArtifactUnavailable):self.l.recall(r)
  l=ArtifactLedger('scope',[self.items[1]],[],authorized=True)
  with self.assertRaises(ArtifactUnavailable):l.resolve('revised','original')
if __name__=='__main__':unittest.main()
