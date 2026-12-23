import pathlib,sys,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'adapters/python'))
from disclosure import make_card,render,DisclosureUnavailable
class DisclosureTests(unittest.TestCase):
 def setUp(self):
  self.e=[{'label':'Source A','sent':'excerpt','recovery':'verified_available','restore_action':'Read exact original'},{'label':'Source B','sent':'not_sent','recovery':'unavailable','restore_action':None}];self.m={'unit':'provider_input_tokens','baseline':100,'matched':True,'complete':True,'verified':True,'candidate_parts':{'answer':60,'planning':20,'retrieval':5,'retries':5,'restoration':15}};self.q={'tasks':2,'baseline_passed':2,'candidate_passed':1,'scope':'Matched sample only.','remaining':'One quality regression.'}
 def test_net_cost_and_quality_visible(self):
  c=make_card(self.e,self.m,self.q);s=render(c);self.assertEqual(c['measurement']['candidate_total'],105);self.assertEqual(c['measurement']['savings_pct'],-5);self.assertIn('5.00% more',s);self.assertIn('candidate 1/2',s);self.assertIn('original unavailable',s);self.assertIn('Restore: Read exact original',s)
 def test_incomplete_cost_never_claimed(self):
  for changes in ({'complete':False},{'matched':False},{'verified':False}):
   r=make_card(self.e,{**self.m,**changes},self.q);self.assertIsNone(r['measurement']['savings_pct']);self.assertIn('Not measured',render(r))
  with self.assertRaises(DisclosureUnavailable):make_card(self.e,{**self.m,'candidate_parts':{'answer':60}},self.q)
  with self.assertRaises(DisclosureUnavailable):make_card(self.e,{**self.m,'baseline':True},self.q)
 def test_scope_unit_and_recovery(self):
  c=make_card(self.e,{**self.m,'unit':'png_bytes'},self.q);self.assertIn('PNG bytes:',render(c));self.assertNotIn('provider input tokens:',render(c))
  with self.assertRaises(DisclosureUnavailable):make_card([dict(self.e[1],restore_action='Invent link')],self.m,self.q)
  with self.assertRaises(DisclosureUnavailable):make_card(self.e,self.m,{**self.q,'candidate_passed':3})
if __name__=='__main__':unittest.main()
