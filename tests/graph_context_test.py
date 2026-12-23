import hashlib,json,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"adapters/python"))
from graph_context import GraphContext,GraphUnavailable

class GraphContextTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);(self.root/"src").mkdir()
        self.a=b"fn alpha() {\r\n  beta();\r\n}\r\n";self.b=b"fn beta() {\n}\n"
        (self.root/"src/a.rs").write_bytes(self.a);(self.root/"src/b.rs").write_bytes(self.b)
        self.g={"schema":1,"engine":"graphifyy","version":"0.9.111",
            "sources":{"src/a.rs":hashlib.sha256(self.a).hexdigest(),"src/b.rs":hashlib.sha256(self.b).hexdigest()},
            "symbols":[{"label":"alpha()","file":"src/a.rs","line":1},{"label":".beta()","file":"src/b.rs","line":1},{"label":"beta()","file":"src/a.rs","line":2}],
            "edges":[[0,1,"calls","EXTRACTED"],[0,2,"references","INFERRED"]]}
    def make(self):
        raw=json.dumps(self.g).encode()
        return GraphContext(self.root,raw,hashlib.sha256(raw).hexdigest())
    def test_exact_label_neighborhood_and_original_lines(self):
        c=self.make()
        self.assertEqual(c.find("alpha")[0]["id"],0)
        self.assertEqual(len(c.find("beta")),2)
        with self.assertRaises(GraphUnavailable):c.find("beta",limit=1)
        x=c.neighbors(0)
        self.assertEqual({v["provenance"] for v in x},{"EXTRACTED","INFERRED"})
        self.assertEqual(len(c.neighbors(0,provenance="EXTRACTED")),1)
        self.assertEqual(c.read_lines("src/a.rs",2,3)["text"],"  beta();\r\n}\r\n")
        self.assertEqual(c.recall("src/a.rs"),self.a)
    def test_stale_sources_and_tampered_index_fail_closed(self):
        c=self.make();(self.root/"src/a.rs").write_bytes(self.a+b"//new")
        with self.assertRaises(GraphUnavailable):c.verify_all()
        with self.assertRaises(GraphUnavailable):c.read_lines("src/a.rs",1,2)
        with self.assertRaises(GraphUnavailable):self.make()
        with self.assertRaises(GraphUnavailable):GraphContext(self.root,json.dumps(self.g).encode(),"0"*64)
    def test_path_escape_unknown_sources_and_ambiguous_edges(self):
        c=self.make()
        for p in ("../x","C:/x","src/missing.rs","src\\a.rs"):
            with self.assertRaises(GraphUnavailable):c.recall(p)
        with self.assertRaises(GraphUnavailable):c.neighbors(0,limit=1)
        self.g["edges"].append([0,100,"calls","EXTRACTED"])
        with self.assertRaises(GraphUnavailable):self.make()
    def test_incorrect_line_anchors_are_rejected(self):
        self.g["symbols"][0]["line"]=100
        with self.assertRaises(GraphUnavailable):self.make()
    def test_unseen_source_change_invalidates_live_graph_lookup(self):
        g=self.make()
        (self.root/"src/b.rs").write_bytes(self.b+b"// source changed")
        with self.assertRaises(GraphUnavailable):g.find("alpha")
        with self.assertRaises(GraphUnavailable):g.neighbors(0)
    def test_rust_definition_audit_recovers_cfg_overloads_and_requires_review(self):
        b=(b"#[cfg(windows)]\nfn beta() {}\n#[cfg(target_os = \"linux\")]\n"
           b"fn\nbeta() {}\n#[cfg(not(any(windows, target_os = \"linux\")))]\n"
           b"fn beta() {}\nfn beta_other() {}\n// fn beta() {}\n")
        (self.root/"src/b.rs").write_bytes(b)
        self.g["sources"]["src/b.rs"]=hashlib.sha256(b).hexdigest()
        self.g["symbols"][1]["line"]=2
        c=self.make()
        audit=c.audit_rust_definitions("beta",file="src/b.rs")
        self.assertEqual([x["line"] for x in audit["source_candidates"]],[2,4,7,9])
        self.assertEqual([x["line"] for x in audit["unrepresented_candidates"]],[4,7,9])
        self.assertEqual(audit["source_candidates"][0]["graph_ids"],[1])
        self.assertEqual(audit["verified_rust_files"],1)
        self.assertTrue(all(x["provenance"]=="LEXICAL_CANDIDATE_NOT_PARSED" for x in audit["source_candidates"]))
        with self.assertRaises(GraphUnavailable):c.audit_rust_definitions("beta",file="src/b.rs",limit=2)
        with self.assertRaises(GraphUnavailable):c.audit_rust_definitions("beta.*")
        (self.root/"src/b.rs").write_bytes(b+b"// changed")
        with self.assertRaises(GraphUnavailable):c.audit_rust_definitions("beta")
if __name__=="__main__":unittest.main()
