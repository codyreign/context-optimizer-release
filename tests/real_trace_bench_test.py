import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"benchmarks"))
import real_trace_bench as b


class RevisionTests(unittest.TestCase):
    def setUp(self):
        (ROOT/".local").mkdir(exist_ok=True)
        self.tmp=tempfile.TemporaryDirectory(dir=ROOT/".local")
        self.addCleanup(self.tmp.cleanup)
        self.repo=Path(self.tmp.name)
        self.root_patch=patch.object(b,"ROOT",self.repo)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        self.git("init","-q")
        self.git("config","user.email","test@example.invalid")
        self.git("config","user.name","Revision Test")
        self.git("config","core.autocrlf","false")
        (self.repo/"src").mkdir()
        self.file=self.repo/"src"/"lib.rs"
        self.file.write_bytes(b"old\n")
        self.git("add",".")
        self.git("commit","-qm","base")
        self.base=self.git("rev-parse","HEAD")
        self.git("tag","historical")
        self.file.write_bytes(b"new\n")
        self.git("commit","-qam","candidate")
        self.candidate=self.git("rev-parse","HEAD")
        self.git("tag","candidate")
        self.file.write_bytes(b"dirty\r\n")

    def git(self,*args):
        return subprocess.run(["git",*args],cwd=self.repo,check=True,capture_output=True).stdout.decode().strip()

    def contents(self,revisions):
        request,provenance=b.source_snapshots(revisions)
        return [x["content"] for x in request["request"]["messages"][1:]],provenance

    def test_committed_candidate_after_head_moves(self):
        rev=b.revision_context("historical","candidate")
        self.assertEqual(rev["base"]["commit"],self.base)
        self.assertEqual(rev["candidate"]["commit"],self.candidate)
        self.git("commit","-qam","later")
        texts,proof=self.contents(rev)
        self.assertEqual(texts,["old\n","new\n"])
        self.assertFalse(proof["identical_bytes"])
        self.assertEqual(proof["before_sha256"],hashlib.sha256(b"old\n").hexdigest())
        self.assertEqual(proof["after_sha256"],hashlib.sha256(b"new\n").hexdigest())

    def test_working_tree_candidate_tracks_raw_bytes(self):
        rev=b.revision_context(self.base)
        self.assertEqual(rev["candidate"],{"kind":"working_tree","head_commit":self.candidate})
        texts,proof=self.contents(rev)
        self.assertEqual(texts,["old\n","dirty\r\n"])
        self.assertEqual(proof["after_sha256"],hashlib.sha256(b"dirty\r\n").hexdigest())

    def test_invalid_refs_and_missing_paths_fail(self):
        with self.assertRaises(ValueError):b.revision_context("unknown-commit")
        with self.assertRaises(ValueError):b.revision_context(self.base,"unknown-commit")
        with self.assertRaises(ValueError):b.source_snapshots(b.revision_context(self.base,self.candidate),"src/missing.rs")
        self.file.unlink()
        with self.assertRaises(FileNotFoundError):self.contents(b.revision_context(self.base))
        self.git("commit","-qam","deleted source")
        with self.assertRaises(ValueError):self.contents(b.revision_context(self.base,"HEAD"))

    def test_identical_revisions_explicitly_reported(self):
        texts,proof=self.contents(b.revision_context(self.base,self.base))
        self.assertEqual(texts,["old\n","old\n"])
        self.assertTrue(proof["identical_bytes"])

    def test_cli_requires_base(self):
        run=subprocess.run([sys.executable,"-B",str(ROOT/"benchmarks"/"real_trace_bench.py")],capture_output=True)
        self.assertEqual(run.returncode,2)
        self.assertIn(b"--base-ref",run.stderr)

    def test_source_pair_expectation_rejects_unrelated_code(self):
        request,_=b.source_snapshots(b.revision_context(self.base,self.candidate))
        with self.assertRaises(ValueError):b.source_pair_expected(request)


if __name__=="__main__":unittest.main()
