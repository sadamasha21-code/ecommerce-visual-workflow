"""R1–R6 offline regression checks for batch scan, compose and isolated evaluation."""
import csv
import shutil
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

HERE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE))
from composition_engine import build, rule_for, select
from intake import read, scan, write
from references_v15 import evaluate
from report import report_html


def brief(**overrides):
    return {"sku":"A","category":"C07","platform":"shopify","market":"US",
            "slot":"hero","prefer":"T07",**overrides}


def asset(key,tag="whole",**overrides):
    return {"sku":"A","file":key,"tag":tag,"sha256":key,"verified":["clean_photo"],
            "crop":[0,0,1,1],**overrides}


class MapFields(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows=[]
    def handle_starttag(self,tag,attrs):
        data=dict(attrs)
        if tag=="input" and data.get("class")=="map-sku":
            self.rows.append([data[k] for k in ("data-path","value","data-view","data-title")])


class RoutingTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.folder=self.root/"photos"
        (self.folder/"A").mkdir(parents=True)
        self.photo=self.folder/"A"/"front.jpg"
        shutil.copyfile(HERE/"样例原照/DEMO-A/IMG_0001.jpg",self.photo)

    def batch(self,name="batch",title=None,rows=None):
        mapping=None
        if title or rows:
            mapping=self.root/(name+".csv")
            with mapping.open("w",encoding="utf-8-sig",newline="") as f:
                writer=csv.writer(f)
                writer.writerow(["file","sku","view","title"])
                writer.writerows(rows or [["A/"+self.photo.name,"A","hero",title]])
        dest=self.root/name
        scan(SimpleNamespace(photos=self.folder,batch=dest,taxonomy=None,references=None,
             mapping=mapping,categories="L01,L02",ocr="off",demo=True,platforms=["ebay"]))
        return dest

    def test_r1_conflicting_title_survives_filter_and_mapping_export(self):
        title='Blue rain jacket, "A&B"'
        batch=self.batch(title=title)
        manifest=read(batch/"batch.json")
        review=read(batch/"review.json")
        self.assertEqual(manifest["skus"]["A"]["title_evidence"],{"C07":title})
        self.assertFalse(review["A"]["category"])
        report_html(batch,manifest,review,[])
        html=(batch/"审阅.html").read_text("utf8")
        fields=MapFields()
        fields.feed(html)
        self.assertEqual(fields.rows[0][3],title)
        self.assertIn('["file","sku","view","title"]',html)
        self.assertIn("sku,field.dataset.view,field.dataset.title",html)
        again=self.batch("again",rows=fields.rows)
        self.assertFalse(read(again/"review.json")["A"]["category"])
        self.assertEqual(read(self.batch("valid",title="teapot")/"review.json")["A"]["category"],"L01")

    def test_r1_out_of_scope_ocr_and_mapped_prefix(self):
        with patch("intake.read_labels",return_value=({self.photo:["rain jacket"]},"test")):
            batch=self.batch()
        manifest=read(batch/"batch.json")
        self.assertIn("C07",manifest["skus"]["A"]["label_evidence"])
        review=read(batch/"review.json")
        self.assertFalse(review["A"]["category"])
        report_html(batch,manifest,review,[])
        self.photo=self.photo.rename(self.photo.with_name("B__front.jpg"))
        more=self.batch("prefix",title="Teapot")
        self.assertFalse(read(more/"review.json")["A"]["group_confirmed"])

    def test_r2_batch_scope_and_demo(self):
        batch=self.batch(title="Teapot")
        data=brief(category="L01",platform="ebay",assets=[
            dict(sku="A",tag="whole",photo="0001",verified=["clean_photo","white_background"])])
        path=self.root/"brief.json"
        write(path,data)
        self.assertIs(build(path,self.root/"good",batch)["demo_only"],True)
        review=read(batch/"review.json")
        review["A"]["category"]="C07"
        write(batch/"review.json",review)
        write(path,{**data,"category":"C07"})
        with self.assertRaisesRegex(ValueError,"批次允许范围"):
            build(path,self.root/"bad",batch)
        self.assertFalse((self.root/"bad").exists())

    def test_r2_ordinary_sources_match_market_channel_locale(self):
        valid=asset("A",market="US",channel="shopify",locale="en_US")
        for field,value in (("market","GB"),("locale","de-DE"),("channel","amazon"),("platform","amazon")):
            bad=asset("B",**{field:value})
            with self.subTest(field=field):
                self.assertEqual(select(brief(),[bad])[0]["status"],"needs_assets")
                for assets in [[bad,valid],[valid,bad]]:
                    self.assertEqual(select(brief(),assets)[2],[valid])

    def test_r3_independent_observations_only(self):
        item=dict(sku="A",family="F",category="L01",source="fixture",usage="test",
                  reviewer="offline",file=str(HERE/"样例原照/DEMO-A/IMG_0001.jpg"),ocr="teapot")
        path=self.root/"list.json"
        write(path,[item])
        original=evaluate(test=path)["modes"]
        self.assertEqual(original["with_text"]["metrics"]["automatic_candidates"],0)
        second=self.root/"recompressed.png"
        with Image.open(item["file"]) as photo:
            photo.save(second,compress_level=1)
        write(path,[item,item,dict(item,file=str(second))])
        self.assertEqual(evaluate(test=path)["modes"],original)
        for field,value in [("sku","B"),("family","G"),("category","L02"),("ocr","rain jacket")]:
            write(path,[item,dict(item,**{field:value})])
            with self.assertRaisesRegex(ValueError,"同一像素图"):
                evaluate(test=path)

    def test_r4_claims_on_headlines_and_captions(self):
        frame=brief(platform="wechat-shop",market="CN",slot="content_cover",
                    prefer="T08",headlines={"zh-CN":"衣长99厘米"})
        scene=[asset("S","scene")]
        with self.assertRaisesRegex(ValueError,"headline"):
            select(frame,scene)
        evidence={"measured_dimensions":{"sku":"A","source":"实测表","value":"衣长990 mm"}}
        data=select(dict(frame,evidence=evidence),scene)[0]
        self.assertEqual(data["headline"],"衣长99厘米")
        self.assertIn("measured_dimensions",data["claim_sources"])
        tiles=[asset(str(i),"scene",captions={"zh-CN":"衣长99厘米"}) for i in range(3)]
        frame=brief(market="CN",slot="gallery",prefer="T01")
        with self.assertRaisesRegex(ValueError,"caption"):
            select(frame,tiles)
        self.assertEqual(len(select(dict(frame,evidence=evidence),tiles)[0]["verified_claims"]),3)

    def test_r5_independent_photos_for_both_tmall_formats(self):
        for fmt,tag,key in [("portrait","scene","T17"),("landscape","whole","T18")]:
            frame=brief(platform="tmall",market="CN",slot="content_cover",
                        content_entry="live_preview",cover_format=fmt,prefer=key)
            shared=[asset("A",tag,pixel_sha256="same"),asset("B","detail",pixel_sha256="same")]
            self.assertEqual(select(frame,shared)[0]["status"],"needs_assets")
            self.assertEqual(select(frame,shared+[asset("C","detail")])[0]["selected"],key)

    def test_r6_history_is_category_scoped(self):
        for site,word in [("wechat-shop","补靠背背视"),("taobao","先看背架"),("pinduoduo","这里选包边")]:
            request=brief(platform=site,market="CN",slot="gallery")
            self.assertIn(word,str(rule_for(dict(request,category="L02"))[0]["proof"]))
            for category in ("C32","C07","C15"):
                self.assertNotIn(word,str(rule_for(dict(request,category=category))[0]["proof"]))
        for site,slot,word in [("taobao","hero","住宅家具"),("xiaohongshu","content_cover","软垫")]:
            request=brief(platform=site,market="CN",slot=slot)
            self.assertNotIn(word,str(rule_for(dict(request,category="C32"))[0]["proof"]))
            self.assertIn(word,str(rule_for(dict(request,category="L02"))[0]["proof"]))


if __name__=="__main__":
    unittest.main()
