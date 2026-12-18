"""Offline regression pairs for identity preservation and copy evidence. All data is synthetic."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from brief import apply_frame, validate_brief
from claim_checks import check_claims, length_values, scan_copy, validate_evidence, visible_text
from localized_copy import layout_count, prepare_copy, review_image_text, validate_copy
from product_data import load_products, select_product


ROOT = Path(__file__).resolve().parent


class InputTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.input = self.root / 'in' / 'raw.json'
        self.snapshot = self.root / 'out' / 'normalized.json'
        self.input.parent.mkdir()
        self.snapshot.parent.mkdir()
        self.front = self.input.parent / 'front.jpg'
        self.other = self.snapshot.parent / 'front.jpg'
        self.front.write_bytes(b'jacket fixture')
        self.raw = dict(sku="A", category="C07", common=dict(image="front.jpg", name="Jacket"))

    def convert(self, raw, dest=None, **kwargs):
        dest = dest or self.input
        dest.write_text(json.dumps(raw,ensure_ascii=False),encoding="utf8")
        return load_products(dest, **kwargs)

    def re_open(self, products, **kwargs):
        return self.convert({'schema':'product-data/v1', 'products':products}, self.snapshot, **kwargs)

    def test_h01_repeat_without_rescan_or_duplicate_sources(self):
        rows = self.convert(self.raw)
        a = rows[0]['assets'][0]
        initial = (a['asset_id'],a['sha256'],len(rows[0]['evidence']))
        self.other.write_bytes(b'chair fixture')
        self.assertEqual(self.re_open(rows),rows)
        for _ in range(3):
            rows = self.re_open(rows)
            self.assertEqual(len(rows[0]['assets']),1)
            b = rows[0]['assets'][0]
            self.assertEqual((b['asset_id'], b['sha256'],len(rows[0]['evidence'])),initial)
            self.assertEqual(Path(b['file']),self.front)
        self.front.rename(self.front.with_suffix('.saved'))
        self.assertEqual(self.re_open(rows)[0]['assets'][0]['status'],'missing')
        with self.assertRaisesRegex(ValueError,'checksum'):
            self.re_open(rows,path_map={a['asset_id']:str(self.other)})
        self.other.write_bytes(b'jacket fixture')
        restored = self.re_open(rows,path_map={a['asset_id']:str(self.other)})[0]['assets'][0]
        self.assertEqual(restored['status'],'local_verified')
        self.assertEqual(a['asset_id'],restored['asset_id'])

    def test_h01_old_file_without_checksum_and_relative_path(self):
        original = self.convert(self.raw)
        asset = original[0]['assets'][0]
        del asset['sha256']
        self.assertEqual(self.re_open(original)[0]['assets'][0]['status'],'needs_verification')
        asset['file']='front.jpg'
        self.other.write_bytes(b'other')
        self.assertEqual(self.re_open(original)[0]['assets'][0]['status'],'needs_relocation')

    def test_h02_scope_conflicts_and_card(self):
        for bad in [dict(common={"sku":"B"}),dict(localized={"en_US":{"sku":"B"}}),
                    dict(channels={"wb":{"common":{"sku":"B"}}}),dict(assets=[{"file":"front.jpg","sku":"B"}]),
                    dict(values={"channel_locale_specific":{"wb":{"ru_RU":{"sku":"B"}}}})]:
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError,"sku"):
                self.convert(dict(self.raw,**bad))
        card=dict(self.raw, name='Jacket',unknown=['water resistance'],demo_only=True,
                  confirmed=['black'],locked_features=['hood'],localized={'en_US':{'name':'Hooded jacket'}})
        row=self.convert(card)[0]
        for key in ('name','demo_only','unknown','confirmed','locked_features'):
            self.assertEqual(row[key],card[key])
        self.assertEqual(select_product(row,'shopify','en-US')['fields']['name'],'Hooded jacket')
        with self.assertRaisesRegex(ValueError,'demo_only'):
            self.convert(dict(card, localized={'ru_RU':{'demo_only':False}}))

    def test_m10_metadata_scopes_and_license_conflicts(self):
        raw=dict(self.raw,assets=[dict(file='front.jpg',role='whole',verified=['front_visible'],license='sample only')])
        assets=self.convert(raw)[0]['assets']
        self.assertEqual(len(assets),1)
        self.assertEqual(assets[0]['verified'],['front_visible'])
        self.assertEqual(assets[0]['license'],'sample only')
        self.assertEqual(assets[0]['source_fields'],['common/image','assets'])
        raw['assets'].append(dict(file='front.jpg',role='whole',market='GB',verified=['clean_photo']))
        row=self.convert(raw)[0]
        self.assertEqual(len(row['assets']),2)
        self.assertEqual(len(select_product(row,'shopify','en-US')['assets']),1)
        self.assertEqual(len(select_product(row,'shopify','en-GB')['assets']),2)
        raw['assets'].append(dict(file='front.jpg',role='whole',license='conflict'))
        with self.assertRaisesRegex(ValueError,'license'):
            self.convert(raw)
        with self.assertRaisesRegex(ValueError,'locale'):
            self.convert(dict(self.raw, channels={'shopify':{'locales':{'en_US':{
                'image':dict(file='front.jpg',locale='de_DE')}}}}))

    def test_m09_page_checks_and_csv(self):
        records=[self.raw]
        for metadata in [{'current_page':'2','last_page':'10'},{'next_page_url':'https://example.invalid/next'},
                         {'meta':{'current_page':1,'last_page':2}},{'current_page':2,'last_page':2},
                         {'links':{'prev':'previous'}},{'current_page':False},{'total':2},
                         {'current_page':1,'meta':{'current_page':'2'}}]:
            with self.subTest(metadata=metadata), self.assertRaises(ValueError):
                self.convert(dict(data=records,**metadata))
        self.assertEqual(len(self.convert(dict(data=records, meta={'last_page':1,'total':1}))),1)
        self.assertEqual(len(self.convert(dict(data=records, last_page=2,total=1,pages_merged=True))),1)
        csv=self.input.with_suffix('.csv')
        csv.write_text('sku,name,ＮＡＭＥ \nA,Coat,Chair\n',encoding='utf8')
        with self.assertRaisesRegex(ValueError,'columns 2 and 3'):
            load_products(csv)
        csv.write_text('sku,locale,name\nA,en_US,Coat\nA,ru_RU,Куртка\n',encoding='utf8')
        self.assertEqual(len(load_products(csv)[0]['localized']),2)

    def test_explicit_partial_report_cannot_be_reimported(self):
        self.input.write_text(json.dumps(dict(data=[self.raw],current_page=1,last_page=3)),encoding="utf8")
        subprocess.run([sys.executable,"-B",ROOT/"product_data.py","--input",self.input,"--out",self.snapshot,
                        "--partial-analysis"],check=True,capture_output=True)
        report=json.loads(self.snapshot.read_text("utf8"))
        self.assertEqual(report["identifiers"],["A"])
        with self.assertRaisesRegex(ValueError,"schema"):
            load_products(self.snapshot)

    def test_cli_roundtrip_and_copy_selection(self):
        self.convert(dict(self.raw,localized={'en_US':dict(title="Jacket",description="Hooded jacket.")}))
        output=self.root/'review.json'
        subprocess.run([sys.executable,'-B',ROOT/'product_data.py','--input',self.input,'--out',self.snapshot],
                       capture_output=True,check=True)
        subprocess.run([sys.executable,'-B',ROOT/'localized_copy.py','--product',self.snapshot,
                        '--channel','shopify','--locale','en-US','--out',output],capture_output=True,check=True)
        result=json.loads(output.read_text('utf8'))
        self.assertEqual(result['copy']['title'],'Jacket')
        self.assertEqual(result['sku'],'A')


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.ledger = {'measured_dimensions':{'value':'衣长 20 cm','source':'A / 2'}}

    def test_h08_context_range_tuple_inch_brackets(self):
        for valid in ("20 см","200 mm","Length 20 cm","Length (cm) 20","长度20厘米","Длина 20 см","Länge 20 cm"):
            self.assertEqual(check_claims(valid,self.ledger,"A")[0]['evidence_ids'],["measured_dimensions"])
        for unsupported in ("99 cm","10–20 cm","15至20厘米","10–20 см","99″","99 (cm)",
                            "宽 20 cm","包装长 20 cm","身高 20 厘米","20 cm x 20 cm",
                            "20 mm","≤20 cm","up to 20 cm","20 cm (packaging)","最少20厘米","Length (cm) 99",
                            "宽度(厘米)99","Width 99 in black","Width: 99"):
            with self.subTest(text=unsupported), self.assertRaises(ValueError):
                check_claims(unsupported,self.ledger,"A")
        self.assertEqual(length_values('10–20 см'),{100,200})
        self.assertEqual(length_values('20 × 30 cm'),{200,300})
        self.assertEqual(length_values('2″'),length_values("50.8 mm"))
        self.assertEqual(length_values("12,5 см"),{125})
        self.assertEqual(check_claims("85241 Patagonia Torrentshell 3L, 50mm macro lens",{}),[])
        self.assertEqual(check_claims("1200 × 1600 px",{}),[])

    def test_h08_two_points_are_not_a_range(self):
        isolated={str(n):dict(source='p2',topic='dimensions',value=f'{n}cm') for n in (10,20)}
        with self.assertRaises(ValueError):
            check_claims('10–20 cm',isolated)
        matched={'measured_dimensions':dict(source='p2',value='衣长 10–20 cm')}
        self.assertTrue(check_claims('100至200毫米',matched))
        with self.assertRaises(ValueError):
            check_claims('20 cm',matched)
        paired={'measured_dimensions':dict(source='p2',value='20 × 30 cm')}
        self.assertTrue(check_claims('200 x 300 mm',paired))
        with self.assertRaises(ValueError):
            check_claims('30 × 20 cm',paired)

    def test_h08_invalid_evidence_types(self):
        for key in ('value','source'):
            for v in [True,False,None,[],{},' ', '\u200b','[TODO]']:
                with self.subTest(key=key,v=v), self.assertRaises(ValueError):
                    validate_evidence({'a':{'source':'p2','value':'text',key:v}}, 'A')
        for bad in [dict(sku='B'), dict(status='pending'), dict(value='unknown')]:
            with self.assertRaises(ValueError):
                validate_evidence({'measured_dimensions':dict(self.ledger['measured_dimensions'],**bad)},'A')
        self.assertEqual(validate_evidence({'discount':dict(value=0,source='p2')},'A')['discount']['value'],'0')
        self.assertTrue(check_claims('Length 2 cm',{'measured_dimensions':dict(source='p2',value=20,unit='mm',axis='length')}))
        with self.assertRaises(ValueError):
            check_claims('Length 99 cm',{'measured_dimensions':{'source':'p2','value':'Length 20 cm'}},sku='X')

    def test_brief_rejects_placeholder_and_bad_measure(self):
        frame=dict(name='长度',goal='尺寸',layout='居中',evidence_ids=['x'],final_copy=['200 mm'])
        doc=dict(sku='A',platform='wb',market='RU',style_lock='neutral',frames={'size':frame},
                 evidence={'x':dict(source='card',status='confirmed',topic='dimensions',fact='衣长20 cm')})
        validate=lambda: validate_brief(doc,{'sku':'A'},dict(id='wb',market='RU'),['size'])
        self.assertEqual(apply_frame({'evidence_topic':'dimensions'},validate(),'size')['final_copy'],['200 mm'])
        frame['final_copy']=['99″']
        with self.assertRaises(ValueError):
            apply_frame({'evidence_topic':'dimensions'},validate(),'size')
        frame['final_copy']=['[TODO]']
        with self.assertRaises(ValueError):
            validate()

    def test_a6_scoped_volumes_voltage_contents(self):
        evidence={k:dict(source='A / 2',value=v) for k,v in
                  [('net_content','0.5 L'),('voltage','220 V'),('weight','1 kg'),('packaging_contents','2 件')]}
        for word in ('500 мл','220 В','1000 克','pack of 2'):
            with self.subTest(word=word):
                self.assertTrue(check_claims(word,evidence))
        for word in ('300 ml','110 V','100 g','3 pcs','电压 (V) 110','voltage: 110'):
            with self.subTest(word=word),self.assertRaises(ValueError):
                check_claims(word,evidence)
        original=dict(title='Adapter',description='Rated at 220 V',attributes={'Weight':'1000 g'})
        approved=prepare_copy({'sku':'A'},'en-SG','shopify',copy=original,evidence=evidence)
        self.assertEqual(approved['status'],'needs_review')
        self.assertTrue(approved['claim_evidence']['description'])
        original['description']='Rated at 110 V'
        self.assertEqual(prepare_copy({'sku':'A'},'en-SG','shopify',copy=original,evidence=evidence)['status'],'blocked')

    def test_condition_and_contents(self):
        scoped = {"measured_dimensions":dict(source="card",value="Length 20 cm",condition="Size XL")}
        with self.assertRaises(ValueError):
            check_claims("Length 20 cm",scoped)
        self.assertTrue(check_claims("Size XL Length 20 cm",scoped))
        items={"packaging_contents":dict(source="card",value="杯子、勺子")}
        self.assertTrue(check_claims("包装清单：勺子、杯子",items))
        with self.assertRaises(ValueError):
            check_claims("包装清单：勺子、杯子、滤网",items)

    def test_m06_no_blanks_or_placeholders(self):
        for unsupported in ('FIXME','尺寸TODO','尺寸ＴＯＤＯ','待核','材质待核','T\u200bBD','[TODO]','{{name}}'):
            self.assertTrue(scan_copy(unsupported)['hard'])
            self.assertTrue(any(i['severity']=='error' for i in validate_copy({'title':unsupported},'zh-CN')))
        for value in ('XXXL','XXXL-42','M123','X39'):
            self.assertFalse(scan_copy(value)['hard'])
        for field in [dict(bullets=['  ']), dict(description='FIXME'), dict(description='Hello',attributes={'TODO':'Cotton'})]:
            got=prepare_copy({'sku':'A'},'en-US','shopify',copy=dict(title='Coat',**field))
            self.assertIn(got['status'], ('blocked','needs_copy'))
        normal=prepare_copy({'sku':'A'},'en-US','shopify',copy=dict(title='Coat',description='Jacket',bullets=[],
                                                                   attributes={'Size':'XXXL','n':0}))
        self.assertEqual(normal['status'],'needs_review')
        for empty in (None,' ',[],{},1,False,'\u200b','\ufeff'):
            self.assertFalse(visible_text(empty))

    def test_a6_all_six_locales(self):
        for locale,title,foreign in [('zh-CN','外套','Куртка'),('ru-RU','Куртка','外套'),('de-DE','Jacke','外套'),
                                     ('en-GB','Coat','外套'),('en-US','Coat','外套'),('en-SG','Coat','外套')]:
            with self.subTest(locale=locale):
                draft=dict(title=title,description=title)
                self.assertEqual(prepare_copy({'sku':'A'},locale,'shopify',copy=draft)['status'],'needs_review')
                for wrong in [dict(title=foreign),dict(title='FIXME'),dict(description="100 cm")]:
                    self.assertEqual(prepare_copy({'sku':'A'},locale,'shopify',copy=dict(draft,**wrong))['status'],'blocked')
                hard={'title':dict(source='fixture',scope='title',max=1)}
                self.assertEqual(prepare_copy({'sku':'A'},locale,'shopify',copy=draft,limits=hard)['status'],'blocked')
                self.assertTrue(layout_count(title,locale)['count'])
        self.assertEqual(layout_count(' 外 套 ', 'zh')['count'],2)
        self.assertEqual(layout_count(' X Y ', 'ru')['count'],3)
        self.assertEqual(layout_count('Eine Jacke', 'de')['count'],2)
        self.assertEqual(layout_count('Hooded jacket', 'en')['count'],2)
        self.assertTrue(any(i['code']=='compound_layout' for i in validate_copy(
            {'title':'Geschwindigkeitsbegrenzungsschild'},'de-DE')))

    def test_a6_ocr_transcript_separation(self):
        correct = dict(overlay=['Jacket'],original=['LOGO'],expected_original=['LOGO'],confidence=.98)
        self.assertEqual(review_image_text(['Jacket'],correct)['status'],'matched')
        for observed in [None,dict(correct,overlay=[]),dict(correct,confidence=.3),dict(correct,original=['Jacket'])]:
            self.assertEqual(review_image_text(['Jacket'],observed)['status'],'needs_review')
        with self.assertRaises(ValueError):
            review_image_text([],{'confidence':True})


if __name__=='__main__':
    unittest.main()
