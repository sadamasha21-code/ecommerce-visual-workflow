"""Scoped data and asset regression checks. All fixture values are artificial test data."""
import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts'))
from product_data import load_products, select_product, digest


class ProductDataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.file = self.root / 'products.json'

    def tearDown(self):
        self.temp.cleanup()

    def read(self, value):
        self.file.write_text(json.dumps(value), 'utf8')
        return load_products(self.file)

    def test_exact_scopes_and_falsy_values(self):
        p = self.read({'sku': 'TEST', 'category': 'C07', 'values': {
            'common': {'sku': 'TEST', 'quantity': 0, 'enabled': False, 'title': 'Base'},
            'locale_specific': {'ru_RU': {'title': 'RU'}, 'en_US': {'title': 'EN'}},
            'channel_specific': {'wb': {'quantity': 2}},
            'channel_locale_specific': {'wb': {'ru_RU': {'title': 'WB RU'}}}}})[0]
        selected = select_product(p, 'wb', 'ru-RU')
        self.assertEqual(selected['fields']['title'], 'WB RU')
        self.assertFalse(selected['fields']['enabled'])
        self.assertEqual(select_product(p, 'ozon', 'ru-RU')['fields']['title'], 'RU')
        self.assertEqual(select_product(p, 'ozon', 'en-GB')['fields']['title'], 'Base')
        self.assertEqual(select_product(p, 'ozon', 'ru-RU')['fields']['quantity'], 0)
        self.assertEqual(selected['field_sources']['title'], 'channels/wb/locales/ru-RU')

    def test_local_asset_and_mismatch(self):
        image = self.root / 'asset.bin'
        image.write_bytes(b'test-only bytes')
        raw = {'sku': 'TEST', 'category': 'C07', 'assets': [{'file': 'asset.bin', 'sku': 'TEST', 'role': 'whole',
                'verified': ['front_visible'], 'sha256': digest(image)}]}
        p = self.read(raw)[0]
        self.assertEqual(p['assets'][0]['file'], str(image.resolve()))
        self.assertEqual(p['assets'][0]['verified'], ['front_visible'])
        raw['assets'][0]['sku'] = 'OTHER'
        with self.assertRaises(ValueError):
            self.read(raw)
        raw['assets'][0]['sku'] = 'TEST'
        raw['assets'][0]['sha256'] = 'wrong'
        with self.assertRaises(ValueError):
            self.read(raw)

    def test_csv_scoped_rows_and_conflicts(self):
        path = self.root / 'test.csv'
        with path.open('w', encoding='utf8', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerows([['channel','locale','sku','name'], ['wb','ru_RU','TEST','Имя'], ['wb','en_US','TEST','Name']])
        products = load_products(path)
        self.assertEqual(len(products), 1)
        self.assertEqual(select_product(products[0], 'wb', 'ru-RU')['fields']['name'], 'Имя')
        with path.open('a', encoding='utf8') as stream:
            stream.write('wb,ru_RU,TEST,Conflict\n')
        with self.assertRaises(ValueError):
            load_products(path)

    def test_api_page_and_duplicate_sku(self):
        with self.assertRaises(ValueError):
            self.read({'data': [{'sku':'TEST'}], 'links': {'next':'https://example.test/page2'}})
        with self.assertRaises(ValueError):
            self.read([{'sku':'TEST'}, {'sku':'TEST'}])

    def test_variant_assets_do_not_inherit(self):
        p = self.read([{'sku':'PARENT', 'assets':[{'file':'parent.jpg'}]}, {'sku':'CHILD', 'parent':'PARENT'}])[1]
        self.assertEqual(p['assets'], [])
        self.assertTrue(any('Parent' in w for w in p['warnings']))

    def test_contract_roundtrip_and_scoped_asset(self):
        p = self.read({'sku':'TEST','category':'C07','localized':{'ru_RU':{'title':'Имя'}},
                       'channels':{'wb':{'common':{'code':'A'},'locales':{'ru_RU':{'description':'Текст'}}}},
                       'assets':[{'file':'ru.jpg','locale':'ru_RU'},{'file':'en.jpg','locale':'en_US'}]})[0]
        p2 = self.read({'products':[p]})[0]
        selected = select_product(p2, 'wb', 'ru-RU')
        self.assertEqual(len(selected['assets']), 1)
        self.assertEqual(selected['fields']['description'], 'Текст')


if __name__ == '__main__':
    unittest.main()
