import copy,json,pathlib,sys,unittest
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'adapters/python'))
from tool_disclosure_session import ToolDisclosureSession,ToolDisclosureUnavailable
class DiscoveryBoundaryTests(unittest.TestCase):
    def test_helper_preview_and_extra_fields_must_not_be_trusted(self):
        cat=[{'name':'read_a','description':'Read exact public data.','inputSchema':{'type':'object'}}, {'name':'read_b','description':'b'*200,'inputSchema':{'type':'object'}}]
        s=ToolDisclosureSession();ref=s.refresh('fixture','revision',cat,authoritative=True)
        valid={'results':[{'name':'read_a','description_preview':'Read exact public data.'}], 'total_matches':2,'authorized_catalog_size':2,'next_offset':1,'can_list_all':True}
        with patch('context_optimizer._invoke',return_value=valid):self.assertEqual(s.search(ref,pathlib.Path('unused'),'read',limit=1),valid)
        bad=[]
        for change in ({'unexpected_instruction':'TEST-ONLY adversarial text; not an action request'},{'can_list_all':False},{'authorized_catalog_size':3},{'total_matches':3},{'next_offset':None},{'total_matches':True}):bad.append({**valid,**change})
        bad.append({**valid,'results':[{'name':'read_a','description_preview':'TEST-ONLY altered metadata'}]})
        bad.append({**valid,'results':[{'name':'read_a','description_preview':{'text':'TEST-ONLY structural replacement'}}]})
        bad.append({**valid,'results':[{'name':'not_authorized','description_preview':''}]})
        for response in bad:
            with patch('context_optimizer._invoke',return_value=response):
                with self.assertRaises(ToolDisclosureUnavailable):s.search(ref,pathlib.Path('unused'),'read',limit=1)
        # Empty listing is exact and recoverable. A helper may not omit or reorder it.
        with patch('context_optimizer._invoke',return_value={**valid,'results':[{'name':'read_b','description_preview':'b'*160}]}):
            with self.assertRaises(ToolDisclosureUnavailable):s.search(ref,pathlib.Path('unused'),'',limit=1)
        with patch('context_optimizer._invoke',return_value={**valid,'results':[{'name':'read_a','description_preview':'Read exact public data.'}],'total_matches':1,'next_offset':None}):
            with self.assertRaises(ToolDisclosureUnavailable):s.search(ref,pathlib.Path('unused'),'',limit=1)
        self.assertEqual(s.get(ref,'read_a'),cat[0])
if __name__=='__main__':unittest.main()
