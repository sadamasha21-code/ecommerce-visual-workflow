"""Offline production entry point checks. All claims and products are synthetic."""
import csv
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from brief import apply_frame, validate_brief
from claim_checks import check_claims, validate_evidence
from localized_copy import prepare_copy
from product_data import load_products


def fact(topic, value, **extra):
    return dict(topic=topic, value=value, source="QA", status="confirmed", sku="A", **extra)


def compare(text, record, locale="en-US"):
    return check_claims(text, {"F":record}, "A", locale=locale)


class BriefTests(unittest.TestCase):
    def setUp(self):
        self.frame = dict(name="Front", goal="Identify item", layout="Whole",
                          final_copy=["Weight 1,125.5 g"], evidence_ids=["F"])
        self.source = dict(topic="weight", fact="1125.5 g", source="QA", status="confirmed")
        self.doc = dict(sku="A", platform="amazon", market="US", style_lock="Neutral",
                        evidence={"F":self.source}, frames={"hero":self.frame})

    def prepare(self):
        brief=validate_brief(self.doc,{"sku":"A"},{"id":"amazon","market":"US"},["hero"])
        return apply_frame({},brief,"hero")

    def test_scoped_references_and_grouping(self):
        self.doc["evidence"]["out"]=dict(self.source,market="DE")
        self.assertEqual(set(self.prepare()["evidence"]),{"F"})
        for bad in (dict(market="GB"),dict(channel="ebay"),dict(locale="en-SG")):
            self.doc["evidence"]["F"]=dict(self.source,**bad)
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError,"不适用"):
                self.prepare()
        self.doc["evidence"]["F"]=dict(self.source,market="US",channel="amazon",locale="en_US")
        self.assertEqual(self.prepare()["final_copy"],["Weight 1,125.5 g"])

    def test_alias_conflict_and_idempotence(self):
        self.source["value"]="112.5 g"
        with self.assertRaisesRegex(ValueError,"fact"):
            self.prepare()
        self.source["value"]=self.source["fact"]
        self.assertTrue(self.prepare())
        original={"F":dict(self.source)}
        once=validate_evidence(original,"A")
        self.assertEqual(validate_evidence(once,"A"), once)

    def test_apply_style_uses_referenced_records_only(self):
        self.doc["style_lock"]="Neutral. Width 47 cm."
        self.doc["evidence"]["D"]=dict(self.source,topic="dimensions",fact="Width 47 cm")
        with self.assertRaisesRegex(ValueError,"47 cm"):
            self.prepare()
        self.frame["evidence_ids"].append("D")
        self.assertTrue(self.prepare())
        self.doc["style_lock"]="Price USD 50"
        with self.assertRaises(ValueError):
            self.prepare()


class MeasureTests(unittest.TestCase):
    def test_bound_comparisons(self):
        for ref, equivalent, opposite, op in [
            ("Battery life no more than 15 h","Battery life up to 15 hours","Battery life more than 15 h","le"),
            ("Battery life no less than 6 h","6+ hours battery life","Battery life less than 6 hours","ge"),
            ("最长续航时间18小时","续航至多18小时","续航18小时","le"),
            ("保温不少于90分钟","保温1小时30分钟以上","保温少于90分钟","ge"),
        ]:
            with self.subTest(ref=ref):
                row=fact("duration",ref)
                self.assertEqual(compare(equivalent,row)[0]["op"],op)
                with self.assertRaises(ValueError):
                    compare(opposite,row)

    def test_compound_time_single_total(self):
        for locale,claim in [("en-US","Battery life 6h30min"),("en-GB","390-minute battery life"),
                             ("de-DE","6 Std. 30 Minuten Akkulaufzeit"),("ru-RU","6 ч 30 мин автономной работы"),
                             ("zh-CN","续航6小时30分钟")]:
            with self.subTest(locale=locale):
                rows=compare(claim,fact("duration","Battery life 390 min"),locale)
                self.assertEqual([r["values"] for r in rows],[["390"]])
                with self.assertRaises(ValueError):
                    compare(claim,fact("duration","Battery life 30 min"),locale)
        with self.assertRaises(ValueError):
            compare("Battery life 6h65min",fact("duration","Battery life 425 min"))
        self.assertEqual(check_claims("Delivery in 90 minutes",{}),[])

    def test_quantities_and_hyphenated_units(self):
        for word in ("4-box set","4‑box set","4 boxes"):
            self.assertEqual(compare(word,fact("quantity","4 boxes"))[0]["basis"],"box")
            with self.assertRaises(ValueError):
                compare(word,fact("quantity","4 bottles"))
        self.assertEqual(check_claims("2-in-1 travel kit",{}),[])

    def test_binding_input_and_output(self):
        for source in ("Input AC 230 V / Output DC 24 V","AC230V DC24V","230VAC 24VDC",
                       "230 V AC and 24 V DC","AC 230 V → DC 24 V"):
            with self.subTest(source=source):
                ref=fact("voltage",source)
                self.assertTrue(compare("230 V AC",ref))
                self.assertTrue(compare("24 V DC",ref))
                with self.assertRaises(ValueError):
                    compare("24 V AC",ref)
        with self.assertRaises(ValueError):
            compare("AC 24 V DC",fact("voltage","AC 24 V"))

    def test_mass_is_not_load(self):
        for text in ("净重2kg 承重15kg","Net weight 2 kg and load capacity 15 kg","净重 2 kg / 承重 15 kg"):
            ref=fact("weight",text)
            self.assertTrue(compare("Load 15 kg",ref))
            self.assertTrue(compare("Net weight 2 kg",ref))
            with self.assertRaises(ValueError):
                compare("Load 2 kg",ref)

    def test_axes_and_heading_termination(self):
        ref=fact("dimensions","包装尺寸：长11 cm，宽22 cm，高33 cm。商品厚度 1 cm")
        self.assertTrue(compare("Package height 33 cm",ref))
        self.assertTrue(compare("Thickness 1 cm",ref))
        with self.assertRaises(ValueError):
            compare("Height 33 cm",ref)
        ref=fact("dimensions","Length × Width × Height: 21 × 15 × 9 cm")
        for word in ("21 × 15 × 9 cm (L × W × H)","长×宽×高 210×150×90 mm"):
            self.assertEqual(compare(word,ref)[0]["axes"],["length","width","height"])
        for word in ("W × L × H: 21×15×9 cm","Length × Width: 21×15×9 cm"):
            with self.assertRaises(ValueError):
                compare(word,ref)

    def test_fractions_and_signs(self):
        for claim in ("Diameter 1/2 in","Diameter ½ in","Diameter 1/2-inch"):
            self.assertEqual(compare(claim,fact("dimensions","Diameter 12.7 mm"))[0]["values"],["12.7"])
            with self.assertRaises(ValueError):
                compare(claim,fact("dimensions","Diameter 2 in"))
        self.assertTrue(compare("Diameter 1½ in",fact("dimensions","Diameter 38.1 mm")))
        self.assertTrue(compare("Durchmesser 1/2 Zoll",fact("dimensions","Durchmesser 12.7 mm"),"de-DE"))
        for claim in ("Diameter:−2 in","Diameter: -2 in","Diameter 1/0 in","Diameter 1/3 in"):
            with self.assertRaises(ValueError):
                compare(claim,fact("dimensions","Diameter 2 in"))

    def test_condition_cannot_be_a_unit(self):
        for topic,source,claim,size in [("dimensions","Length 2 m","length 2 m","M"),
                                        ("volume","Capacity 1.5 L","capacity 1.5 L","L")]:
            ref=fact(topic,source,condition=size)
            self.assertTrue(compare("Size "+size+" "+claim,ref))
            for line in (claim,"Size S "+claim):
                with self.assertRaises(ValueError):
                    compare(line,ref)


class InputTests(unittest.TestCase):
    def test_numeric_attribute_keeps_value(self):
        for locale,name,title in (("de-DE","Gewicht (kg)","Muster"),("ru-RU","Вес (кг)","Образец")):
            draft=dict(title=title,description=title,attributes={name:1.234})
            def verify(amount):
                return prepare_copy({"sku":"A"},locale,"shopify",copy=draft,evidence={"A":fact("weight",amount)})
            got=verify("1234 g")
            self.assertEqual(got["copy"]["attributes"][name],1.234)
            self.assertEqual(got["status"],"needs_review")
            self.assertEqual(verify("1234 kg")["status"],"blocked")

    def test_replacing_image_text_refreshes_claims(self):
        original=dict(title="QA",description="Sample",image_text=["Width 21 cm"])
        product=dict(sku="A",localized={"en-US":deepcopy(original)})
        def refresh(labels):
            return prepare_copy(product,"en-US","shopify",image_text_override=labels,
                                evidence={"F":fact("dimensions","Height 9 cm")})
        got=refresh(["Height 9 cm"])
        self.assertEqual(got["status"],"needs_review")
        self.assertEqual(got["claim_evidence"]["image_text[0]"][0]["axis"],"height")
        self.assertEqual(got["provenance"]["image_text"]["scope"],"target.images")
        self.assertEqual(refresh([])["claim_evidence"],{})
        self.assertEqual(product["localized"]["en-US"],original)

    def test_nested_category_and_csv_media(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            path=root/"card.json"
            for data in ({"localized":{"en_US":{"research_category":"C01"}}},
                         {"channels":{"shopify":{"common":{"research_category":"C01"}}}},
                         {"values":{"channel_locale_specific":{"shopify":{"en_US":{"research_category":"C01"}}}}}):
                path.write_text(json.dumps(dict(sku="A",category="C07",**data)),encoding="utf8")
                with self.assertRaisesRegex(ValueError,"research_category"):
                    load_products(path)
            for name in ("a.jpg","b.jpg"):
                (root/name).write_bytes(name.encode())
            path=root/"card.csv"
            def write(media):
                with path.open("w",encoding="utf8",newline="") as f:
                    csv.writer(f).writerows([["sku","locale","photos","name"],["A","en_US",media,"[Demo]"]])
            write(json.dumps(["a.jpg",{"file":"b.jpg","role":"detail"}]))
            product=load_products(path,{"photos":"whole"})[0]
            self.assertEqual(product["localized"]["en-US"]["name"],"[Demo]")
            self.assertEqual([(a["role"],a["status"],a["locale"]) for a in product["assets"]],
                             [("whole","local_verified","en-US"),("detail","local_verified","en-US")])
            write('["a.jpg",')
            with self.assertRaisesRegex(ValueError,"row 2"):
                load_products(path,{"photos":"whole"})


if __name__=="__main__":
    unittest.main()
