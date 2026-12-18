import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from composition_engine import build, input_assets, render, select, versions
from intake import read, sha, write


def brief(site="shopify", market="US", slot="gallery", **fields):
    return dict(sku="SKU1", platform=site, market=market, slot=slot,
                **({"category":"C20","goal":"识别"} | fields))


def inputs(tags):
    return [dict(tag=tag,sha256=str(i),file=str(i),crop=[0,0,1,1],unit_checked_for=["US"],
                 verified=["clean_photo","neutral_background","white_background"]) for i,tag in enumerate(tags)]


class CompositionTests(unittest.TestCase):
    def test_all_layouts_render_visible_panels_at_two_ratios(self):
        with tempfile.TemporaryDirectory() as temp:
            palette=["#254b71","#9e5148","#527748","#cba844","#8b609a"]
            paths=[]
            for i,color in enumerate(palette):
                path=Path(temp)/f"{i}.png"
                Image.new("RGB",(150,150),color).save(path)
                paths.append(path)
            from PIL import ImageColor
            for card in versions():
                count=len(card["panels"])
                assets=[{"tag":p["tag"],"path":paths[i],"crop":[0,0,1,1]} for i,p in enumerate(card["panels"])]
                result={"panels":[{"caption":""} for _ in assets]}
                for size in ((360,360),(360,480)):
                    with self.subTest(template=card["id"],size=size):
                        image=render(card,assets,result,size)
                        frequency={color:n for n,color in image.getcolors(image.width*image.height)}
                        for color in palette[:count]:
                            self.assertGreater(frequency.get(ImageColor.getrgb(color),0),size[0]*size[1]*.015)

    def test_every_layout_is_reachable_and_requires_its_evidence(self):
        for card in versions():
            with self.subTest(card=card["id"]):
                data=brief(prefer=card["id"],facts={x:"test record" for x in card["facts"]})
                if card["id"]=="T16":
                    data.update(platform="wechat-shop",market="CN")
                if card["id"]=="T17":
                    data.update(platform="xiaohongshu",market="CN",slot="content_cover")
                if card["id"]=="T18":
                    data.update(platform="tmall",market="CN",slot="content_cover",
                                content_entry="live_preview",cover_format="landscape")
                assets=inputs([p["tag"] for p in card["panels"]])
                info,_,bound=select(data,assets)
                self.assertEqual(info["selected"],card["id"])
                self.assertEqual(len(bound),len(card["panels"]))
                info,_,_=select(data,assets[1:])
                self.assertNotEqual(info.get("selected"),card["id"])

    def test_site_slot_and_country_boundaries(self):
        photos=inputs(["whole","detail","detail","detail"])
        for site,market,slot,expected in [
            ("amazon","US","hero","T07"),("amazon","GB","hero","T07"),
            ("ebay","US","gallery","T09"),("wildberries","RU","hero","T07"),
            ("wildberries","RU","gallery","T06"),("shopify","DE","hero","T06"),
            ("tiktok-shop","US","hero","T07"),("douyin","CN","hero","T07")]:
            with self.subTest(site=site,market=market,slot=slot):
                info,_,_=select(brief(site,market,slot,prefer="T06",goal="结构细节"),photos)
                self.assertEqual(info["selected"],expected)
        for data in (brief("amazon","JP","hero"),brief("amazon","GB","detail"),
                     brief("wechat-shop","GB","hero"),brief("ebay","US","detail")):
            self.assertEqual(select(data,photos)[0]["status"],"review_rules")

    def test_category_and_language(self):
        assets=inputs(["scene"]*4+["whole","label"])
        for idx in range(4):
            assets[idx]["captions"]={"en-US":"Use"}
        self.assertEqual(select(brief("douyin","CN","hero",category="C15"),assets)[0]["status"],"needs_assets")
        assets[-1]["verified"].append("front_visible")
        self.assertEqual(select(brief("douyin","CN","hero",category="C15"),assets)[0]["selected"],"T15")
        self.assertEqual(select(brief("shopify","US","hero",category="C39",goal="多场景"),assets)[0]["selected"],"T02")
        info,_,_=select(brief("shopify","DE","hero",prefer="T02"),assets)
        self.assertTrue(all(p["caption"]=="" for p in info["panels"]))

    def test_same_photo_cannot_prove_different_actions(self):
        assets=inputs(["action"]*4)
        for i,a in enumerate(assets):
            a.update(sha256="same",crop=[i*.02,0,1,1])
        info,_,_=select(brief(prefer="T04",facts={"verified_uses":"sheet"}),assets)
        self.assertEqual(info["status"],"needs_assets")

    def test_verified_facts_and_measurement_units(self):
        for cid,tag,fact in [("T11","kit","packing_list"),("T13","process","process_record"),("T14","dimension","measured")]:
            with self.subTest(template=cid):
                data=brief(prefer=cid)
                self.assertEqual(select(data,inputs([tag]))[0]["status"],"needs_assets")
                data["facts"]={fact:"vendor specification"}
                self.assertEqual(select(data,inputs([tag]))[0]["selected"],cid)
        info,_,_=select(brief("shopify","DE","detail",prefer="T14",facts={"measured":"spec"}),inputs(["dimension"]))
        self.assertEqual(info["status"],"needs_assets")

    def test_frozen_batch_binding_and_render(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp)
            p=ROOT/"示例分镜/02-WB附图.json"
            data=read(p)
            original=ROOT/"样例原照/DEMO-A/IMG_0001.jpg"
            copied=base/"original.jpg";copied.write_bytes(original.read_bytes())
            from review_binding import bind_reviews
            manifest={"batch_id":"fixture-A","allowed_categories":{"L01":"茶壶"},"platforms":["wildberries"],
                      "skus":{"DEMO-A":{"photos":[{"id":"0001","path":copied.name,"sha256":sha(copied)}]}}}
            review={"DEMO-A":{"category":"L01","group_confirmed":True}}
            bind_reviews(manifest,review)
            write(base/"batch.json",manifest)
            write(base/"review.json",review)
            for asset in data["assets"]:
                asset.pop("file");asset["photo"]="0001"
            brief_path=base/"brief.json";write(brief_path,data)
            decision=build(brief_path,base/"out",base)
            self.assertEqual(decision["selected"],"T06")
            with Image.open(base/"out/preview.jpg") as im:
                self.assertEqual(im.size,(900,1200))
            copied.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError,"校验"):
                build(brief_path,base/"another",base)
            self.assertFalse((base/"another").exists())

    def test_invalid_inputs_do_not_publish_a_partial_draft(self):
        with tempfile.TemporaryDirectory() as temp:
            base=Path(temp);p=ROOT/"示例分镜/02-WB附图.json";data=read(p)
            for a in data["assets"]:
                a["file"]=str((p.parent/a["file"]).resolve())
            data["assets"][0]["sku"]="wrong"
            with self.assertRaisesRegex(ValueError,"SKU"):
                input_assets(data,base)
            data["assets"][0]["sku"]=data["sku"]
            data["assets"][1]["captions"]["ru-RU"]="длинный " * 50
            write(base/"brief.json",data)
            with self.assertRaisesRegex(ValueError,"可读宽度"):
                build(base/"brief.json",base/"new")
            self.assertFalse((base/"new").exists())


if __name__=="__main__":
    unittest.main()
