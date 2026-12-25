"""Offline synthetic report headers and a fake Codex executable only."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/batch-investment-research.py"
spec = importlib.util.spec_from_file_location("batch", SCRIPT)
batch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(batch)

FAKE = r'''#!/usr/bin/env python3
import json, os, pathlib, re, sys, time
args=sys.argv[1:]
assert args[:3]==["-a","never","exec"]
assert args[args.index("-s")+1]=="workspace-write"
assert args[args.index("--web-search")+1]=="live"
assert "--no-read-memories" in args
assert "--json" in args
assert json.load(open(args[args.index("--output-schema")+1]))["additionalProperties"] is False
prompt=sys.stdin.read()
assert "$investment-research" in prompt
assert "Never overwrite" in prompt
if "159516.SZ" in prompt: assert "ETF: analyze benchmark" in prompt
root=pathlib.Path(args[args.index("-C")+1])
expected=json.loads(re.search(r"Write exactly one new Markdown report at (.+?) relative to repository root",prompt).group(1))
with open(root/"invocations","a") as f:f.write(expected+"\n")
mode=os.environ.get("FAKE_MODE","success")
if mode=="timeout":time.sleep(60)
if mode=="failure":sys.exit(7)
if mode=="quota":
    print("usage limit reached - secret fixture",file=sys.stderr);sys.exit(8)
if mode!="missing":
    out=root/expected
    assert not out.exists()
    out.write_text("# Synthetic report\n")
print(json.dumps({"type":"turn.completed","usage":{"input_tokens":12,"output_tokens":8},"private":"DO NOT LOG"}))
final=pathlib.Path(args[args.index("-o")+1])
r={"status":"completed","report_path":expected,"audit_status":"passed"}
if mode=="audit":r["audit_status"]="failed"
if mode=="wrong":r["report_path"]="reports/wrong.md"
final.write_text(json.dumps(r))
audit=json.loads(re.search(r"actual resulting JSON object \(not fabricated\) at (.+?) relative to repository root",prompt).group(1))
if mode!="no-evidence":
    (root/audit).write_text(json.dumps({"verdict":"PASS","total":2,"submitted_count":2,"pass_count":2,"warn_count":0,"fail_count":0,"pending_count":0}))
'''

class BatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()
        self.local=self.root/"localReports"; self.local.mkdir()
        bindir=self.root/"bin"; bindir.mkdir()
        fake=bindir/"codex"; fake.write_text(FAKE); fake.chmod(0o700)
        self.patch=patch.multiple(batch,ROOT=self.root); self.patch.start(); self.addCleanup(self.patch.stop)
        self.env=patch.dict(os.environ,{"PATH":str(bindir)+os.pathsep+os.environ["PATH"]}); self.env.start(); self.addCleanup(self.env.stop)
        self.report("Alpha","first.md","# Alpha（601919.SH / 01919.HK）\ncompetitor: 600000.SH\n")
        self.report("Alias","other.md","# Alias（601919）\n")
        self.report("ETF","etf.md","# Example ETF（159516）\nindex 931743\n")
        self.report("Ambiguous","no.md","# No ticker\nbody 600001\n")

    def report(self, folder, name, text):
        path=self.local/folder; path.mkdir(exist_ok=True)
        (path/name).write_text(text)

    def run_batch(self,*args,mode="success"):
        with patch.dict(os.environ,{"FAKE_MODE":mode}), contextlib.redirect_stdout(io.StringIO()) as out:
            result=batch.main(list(args))
        return result,out.getvalue()

    def manifests(self):
        return sorted((self.local/batch.STATE).glob("????????-????????????.json"))

    def test_preview_only_dedupe_and_no_body_or_cli(self):
        rc,out=self.run_batch()
        self.assertEqual(rc,0);self.assertIn("2 jobs",out)
        self.assertIn("01919.HK, 601919.SH",out);self.assertIn("REVIEW: Ambiguous",out)
        self.assertNotIn("600000",out);self.assertNotIn("931743",out)
        self.assertFalse((self.local/batch.STATE).exists());self.assertFalse((self.root/"invocations").exists())

    def test_complete_etf_filter_and_resume_skips(self):
        rc,_=self.run_batch("--run","--codes","159516")
        self.assertEqual(rc,0)
        manifest,=self.manifests(); value=json.loads(manifest.read_text())
        job,=value["jobs"]; self.assertEqual(job["status"],"completed")
        self.assertEqual(job["usage"],{"input_tokens":12,"output_tokens":8})
        self.assertNotIn("DO NOT LOG",manifest.read_text())
        self.assertEqual(self.run_batch("--run","--resume",value["run_id"])[0],0)
        self.assertEqual(len((self.root/"invocations").read_text().splitlines()),1)

    def test_failure_then_explicit_retry_unique_path(self):
        self.assertEqual(self.run_batch("--run","--codes","159516",mode="audit")[0],1)
        manifest,=self.manifests(); value=json.loads(manifest.read_text())
        first=value["jobs"][0]["report_path"]; self.assertEqual(value["jobs"][0]["status"],"needs_review")
        self.assertEqual(self.run_batch("--run","--resume",value["run_id"])[0],1)
        self.assertEqual(self.run_batch("--run","--resume",value["run_id"],"--retry")[0],0)
        new=json.loads(manifest.read_text())["jobs"][0]
        self.assertNotEqual(first,new["report_path"]); self.assertTrue((self.root/first).exists())

    def test_zero_exit_missing_or_wrong_report_not_complete(self):
        for mode in ("missing","wrong","failure","no-evidence"):
            rc,_=self.run_batch("--run","--codes","159516",mode=mode)
            self.assertEqual(rc,1)
        states=[json.loads(p.read_text())["jobs"][0]["status"] for p in self.manifests()]
        self.assertEqual(sorted(states),["failed","needs_review","needs_review","needs_review"])

    def test_timeout_process_and_existing_report_preserved(self):
        original=self.local/"ETF"/("159516.SZ-research-"+batch.dt.date.today().strftime("%Y%m%d")+".md")
        original.write_text("preserve")
        rc,_=self.run_batch("--run","--codes","159516","--timeout","1",mode="timeout")
        self.assertEqual(rc,1);self.assertEqual(original.read_text(),"preserve")
        manifest,=self.manifests();self.assertEqual(json.loads(manifest.read_text())["jobs"][0]["status"],"timeout")

    def test_symlink_ignored_and_explicit_target_refused(self):
        outside=self.root/"outside";outside.mkdir()
        (self.local/"600000.SH").symlink_to(outside,target_is_directory=True)
        rc,out=self.run_batch();self.assertIn("REVIEW: 600000.SH",out)
        # Explicit newly-created directory must never follow link.
        with self.assertRaises(ValueError): self.run_batch("--run","--codes","600000.SH")
        self.assertEqual(list(outside.iterdir()),[])

    def test_pilot_keeps_entire_queue_for_resume(self):
        rc,_=self.run_batch("--run","--limit","1")
        self.assertEqual(rc,0)
        manifest,=self.manifests(); value=json.loads(manifest.read_text())
        self.assertEqual(sorted(j["status"] for j in value["jobs"]),["completed","pending"])
        self.assertEqual(self.run_batch("--run","--resume",value["run_id"])[0],0)
        self.assertEqual(len((self.root/"invocations").read_text().splitlines()),2)

    def test_global_quota_stops_queue(self):
        rc,out=self.run_batch("--run",mode="quota")
        self.assertEqual(rc,1); self.assertNotIn("secret fixture",out)
        manifest,=self.manifests(); value=json.loads(manifest.read_text())
        self.assertEqual(sorted(j["status"] for j in value["jobs"]),["blocked","pending"])
        self.assertEqual(len((self.root/"invocations").read_text().splitlines()),1)

    def test_ambiguous_multiple_identifiers_not_a_job(self):
        self.report("Mixed","both.md","# Company （600000.SH / 600001.SH）\n")
        _,out=self.run_batch();self.assertIn("multiple codes",out)
        self.assertNotIn("pending: Mixed",out)

if __name__=="__main__":unittest.main()
