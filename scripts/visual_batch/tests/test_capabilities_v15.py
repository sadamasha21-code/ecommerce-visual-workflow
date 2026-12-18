"""Offline functional attacks for version 1.5. All artifacts stay in test directories."""
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest

from PIL import Image, ImageOps

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from capabilities import coverage
from composition_engine import CONFIG, bind, input_assets, normalize_category, rule_for, select
from intake import read, scan, sha, write
from label_text import category_decision
from references_v15 import evaluate, register
from visual_review import duplicate_review, evaluate_pairs

SOURCE=ROOT/"样例原照/DEMO-B/IMG_0001.jpg"


def brief(**fields):
    return dict({"sku":"A","category":"C07","platform":"shopify","market":"US",
                 "slot":"gallery","facts":{"measured":"产品量测记录"}}, **fields)


class CapabilitiesTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp=Path(folder.name)

    def scan(self, folder, mapping=None, references=None):
        dest=self.tmp/"out"
        scan(SimpleNamespace(photos=folder,batch=dest,taxonomy=None,references=references,
             mapping=mapping,categories=None,ocr="off",demo=True,platforms=["ebay"]))
        return read(dest/"batch.json")["skus"],read(dest/"review.json")

    def test_category_whitespace_does_not_remove_clothing_rules(self):
        for value in ("C07","c07 "," 冲锋衣／雨衣"):
            rule,_,_=rule_for(brief(category=value,platform="temu",slot="hero"),"")
            self.assertEqual(rule["size"],[1350,1800])
            self.assertEqual(rule["file_check"]["aspect"],[3,4])
        for invalid in ("",None,"NOPE",False,{}):
            with self.assertRaises(ValueError):
                select(brief(category=invalid),[])
        for key,name in read(ROOT/"catalog.json").items():
            self.assertEqual(normalize_category(name),key)

    def test_scoped_evidence_t18_and_group_rules(self):
        assets=[dict(sku="A",tag=tag,file=tag,sha256=tag,verified=["clean_photo"],crop=[0,0,1,1])
                for tag in ("whole","detail")]
        for category in ("L02","C07"):
            data,_,_=select(brief(platform="tmall",market="CN",slot="content_cover",
                     content_entry="live_preview",cover_format="landscape",category=category),assets)
            self.assertEqual(data["selected"],"T18")
            self.assertEqual("椅" in data["name"],category=="L02")
            self.assertEqual("椅" in str(data["evidence"]),category=="L02")
        for site in ("tiktok-shop","douyin"):
            self.assertIs(read(CONFIG/"platforms"/(site+".json"))["gallery_set"]["distinct"],True)

    def test_market_filter_precedes_selection(self):
        def asset(key,markets):
            return dict(sku="A",file=key,sha256=key,tag="dimension",verified=["clean_photo"],
                        crop=[0,0,1,1],unit_checked_for=markets)
        gb,us=asset("GB",["GB"]),asset("US",["US"])
        for assets in ([gb,us],[us,gb]):
            result,_,chosen=select(brief(prefer="T14"),assets)
            self.assertEqual(chosen,[us])
            self.assertEqual(result["selected"],"T14")
            self.assertEqual(select(brief(dimension_asset_id="GB"),assets)[0]["status"],"needs_assets")
        for invalid in ("AUS",["AUS"],"US",["GB"],None,["US","INVALID"],[]):
            self.assertEqual(select(brief(prefer="T14"),[asset("bad",invalid)])[0]["status"],"needs_assets")
        self.assertEqual(select(brief(prefer="T14"),[dict(us,sku="B")])[0]["status"],"needs_assets")

    def test_panel_assignment_reserves_the_only_eligible_picture(self):
        asset=dict(tag="scene",sha256="one",file="1",crop=[0,0,1,1])
        options=[asset,dict(asset,sha256="two",file="2"),dict(asset,tag="action")]
        card=dict(panels=[dict(tag="scene"),dict(tag="action")],facts=[])
        chosen,issues=bind(card,options,{},[],brief())
        self.assertEqual(issues,[])
        self.assertEqual([a["sha256"] for a in chosen],["two","one"])

    def test_false_string_is_not_group_confirmation(self):
        write(self.tmp/"batch.json",{"skus":{"A":{"photos":[]}}})
        for val in ("false",False,1,None):
            write(self.tmp/"review.json",{"A":{"category":"C07","group_confirmed":val}})
            with self.assertRaisesRegex(ValueError,"归组"):
                input_assets(brief(),self.tmp,self.tmp)

    def test_identical_pixels_and_rounded_crops(self):
        inputs=[]
        with Image.open(SOURCE) as source:
            for i in (1,3,7):
                file=self.tmp/f"photo{i}.png"
                source.save(file,compress_level=i)
                inputs.append(dict(sku="A",file=file.name,verified=["clean_photo"],tag="scene"))
        assets=input_assets(brief(assets=inputs),self.tmp)
        self.assertEqual(len({a["sha256"] for a in assets}),3)
        self.assertEqual(len({a["pixel_sha256"] for a in assets}),1)
        self.assertNotEqual(select(brief(prefer="T01"),assets)[0].get("selected"),"T01")
        detail=[dict(a,tag="detail",crop=[.2+i*.0000001,.2,.4,.5]) for i,a in enumerate(inputs)]
        whole=dict(inputs[0],tag="whole")
        assets=input_assets(brief(assets=[whole]+detail),self.tmp)
        self.assertNotEqual(select(brief(prefer="T06"),assets)[0].get("selected"),"T06")

    def test_shared_pixel_identity_and_signals(self):
        source=self.tmp/"original"
        for sku,compression in (("A",2),("B",7)):
            (source/sku).mkdir(parents=True)
            with Image.open(SOURCE) as image:
                image.save(source/sku/"one.png",compress_level=compression)
                if sku=="A":
                    image.save(source/sku/"two.png",compress_level=6)
        data,review=self.scan(source)
        self.assertEqual(data["A"]["shared_with"],["B"])
        self.assertEqual(len(data["A"]["photos"]),1)
        self.assertEqual(len(data["A"]["duplicates"]),1)
        self.assertFalse(any(v["group_confirmed"] for v in review.values()))
        key,reason,_=category_decision([dict(category="L02",similarity=1)],"外观匹配",{},
                     ["rain jacket"],read(ROOT/"catalog.json"),read(ROOT/"label-terms.json"))
        self.assertIsNone(key)
        self.assertIn("冲突",reason)

    def test_mapped_title_and_conflicting_directory(self):
        source=self.tmp/"photos"
        (source/"B").mkdir(parents=True)
        shutil.copyfile(SOURCE,source/"B/front.jpg")
        mapping=self.tmp/"mapping.csv"
        mapping.write_text("file,sku,view,title\nB/front.jpg,A,front,Blue rain jacket\n",encoding="utf8")
        data,review=self.scan(source,mapping)
        self.assertIn("C07",data["A"]["title_evidence"])
        self.assertFalse(review["A"]["group_confirmed"])
        self.assertTrue(data["A"]["grouping_conflicts"])

    def test_similar_images_are_review_only(self):
        with Image.open(SOURCE) as src:
            small=src.resize((360,360))
        altered=ImageOps.expand(small,border=4,fill="white")
        page=self.tmp/"similarity.html"
        pairs=duplicate_review([("<hero>",small),("gallery",altered)],page)
        self.assertTrue(pairs)
        self.assertEqual(pairs[0]["decision"],"needs_visual_review")
        self.assertIn("&lt;hero&gt;",page.read_text("utf8"))
        small.save(self.tmp/"a.png")
        altered.save(self.tmp/"b.png")
        inverted=ImageOps.invert(small.convert("RGB"))
        inverted.save(self.tmp/"c.png")
        samples=self.tmp/"pairs.json"
        write(samples,[dict(left="a.png",right="b.png",same_view=True),
                       dict(left="a.png",right="c.png",same_view=False)])
        metrics=evaluate_pairs(samples)
        self.assertEqual(metrics["confirmed"],1)
        self.assertEqual(metrics["normal_views_flagged"],0)
        self.assertEqual(metrics["blocked_by_similarity"],0)

    def test_reference_increment_isolated_evaluation_and_coverage(self):
        index=self.tmp/"index"
        # A synthetic family exercises increment, deduplication and family isolation.
        rows=[]
        for i in range(5):
            file=self.tmp/("test-"+str(i)+".png")
            Image.new("RGB",(220,220),(100+i*12,85,31)).save(file)
            rows.append(dict(category="C07",sku="F-01",family="F",file=file.name,
                             source="offline fixture",reviewer="test",usage="test",title="rain jacket"))
        manifest=self.tmp/"input.json"
        write(manifest,rows)
        meta=register(manifest,index)
        self.assertEqual(meta["families"],1)
        self.assertEqual(meta["images"],5)
        duplicate=register(manifest,self.tmp/"next",index)
        self.assertEqual(duplicate["added"],0)
        report=evaluate(index,manifest)
        row=report["modes"]["expanded"]["rows"][0]
        self.assertIn("merchant/F",row["excluded_cases"])
        self.assertNotIn("C07",row["ranked"])
        self.assertEqual(report["modes"]["with_text"]["metrics"]["top1"],1)
        demo=evaluate(index)["modes"]["baseline"]["metrics"]
        self.assertEqual((demo["total"],demo["top1"],demo["top3"]),(2,0,0))
        self.assertEqual(coverage()["covered"],2)
        self.assertEqual(coverage(index)["covered"],3)
        self.assertEqual(coverage(index)["categories"],80)
        with self.assertRaisesRegex(ValueError,"已在内置库"):
            register(ROOT/"reference-demo.json",self.tmp/"duplicate")
        key=index/"reference-index.json"
        data=read(key)
        data["records"][0]["category"]="C01"
        write(key,data)
        with self.assertRaisesRegex(ValueError,"来源记录"):
            evaluate(index)

    def test_reference_invalid_source(self):
        f=self.tmp/"bad.json"
        write(f,[dict(read(ROOT/"reference-demo.json")[0],source=" ")])
        with self.assertRaisesRegex(ValueError,"source"):
            register(f,self.tmp/"index")
        self.assertFalse((self.tmp/"index").exists())


if __name__ == "__main__":
    unittest.main()
