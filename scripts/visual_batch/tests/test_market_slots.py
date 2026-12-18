import tempfile
import sys
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from composition_engine import CONFIG, select
from intake import read, sha
from test_composition import brief, inputs

import demo_sites as fixture


class MarketSlotTests(unittest.TestCase):
    def test_distinct_slots_and_evidence(self):
        sources=read(CONFIG/"sources.json")
        for site in fixture.CODES:
            cfg=read(CONFIG/"platforms"/(site+".json"))
            for key in ("hero","gallery","content_cover"):
                with self.subTest(site=site,slot=key):
                    slot=cfg["slots"][key]
                    self.assertIn(slot["proof"]["grade"],{"正文","旁证","待核"})
                    self.assertTrue(slot["sources"])
                    self.assertTrue(all(sources[s]["url"].startswith("https://") for s in slot["sources"]))
                    self.assertTrue(slot["proof"]["gap"])
                    self.assertEqual(slot["mode"]=="hold",not slot["allowed"])

    def test_unknown_market_never_inherits_sources(self):
        info,card,_=select(brief("shopee","US","hero"),inputs(["whole"]))
        self.assertIsNone(card)
        self.assertEqual(info["status"],"review_rules")
        self.assertEqual(info["sources"],[])

    def test_front_and_white_background_are_selected_per_site(self):
        for site,market in (("wechat-shop","CN"),("xiaohongshu","CN"),("shopee","SG")):
            asset=inputs(["whole"])[0];asset["verified"]=["clean_photo"]
            self.assertEqual(select(brief(site,market,"hero"),[asset])[0]["status"],"needs_assets")

    def test_food_specific_source_does_not_apply_to_furniture(self):
        for cat,expected in (("C33","XHF"),("L02","XH")):
            info,_,_=select(brief("xiaohongshu","CN","gallery",category=cat),inputs(["label","detail"]))
            self.assertIn(expected,info["sources"])
            if cat=="L02":self.assertNotIn("XHF",info["sources"])

    def test_covers_and_gallery_minimum(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name)/"placements"
        fixture.rerun(folder)
        manifests=read(folder/"测试记录.json")
        rows=manifests["rows"]
        for row in rows:
            base=folder/"出图"/row["id"]
            if row["status"]=="review_rules":
                self.assertFalse((base/"preview.jpg").exists())
            else:
                self.assertEqual(sha(base/"preview.jpg"),row["sha256"])
        self.assertEqual(len(rows),36)
        self.assertEqual(sum(bool(r["sha256"]) for r in rows),34)
        wx=[r for r in rows if r["platform"]=="wechat-shop" and r["slot"]=="gallery"]
        profiles={s:read(CONFIG/"platforms"/(s+".json")) for s in fixture.CODES}
        with self.assertRaises(ValueError):fixture.audit([r for r in rows if r["id"]!=wx[0]["id"]],profiles)
        with self.assertRaises(ValueError):fixture.audit([dict(r,sha256=wx[0]["sha256"]) if r==wx[1] else r for r in rows],profiles)

    def test_content_title_only_in_requested_locale_and_slot(self):
        b=brief("xiaohongshu","CN","content_cover",prefer="T17",headlines={"en-US":"Review frame"})
        photos=inputs(["whole","scene","detail"])
        self.assertEqual(select(b,photos)[0]["headline"],"")
        b["headlines"]["zh-CN"]="从背面看扶手椅"
        self.assertEqual(select(b,photos)[0]["headline"],"从背面看扶手椅")
        b["slot"]="gallery"
        self.assertNotIn("headline",select(b,photos)[0])
