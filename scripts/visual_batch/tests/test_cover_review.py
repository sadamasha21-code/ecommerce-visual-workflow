import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from demo_sites import rerun
from composition_engine import rule_for
from intake import sha


ROOT = Path(__file__).resolve().parents[1]



def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def rule(platform, market, slot, category="L02", **options):
    brief = dict(platform=platform, market=market, slot=slot, category=category, **options)
    return rule_for(brief, "家纺家居")[0]


class CoverReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.folder=Path(tmp.name)/"placements"
        rerun(cls.folder)

    def test_published_entry_and_orientation_are_scoped(self):
        self.assertIsNone(rule("tmall","CN","content_cover",content_entry="general_feed"))
        self.assertIsNone(rule("lazada","SG","content_cover",content_entry="lazlive"))
        self.assertIsNone(rule("lazada","MY","content_cover",content_entry="feed_post_image"))
        self.assertIsNone(rule("tmall","CN","hero",cover_format="landscape"))
        self.assertIsNone(rule("tmall","CN","content_cover",cover_format="landscape"))
        self.assertEqual(rule("tmall","CN","content_cover",content_entry="live_preview",
                              cover_format="landscape")["size"],[1600,900])

    def test_category_and_version_evidence_do_not_leak(self):
        self.assertNotIn("TMFurn",rule("tmall","CN","hero",category="C33")["sources"])
        self.assertNotIn("file_check",rule("temu","US","gallery",category="C33"))
        self.assertEqual(rule("temu","US","gallery")["file_check"]["min_side"],800)

    def test_review_ledger_and_actual_files(self):
        changes=read(ROOT/"tests/expected_grades.json")
        self.assertEqual(len({(x["platform"],x["slot"]) for x in changes}),30)
        rows=read(self.folder/"测试记录.json")["rows"]
        current={(r["platform"],r["slot"]):r["evidence"] for r in rows}
        for r in changes:
            self.assertEqual(current[r["platform"],r["slot"]]["grade"],r["grade"])
        missing=set()
        for r in rows:
            p=self.folder/"出图"/r["id"]/"preview.jpg"
            if not r["sha256"]:
                self.assertFalse(p.exists())
                missing.add((r["platform"],r["slot"]))
                continue
            self.assertEqual(sha(p),r["sha256"])
            with Image.open(p) as im:
                self.assertEqual(im.format,"JPEG")
                self.assertEqual(list(im.size),r["size"])
                im.verify()
            for panel in r["panels"]:
                self.assertEqual(sha(self.folder/"分镜"/panel["source"]),panel["sha256"])
        self.assertEqual(missing,{("temu","content_cover"),("ozon","content_cover")})
        d=read(self.folder/"出图"/"temu-02-附图"/"decision.json")
        self.assertLessEqual(d["checked_bytes"],3000000)
        self.assertEqual(d["size"],[1200,1200])

    def test_tmall_gallery_and_live_outputs(self):
        rows=[r for r in read(self.folder/"测试记录.json")["rows"] if r["platform"]=="tmall"]
        product=[r for r in rows if r["slot"]!="content_cover"]
        self.assertEqual([r["selected"] for r in product],["T07","T16","T09","T09","T09"])
        self.assertEqual(len({r["sha256"] for r in product}),5)
        self.assertEqual(sorted(r["size"] for r in rows if r["slot"]=="content_cover"),[[900,1600],[1600,900]])
