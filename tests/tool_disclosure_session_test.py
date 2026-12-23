import hashlib,json,pathlib,sys,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"adapters/python"))
from tool_disclosure_session import ToolDisclosureSession,ToolDisclosureUnavailable
def schema(n,required="q"):
    return {"name":n,"description":"Search "+n,"inputSchema":{"type":"object","properties":{required:{"type":"string"}},"required":[required]}}
class ToolDisclosureTests(unittest.TestCase):
    def setUp(self):
        self.s=ToolDisclosureSession()
    def refresh(self,tools,rev="rev1",scope="local"):
        return self.s.refresh(scope,rev,tools,authoritative=True)
    def test_current_exact_and_host_visible_receipt(self):
        a=schema("find_file");ref=self.refresh([a]);self.assertEqual(self.s.get(ref,a["name"]),a)
        token=self.s.schema_receipt(ref,a["name"])
        self.assertFalse(self.s.can_reuse(ref,token,visible_schema=None,host_verified=True))
        self.assertFalse(self.s.can_reuse(ref,token,visible_schema=a,host_verified=False))
        self.assertTrue(self.s.can_reuse(ref,token,visible_schema=a,host_verified=True))
        a["inputSchema"]["required"].append("changed")
        self.assertFalse(self.s.can_reuse(ref,token,visible_schema=a,host_verified=True))
    def test_revocation_revision_and_scope_invalidate_old_receipts(self):
        a=schema("find_file");b=schema("new_tool")
        old=self.refresh([a]);receipt=self.s.schema_receipt(old,a["name"])
        same=self.refresh([a]);self.assertEqual(old,same)
        current=self.refresh([b],"rev2")
        self.assertNotEqual(old,current)
        with self.assertRaises(ToolDisclosureUnavailable):self.s.get(old,"find_file")
        with self.assertRaises(ToolDisclosureUnavailable):self.s.get(current,"find_file")
        self.assertEqual(self.s.get(current,"new_tool"),b)
        self.assertFalse(self.s.can_reuse(current,receipt,visible_schema=a,host_verified=True))
        second=self.refresh([b],"rev2","different")
        with self.assertRaises(ToolDisclosureUnavailable):self.s.get(current,"new_tool")
        self.assertEqual(self.s.get(second,"new_tool"),b)
    def test_failed_refresh_and_changed_schema_fail_closed(self):
        a=schema("find_file");old=self.refresh([a])
        changed=self.refresh([schema("find_file","different")])
        self.assertNotEqual(old,changed)
        with self.assertRaises(ToolDisclosureUnavailable):self.s.get(old,"find_file")
        with self.assertRaises(ToolDisclosureUnavailable):
            self.s.refresh("local","rev2",[a,a],authoritative=True)
        with self.assertRaises(ToolDisclosureUnavailable):self.s.get(changed,"find_file")
        with self.assertRaises(ToolDisclosureUnavailable):
            self.s.refresh("local","rev3",[a],authoritative=False)
    def test_cross_session_and_tampered_receipt(self):
        a=schema("get");ref=self.refresh([a]);receipt=self.s.schema_receipt(ref,"get")
        other=ToolDisclosureSession();second=other.refresh("local","rev1",[a],authoritative=True)
        self.assertFalse(other.can_reuse(second,receipt,visible_schema=a,host_verified=True))
        with self.assertRaises(ToolDisclosureUnavailable):other.get(ref,"get")
        modified=dict(receipt);modified["schema_sha256"]="0"*64
        self.assertFalse(self.s.can_reuse(ref,modified,visible_schema=a,host_verified=True))
        forged=dict(receipt);forged["receipt_id"]="0"*32
        self.assertFalse(self.s.can_reuse(ref,forged,visible_schema=a,host_verified=True))
        with self.assertRaises(ToolDisclosureUnavailable):self.s.validate_dispatch(ref,forged,host_authoritative=True,available_verified=True)
    def test_listed_is_not_available_and_reconnect_revalidates_provider(self):
        a=schema("providerA.find_file");b=schema("providerB.find_file")
        ref=self.refresh([a,b],rev="connection1")
        receipt=self.s.schema_receipt(ref,a["name"])
        with self.assertRaises(ToolDisclosureUnavailable):
            self.s.validate_dispatch(ref,receipt,host_authoritative=True,available_verified=False)
        # A reconnect with missed list-changed notification must refresh explicitly.
        newer=schema("providerA.find_file","path")
        refreshed=self.refresh([newer,b],rev="connection2")
        with self.assertRaises(ToolDisclosureUnavailable):
            self.s.validate_dispatch(refreshed,receipt,host_authoritative=True,available_verified=True)
        fresh_receipt=self.s.schema_receipt(refreshed,newer["name"])
        self.assertEqual(self.s.validate_dispatch(refreshed,fresh_receipt,host_authoritative=True,available_verified=True),newer)
        with self.assertRaises(ToolDisclosureUnavailable):
            self.s.validate_dispatch(refreshed,fresh_receipt,host_authoritative=False,available_verified=True)
        self.assertEqual(self.s.get(refreshed,b["name"]),b)
        self.s.invalidate()
        with self.assertRaises(ToolDisclosureUnavailable):self.s.validate_dispatch(refreshed,fresh_receipt,host_authoritative=True,available_verified=True)
if __name__=="__main__":unittest.main()
