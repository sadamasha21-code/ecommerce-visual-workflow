"""Offline routing regression. All fixture changes stay in per-test directories."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as Args

from PIL import ImageChops

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT.parent)]
from composition_engine import build, input_assets, render, select, versions
from intake import read, scan, write
from label_text import matches
from review_binding import bind_reviews


def request(**changes):
    return dict({"sku":"A","platform":"shopify","market":"CN",
                 "slot":"gallery","category":"C07","demo_only":True},**changes)


def photo(tag, key="A", **changes):
    return dict(sku="A",tag=tag,file=key+".jpg",sha256=key,verified=["clean_photo"],
                crop=[0,0,1,1],**changes)


class Routing17(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp=Path(temp.name)
        self.teapot=ROOT/"样例原照/DEMO-A/IMG_0001.jpg"
        self.chair=ROOT/"样例原照/DEMO-B/IMG_0001.jpg"

    def batch(self, name, paths, taxonomy=None, mapping=None):
        src=self.tmp/(name+"-src")
        (src/"A").mkdir(parents=True)
        for filename,source in paths.items():
            shutil.copyfile(source,src/"A"/filename)
        out=scan(Args(photos=src,batch=self.tmp/name,platforms=["amazon"],taxonomy=taxonomy,
                      mapping=mapping,ocr="off",demo=True,references=None,categories=None))
        return out,read(out/"batch.json"),read(out/"review.json")

    def test_r01_headline_and_caption_only_use_applicable_evidence(self):
        images=[photo("scene",key,captions={"zh-CN":"衣长99厘米"}) for key in "ABC"]
        valid=dict(sku="A",source="本款实测",value="衣长 990 mm",topic="dimensions",
                   market="CN",locale="zh_CN",channel="shopify")
        for mismatch in ({"market":"GB"},{"locale":"de-DE"},{"channel":"amazon"}):
            wrong=dict(valid,**mismatch)
            with self.assertRaisesRegex(ValueError,"99厘米"):
                select(request(prefer="T01",evidence={"other":wrong}),images)
            result=select(request(prefer="T01",evidence={"ok":valid,"other":wrong}),images)[0]
            self.assertEqual(set(result["claim_sources"]),{"ok"})
            self.assertEqual(len(result["verified_claims"]),3)
        with self.assertRaisesRegex(ValueError,"99厘米"):
            select(request(platform="wechat-shop",slot="content_cover",prefer="T08",
                           headlines={"zh-CN":"衣长99厘米"},evidence={"other":valid}),images[:1])

    def test_r02_masked_captions_have_visible_pixels_in_every_fan_panel(self):
        card=next(c for c in versions() if c["id"]=="T05b")
        assets=[dict(path=self.teapot,tag=p["tag"],crop=[0,0,1,1]) for p in card["panels"]]
        for size in ((600,600),(600,800)):
            base=render(card,assets,{"panels":[dict(caption="") for _ in assets]},size)
            result={"panels":[dict(caption="99 cm") for _ in assets]}
            delta=ImageChops.difference(base,render(card,assets,result,size))
            for record in result["panels"]:
                area=delta.crop(record["caption_box"])
                self.assertIsNotNone(area.getbbox())
                self.assertGreater(area.convert("L").getextrema()[1],80)
            for panel in result["panels"][1:3]:
                self.assertLessEqual(panel["caption_box"][3],round(size[1]*.66))

    def test_r03_final_crop_repetition_and_alternative(self):
        def tile(box,caption):
            return dict(sku="A",file=str(self.teapot),tag="detail",crop=box,
                        captions={"zh-CN":caption},verified=["clean_photo"])
        same=[tile([x,.3,1-x,.7],caption) for x,caption in zip((0,.1,.2),"甲乙丙")]
        whole=dict(sku="A",file=str(self.teapot),tag="whole",verified=["clean_photo"])
        def compose(name,details):
            file=self.tmp/(name+".json")
            write(file,request(category="L01",prefer="T06",assets=[whole]+details))
            return build(file,self.tmp/name)
        result=compose("refused",same)
        self.assertNotEqual(result["selected"],"T06")
        self.assertIn("重复",str(next(r for r in result["candidates"] if r["id"]=="T06")))
        result=compose("reassigned",same+[tile([0,0,.35,.35],"壶把"),tile([.5,.4,.95,.9],"壶身")])
        self.assertEqual(result["selected"],"T06")
        self.assertEqual(len({p["fitted_pixel_sha256"] for p in result["panels"][1:]}),3)

    def test_r04_canonical_names_and_close_words(self):
        catalog=read(ROOT/"catalog.json")
        terms=read(ROOT/"label-terms.json")
        for key,name in catalog.items():
            self.assertEqual(set(matches([name],catalog,terms)),{key})
        self.assertEqual(set(matches(["手机壳"],catalog,terms)),{"C38"})
        self.assertEqual(set(matches(["手机 / 整机"],catalog,terms)),{"C37"})
        mapping=self.tmp/"map.csv"
        mapping.write_text("file,sku,title\nA/front.jpg,A,前开门洗衣机\n",encoding="utf8")
        _,data,review=self.batch("title",{"front.jpg":self.teapot},mapping=mapping)
        self.assertIn("C73",data["skus"]["A"]["title_evidence"])
        self.assertFalse(review["A"]["category"])

    def test_r05_reject_collisions_at_intake_and_old_batch_use(self):
        f=self.tmp/"extra.json"
        for name,catalog in (("builtin",{"c07":"茶具"}),("extra",{"M01":"餐具","m01":"餐盘"})):
            write(f,catalog)
            with self.assertRaisesRegex(ValueError,"大小写"):
                self.batch(name,{"front.jpg":self.teapot},taxonomy=f)
            self.assertFalse((self.tmp/name).exists())
        path,manifest,review=self.batch("legacy",{"front.jpg":self.teapot})
        manifest["allowed_categories"]["c07"]="茶具"
        review["A"]["category"]="c07"
        bind_reviews(manifest,review)
        write(path/"batch.json",manifest)
        write(path/"review.json",review)
        with self.assertRaisesRegex(ValueError,"大小写"):
            input_assets(request(),self.tmp,path)

    def test_c05_detail_is_neither_a_default_hero_nor_category_proof(self):
        _,manifest,review=self.batch("mixed",{"A__front.jpg":self.teapot,"A__detail.jpg":self.chair})
        self.assertFalse(review["A"]["group_confirmed"])
        self.assertIn("A__detail.jpg",manifest["skus"]["A"]["decision_reason"])
        for tag in ("angle","detail"):
            _,data,review=self.batch(tag,{tag+".jpg":self.teapot})
            self.assertIsNone(review["A"]["hero"])
            if tag=="detail":
                self.assertFalse(review["A"]["category"])
            self.assertIn("缺整件",data["skus"]["A"]["decision_reason"])
        _,_,review=self.batch("unknown",{"main.jpg":self.teapot})
        self.assertEqual(review["A"]["hero"],"0001")
        _,_,review=self.batch("duplicate",{"front.jpg":self.teapot,"detail.jpg":self.teapot})
        self.assertFalse(review["A"]["group_confirmed"])

    def test_c07_restricted_files_are_skipped_before_loading(self):
        for rule in (dict(usage="禁止商用"),dict(license="已撤销"),dict(license_scope={"production":False})):
            bad=photo("whole","missing",**rule)
            good=photo("whole","B")
            self.assertEqual(select(request(),[bad,good])[2],[good])
            context={}
            self.assertEqual(input_assets(request(assets=[bad]),self.tmp,context=context),[])
            self.assertIn(next(iter(rule)),context["scope_rejections"][0]["reason"])

    def test_c08_live_entry_and_market_notices(self):
        assets=[photo("scene"),photo("detail","B")]
        for fields in ({},{"content_entry":"live_preview"},{"cover_format":"portrait"}):
            r=select(request(platform="tmall",slot="content_cover",**fields),assets)[0]
            self.assertEqual(r["status"],"review_rules")
        batch,_,_=self.batch("amazon",{"front.jpg":self.teapot})
        for market in ("US","GB"):
            context={}
            b=request(category="L01",platform="amazon",market=market,slot="hero")
            input_assets(b,self.tmp,batch,context=context)
            self.assertEqual(context["batch_production_market"],"US")
            self.assertEqual("batch_notice" in context,market=="GB")

    def test_c09_bound_measurement_vs_legacy_source(self):
        assets=[photo("dimension",key,asset_id=key,unit_checked_for=["CN"]) for key in "AB"]
        record=dict(asset_id="B",sku="A",market="CN",channel="shopify",locale="zh-CN",
                    source="商品规格表第 5 行",status="confirmed")
        def compose(value):
            return select(request(prefer="T14",facts={"measured":value}),assets)[0]
        result=compose(record)
        self.assertEqual(result["panels"][0]["source"],"B.jpg")
        self.assertEqual(result["measurement"],record)
        for changes in ({"market":"GB"},{"channel":"tmall"},{"sku":"OTHER"},{"asset_id":"missing"},
                        {"status":"pending"},{"source":""},{"source":"SKU B 的规格表"},{"locale":"de-DE"}):
            self.assertEqual(compose(dict(record,**changes))["status"],"needs_assets")
        for source in ("未知","本款没有实测记录，不能标注尺寸","SKU B 的规格表，非本款","No measurements"):
            self.assertEqual(compose(source)["status"],"needs_assets")
        for source in ("尺寸表","无线耳机实测表","不锈钢尺寸表","Test record No. 7"):
            self.assertEqual(compose(source)["measurement"]["status"],"legacy_requires_review")


if __name__=="__main__":
    unittest.main()
