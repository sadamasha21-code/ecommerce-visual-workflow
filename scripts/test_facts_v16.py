"""Offline controls for scoped claims, commercial units, lists, and product metadata."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from claim_checks import check_claims, scope_evidence, validate_evidence
from localized_copy import prepare_copy
from product_data import load_products


def fact(topic, value, **options):
    return dict(source="fixture", topic=topic, value=value, sku="A", status="confirmed", **options)


class Facts(unittest.TestCase):
    def test_performance_duration_locales_and_same_sku(self):
        def verify(claim,ledger):
            return check_claims(claim,ledger,'DE-01',field='详情页',locale='de-DE')
        upper={"W":dict(topic="duration",value="保温最长24小时",source="本款测试样表",sku="DE-01")}
        exact={"W":dict(topic="duration",performance="heat_retention",value=1440,unit="min",
                        source="本款测试样表",sku="DE-01",status="confirmed")}
        for evidence,claims in [
            (upper,["Hält bis zu 24 Stunden warm.","Bis zu 24 Std. warm","bis zu 24 Std. heiß","Keeps hot for up to 24 hours",
                    "最长 24 小时保温","Сохраняет тепло до 24 часов"]),
            (exact,["Hält 24 h warm.","Hält 24 Stunden heiß","24h warm","24 小时保温","24-hour heat retention","24 часа тепла"])]:
            for text in claims:
                with self.subTest(text=text):
                    with self.assertRaises(ValueError):
                        verify(text,{})
                    entry=verify(text,evidence)[0]
                    self.assertEqual((entry['basis'],entry['values'],entry['evidence_ids']),
                                     ('heat_retention',['1440'],['W']))
        insulation={'W':dict(exact['W'],performance='insulation')}
        self.assertEqual(verify("24-Stunden-Isolierung",insulation)[0]["basis"],"insulation")
        for word,ev in [('24-Stunden-Isolierung',{}),('24-Stunden-Isolierung',exact),
                        ('24h cold',exact),('24 小时续航',exact),('24h warm',upper),
                        ('48h warm',exact),('24h warm',{'W':dict(exact['W'],sku='DE-02')}),
                        ('24h warm',{'W':dict(exact['W'],status='pending')})]:
            with self.assertRaises(ValueError):
                verify(word,ev)
        for word in ('Delivery in 24 hours','保温杯 24小时内发货','Model A24H','Service hours: 24 h'):
            self.assertEqual(verify(word,{}),[])

    def check(self, text, ref, locale="en-US", **kw):
        return check_claims(text, {"id":ref}, "A", locale=locale, **kw)

    def test_scoped_card_and_request(self):
        copy=dict(title="Device",description="220 V")
        for restrictions in [dict(market="GB"),dict(locale="en_GB"),dict(channel="ebay")]:
            item=fact("voltage","220 V",**restrictions)
            for source in ("card","request"):
                r=prepare_copy(dict(sku="A",evidence=[item] if source=="card" else []),
                               "en-US","shopify","US",copy=copy,
                               evidence={"V":item} if source=="request" else {})
                self.assertEqual(r["status"],"blocked")
                self.assertFalse(r["claim_sources"])
                self.assertFalse(r["source_records"])
        allowed={"V":fact("voltage","220 V",market="US",locale="en_US",channel="shopify")}
        previous=deepcopy(allowed)
        trimmed=scope_evidence(allowed,"shopify","en-US","US")
        trimmed["V"]["value"]="110 V"
        self.assertEqual(allowed,previous)
        r=prepare_copy({"sku":"A"},"en-US","shopify","US",copy=copy,evidence=allowed)
        self.assertEqual(r["status"],"needs_review")
        self.assertEqual(r["claim_evidence"]["description"][0]["evidence_ids"],["V"])
        with self.assertRaises(ValueError):
            scope_evidence({"V":dict(allowed["V"],market=["US"])},"shopify","en-US","US")

    def test_locale_formats_and_physical_equivalents(self):
        for loc,text in [("en-US","1,250.5 g"),("en-SG","1,250.5 g"),("en-GB","1,250.5 g"),
                         ("de-DE","1.250,5 g"),("ru-RU","1\u202f250,5 г"),("zh-CN","1,250.5 克")]:
            with self.subTest(locale=loc):
                self.assertEqual(self.check(text,fact("weight","1.2505 kg"),loc)[0]["values"],["1250.5"])
        for loc,text in [("en-US","1,000 g"),("de-DE","1.000 g")]:
            with self.assertRaises(ValueError):
                self.check(text,fact("weight","1 g"),loc)
            self.assertTrue(self.check(text,fact("weight","1 kg"),loc))
        for bad in ("1,20 g","1,2,3 g","1.000,1 g"):
            with self.assertRaises(ValueError):
                self.check(bad,fact("weight","120 g"))
        de=fact("volume",0.5,unit="L",locale="de-DE")
        self.assertTrue(self.check("500 ml",de,"de-DE"))
        self.assertTrue(validate_evidence({"V":de},"A")["V"]["value"].startswith("0,5"))

    def test_multipack_does_not_convert_count(self):
        left=fact("volume","2 × 0.5 L")
        for right in ("2 × 500 ml","500 ml × 2","2x500ml"):
            self.assertEqual(self.check(right,left)[0]["values"],["2","500"])
        for right in ("2000 × 500 ml","0.002 × 0.5 L","2 × 0.5 ml","500 ml"):
            with self.assertRaises(ValueError):
                self.check(right,left)
        self.assertTrue(self.check("2 bottles × 0.5 L",fact("volume","500ml × 2瓶")))
        self.assertTrue(self.check("2 × 500 g",fact("weight","2 x 0.5 kg")))
        self.assertTrue(self.check("20 × 30 cm",fact("dimensions","200 × 300 mm")))

    def test_condition_is_local_and_token_bound(self):
        folded=fact("dimensions","Length 20 cm",condition="folded")
        self.assertTrue(self.check("Folded length 20 cm",folded))
        for text in ("Unfolded length 20 cm","Not folded length 20 cm","Length 20 cm"):
            with self.assertRaises(ValueError):
                self.check(text,folded)
        size=fact("dimensions","Length 20 cm",condition="Size M")
        self.assertTrue(self.check("Size M, length 20 cm",size))
        for text in ("Size ML length 20 cm","Size M: blue. Size S length 20 cm"):
            with self.assertRaises(ValueError):
                self.check(text,size)

    def test_axis_and_package_labels(self):
        ref=fact("dimensions","Length 20 cm")
        self.assertTrue(self.check("20 cm in length",ref))
        for text in ("20 cm in width","Package dimensions: length 20 cm","外箱尺寸：长20cm"):
            with self.assertRaises(ValueError):
                self.check(text,ref)
        package=fact("dimensions","包装尺寸：长10cm，宽20cm")
        self.assertTrue(self.check("Package dimensions: width 20 cm",package))
        with self.assertRaises(ValueError):
            self.check("Width 20 cm",package)

    def test_counter_and_load_are_bound(self):
        bottles=fact("quantity","2 瓶")
        self.assertTrue(self.check("2 bottles",bottles))
        self.assertTrue(self.check("2-pack",fact("quantity","2 pieces")))
        for other in ("2 盒","2 套","2 罐","2 packs","2 pairs"):
            with self.assertRaises(ValueError):
                self.check(other,bottles)
        mass=fact("net_weight","净重 20 kg")
        self.assertTrue(self.check("Net weight 20 kg",mass))
        for other in ("承重 20 kg","Max load 20 kg","Weight capacity 20 kg"):
            with self.assertRaises(ValueError):
                self.check(other,mass)
        self.assertTrue(self.check("承重20 kg",fact("weight","Maximum load 20 kg")))

    def test_pack_list_keeps_decimals_models_and_continuations(self):
        source={"kit":fact("contents","包装清单：0.5 L 水壶、杯盖"),
                "v":fact("volume","500 ml",object="package")}
        ok=check_claims("包装清单：0.5 L 水壶、杯盖",source,"A",locale="zh-CN")
        self.assertIn("杯盖",ok[-1]["items"])
        self.assertTrue(check_claims("包装清单：杯盖、0.5 L 水壶",source,"A",locale="zh-CN"))
        for bad in ("包装清单：0.5 L 水壶、滤网","包装清单：0.5 L 水壶、杯盖\n滤网"):
            with self.assertRaises(ValueError):
                check_claims(bad,source,"A",locale="zh-CN")
        model=fact("contents","Package contents: Model X.2, charger")
        self.assertTrue(self.check("Package contents: charger\nModel X.2",model))
        with self.assertRaises(ValueError):
            self.check("Package contents: Model X.2, filter",model)

    def test_voltage_and_capacity(self):
        ac=fact("voltage","AC 220 V")
        self.assertTrue(self.check("220VAC",ac))
        for bad in ("110VAC","AC110V","220 V DC","DC220V"):
            with self.assertRaises(ValueError):
                self.check(bad,ac)
        self.assertTrue(self.check("Size: 1L water bottle",fact("volume","1000 ml")))
        with self.assertRaises(ValueError):
            self.check("Size: 1L water bottle",fact("volume","500 ml"))

    def test_camera_setup_rejects_unverified_product_dimensions(self):
        for field in ("camera_setup","focal_length","description"):
            for word in ("2 in 1 travel kit","Patagonia Torrentshell 3L jacket","85 mm lens","焦距 85mm"):
                self.assertEqual(check_claims(word,{},"A",field=field),[])
            for bad in ("Product length 99 mm","Camera lens case length 99 mm","Length 2 in"):
                with self.assertRaises(ValueError):
                    check_claims(bad,{},"A",field=field)


class Inputs(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base=Path(folder.name)
        (self.base/"photo.jpg").write_bytes(b"local digest fixture")
        self.card=dict(sku="A",category="C07",common=dict(name="Jacket",image="photo.jpg"))

    def convert(self,record):
        path=self.base/'input.json'
        path.write_text(json.dumps(record),encoding="utf8")
        return load_products(path)[0]

    def test_empty_metadata_does_not_make_a_snapshot(self):
        card=dict(self.card,assets=[],warnings=[],evidence=[],localized={},channels={},
                  configurable_attributes=[],variant_structure=None)
        item=self.convert(card)
        self.assertEqual(item['assets'][0]["status"],"local_verified")
        self.assertEqual(len(item["evidence"]),2)
        self.assertEqual(self.convert(item),item)
        self.assertEqual(self.convert({"schema":"product-data/v1","products":[item]}),item)

    def test_explicit_id_beats_generated_id_in_either_order(self):
        named=dict(file="photo.jpg",role="whole",asset_id="front")
        extra=dict(file="photo.jpg",role="whole",verified=["front_visible"])
        for first,second in [(named,extra),(extra,named)]:
            assets=self.convert(dict(self.card,common={"image":first},assets=[second]))['assets']
            self.assertEqual(len(assets),1)
            self.assertEqual(assets[0]['asset_id'],"front")
            self.assertEqual(assets[0]['verified'],["front_visible"])
        with self.assertRaises(ValueError):
            self.convert(dict(self.card,assets=[named,dict(named,asset_id="other")]))

    def test_category_alias(self):
        self.assertEqual(self.convert(dict(self.card,common={"research_category":" c07 "}))["category"],"C07")
        with self.assertRaises(ValueError):
            self.convert(dict(self.card,common={"research_category":"C01"}))

    def test_single_page_navigation(self):
        links=[{"label":"prev","url":None},{"active":True,"label":"1","url":"one"},{"label":"next","url":None}]
        meta=dict(current_page=1,last_page=1,total=1,links=links)
        self.assertEqual(self.convert(dict(data=[self.card],meta=meta))["sku"],"A")
        for patch in (dict(links=links+[dict(url="two")]),dict(last_page=2),dict(total=2),
                      dict(links=links+[dict(active=True)]),dict(links=links+[dict(next="page2")])):
            with self.assertRaises(ValueError):
                self.convert(dict(data=[self.card],meta=dict(meta,**patch)))


if __name__=="__main__":
    unittest.main()
