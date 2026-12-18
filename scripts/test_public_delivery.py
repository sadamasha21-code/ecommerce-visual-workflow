"""Local integration test using a generated calibration grid and mock signoff."""
import contextlib
import io
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Args
import unittest
from unittest.mock import patch
from zipfile import ZipFile
from PIL import Image, ImageDraw
import delivery as d
import detail_pages as dp
from delivery import read, write
from commercial_checks import check_offer
from delivery_rules import reviewer_ok, license_issue


class PublicWorkflow(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)

    def test_release(self):
        b=self.base
        job=b/'job'
        photo=b/'front.png'
        card=read(d.ROOT/'examples/product.json')
        card['demo_only']=True
        write(b/'card.json',card)
        im=Image.new('RGB',(1200,1200),'white')
        grid=ImageDraw.Draw(im)
        for n in range(8):
            for k in range(8):
                grid.rectangle((100+125*n,100+125*k,218+125*n,218+125*k),fill=(30+20*n,60+19*k,110))
        im.save(photo)
        with contextlib.redirect_stdout(io.StringIO()):
            d.plan(Args(run=job,sku=card['sku'],request=d.ROOT/'examples/request.json',product=b/'card.json'))
            t=d.snapshot(job)['tasks'][0]
            self.assertEqual(t['state'],'awaiting_image')
            file=job/'prompts'/(t['id']+'.txt')
            a=Args(run=job,task=t['id'],image=photo,engine='test grid')
            file.write_text('changed',encoding='utf8')
            with self.assertRaises(ValueError):
                d.receive(a)
            file.write_text(t['prompt'],encoding='utf8')
            d.receive(a)
            cp=job/'copy-draft.json'
            form=job/'signed.json'
            params=Args(run=job,review=form,copy=cp)
            d.review(Args(run=job,copy=cp,dest=form))
            with self.assertRaises(ValueError):
                d.finish(params)
            rv=read(form)
            rv['reviewer']='Offline test only'
            for row in rv['images'].values():
                row.update(approved=True,observation='Test only',text_observation='Test only')
            for row in rv['copies'].values():
                row.update(approved=True,observation='Test only',language='Test',facts='Test',platform='Test')
            write(form,rv)
            write(job/'spare.json',rv)
            with self.assertRaises(ValueError):
                d.finish(Args(run=job,copy=cp,review=job/'spare.json'))
            working=job/'images'/(t['id']+'.jpg')
            raw=working.read_bytes()
            publish=d.publish
            def modify(*args):
                publish(*args)
                working.write_bytes(raw+b'changed')
            with patch.object(d,'publish',side_effect=modify),self.assertRaises(ValueError):
                d.finish(params)
            self.assertFalse((job/'delivery').exists())
            working.write_bytes(raw)
            d.finish(params)
            d.finish(params)
            with ZipFile(job/'delivery/delivery.zip') as pack:
                self.assertIsNone(pack.testzip())
            plan=b/'detail.json'
            dp.draft(Args(run=job,target='target-01',locale='zh',dest=plan,style=None))
            page=read(plan)
            page['reviewed_by']='Offline test only'
            write(plan,page)
            dp.render(Args(run=job,plan=plan,dest=b/'page',font=None))
            self.assertEqual(read(b/'page/manifest.json')['pixel_reassembly'],'passed')
            with ZipFile(b/'page/details.zip') as pack:
                self.assertIsNone(pack.testzip())

    def test_offers(self):
        for source,claim,good in [('Members only USD 89','Members only $89',True),
                                  ('Members only USD 89','USD 89',False),
                                  ('USD 89 15% off','USD 89 5% off',False),
                                  ('No free shipping','Free shipping',False)]:
            rows={'terms':dict(topic='promotion_terms',status='confirmed',value=source)}
            if good:
                check_offer(claim,rows,locale='en-US')
            else:
                with self.assertRaises(ValueError):
                    check_offer(claim,rows,locale='en-US')

    def test_authorization(self):
        self.assertFalse(reviewer_ok('TODO'))
        self.assertTrue(license_issue({'usage':'Not for commercial use'}))
        self.assertFalse(license_issue({'usage':'Free for commercial use'}))


if __name__=='__main__':
    unittest.main()
