"""Local, synthetic reviews only. Verify the boundaries between gallery and batch."""
import contextlib
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as Args

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT.parent)]
from batch_studio import refreshed_rows, redo
from intake import read, write, scan, sha
from production import run_batch, recipe

import studio
import detail_pages


def verdict(run):
    review=read(run/"review-template.json")
    review["reviewer"]="TEST ONLY"
    for row in review["images"].values():
        row["note"]="Synthetic workflow test, no actual visual approval."
        for name in ("checks","platform_visual"):
            row[name]={k:"pass" for k in row[name]}
    return review


def make_batch(folder,same=False):
    photos=folder/"photos"
    for sku in ("A","B"):
        (photos/sku).mkdir(parents=True)
        src=ROOT/"样例原照"/("DEMO-"+("A" if same else sku))/"IMG_0001.jpg"
        shutil.copyfile(src,photos/sku/"front.jpg")
    batch=scan(Args(photos=photos,batch=folder/"batch",platforms=["ebay"],ocr="off",demo=True,
                    mapping=None,taxonomy=None,references=None,categories=None))
    reviews=read(batch/"review.json")
    for k,category in (("A","L01"),("B","L02")):
        reviews[k].update(name="Product "+k,category=category)
    write(batch/"review.json",reviews)
    return batch


def states(batch):
    with contextlib.redirect_stdout(io.StringIO()):
        return {r["sku"]:r for r in run_batch(batch,1)}


class GalleryRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp=tempfile.TemporaryDirectory(prefix="base-")
        cls.addClassCleanup(temp.cleanup)
        cls.original=make_batch(Path(temp.name))
        for item in states(cls.original).values():
            folder=cls.original/item["folder"]
            write(folder/"visual-review.json", verdict(folder/"run"))
        cls.good=states(cls.original)
        if {r["state"] for r in cls.good.values()}!={"delivered"}:
            raise AssertionError(cls.good)

    def setUp(self):
        temp=tempfile.TemporaryDirectory(prefix="gallery-")
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.batch=shutil.copytree(self.original,self.root/"batch")
        self.folder=self.batch/self.good["A"]["folder"]
        self.run_dir=self.folder/"run"
        self.review_path=self.folder/"visual-review.json"
        self.manifest=read(self.batch/"batch.json")
        self.reviews=read(self.batch/"review.json")
        quiet=contextlib.redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__,None,None,None)

    def test_g1_foreign_review_rejected_after_shared_photo_scan(self):
        batch=make_batch(self.root/"other",same=True)
        source=read(batch/"review-original.json")
        self.assertFalse(source["A"]["group_confirmed"])
        self.assertFalse(source["B"]["group_confirmed"])
        write(batch/"review.json",self.reviews)
        rows=states(batch)
        for item in rows.values():
            self.assertEqual(item["state"],"needs_review")
            self.assertTrue(item["binding_mismatch"])
        self.assertEqual(read(batch/"attempt.json")["state"],"partial")
        self.assertFalse((batch/"jobs").exists())
        source["A"].update(category="L01",group_confirmed=True)
        write(batch/"review.json",source)
        rows=states(batch)
        self.assertEqual(rows["A"]["state"],"awaiting_visual_review")
        self.assertEqual(rows["B"]["state"],"needs_review")

    def test_g1_wrong_sku_old_batch_and_source_drift(self):
        self.reviews["A"]["_review_binding"]=self.reviews["B"]["_review_binding"]
        write(self.batch/"review.json",self.reviews)
        rows=states(self.batch)
        self.assertTrue(rows["A"]["binding_mismatch"])
        self.assertEqual(rows["B"]["state"],"delivered")
        shutil.copyfile(self.original/"review.json",self.batch/"review.json")
        self.manifest["skus"]["A"]["photos"][0]["view"]="angle"
        write(self.batch/"batch.json",self.manifest)
        self.assertTrue(states(self.batch)["A"]["binding_mismatch"])
        del self.manifest["batch_id"]
        write(self.batch/"batch.json",self.manifest)
        self.assertTrue(all("重新 scan" in row["message"] for row in states(self.batch).values()))

    def test_g2_current_verdict_and_report_agree(self):
        history=read(self.batch/"status.json")
        original=read(self.review_path)
        zipped=next((self.run_dir/"delivery").glob("*.zip"))
        checksum=sha(zipped)
        self.review_path.rename(self.folder/"saved.json")
        refreshed=refreshed_rows(self.batch,self.manifest,self.reviews,history)
        self.assertEqual(next(x for x in refreshed if x["sku"]=="A")["state"],"review_changed")
        self.assertEqual(read(self.batch/"status.json"),history)
        self.assertEqual(states(self.batch)["A"]["state"],"review_changed")
        with self.assertRaisesRegex(studio.CurrentReviewError,"visual-review.json"):
            studio.finish(Args(run=self.run_dir,review=self.folder/"saved.json"))
        wrong=read(self.folder/"saved.json")
        wrong["images"]["hero"]["checks"]["identity"]="fail"
        write(self.review_path,wrong)
        args=Args(run=self.run_dir,review=self.review_path)
        with self.assertRaises(ValueError):
            studio.finish(args)
        write(self.review_path,original)
        rows=states(self.batch)
        self.assertEqual(rows["A"]["state"],"review_changed")
        self.assertEqual(rows["B"]["state"],"delivered")
        with self.assertRaises(studio.CurrentReviewError):
            detail_pages.gallery(self.run_dir)
        studio.finish(args)
        self.assertEqual(states(self.batch)["A"]["state"],"delivered")
        detail_pages.gallery(self.run_dir)
        self.assertEqual(sha(zipped),checksum)

    def test_g3_ignore_unlisted_files_in_previews_and_delivery(self):
        source=self.batch/self.good["B"]["images"][0]
        shutil.copyfile(source,self.run_dir/"delivery"/"foreign.jpg")
        self.assertEqual(states(self.batch)["A"]["images"],self.good["A"]["images"])
        self.assertNotIn("foreign.jpg",(self.batch/"审阅.html").read_text(encoding="utf8"))
        redo(Args(batch=self.batch,sku="A",platform="ebay",role="hero"),self.manifest,self.reviews)
        first=states(self.batch)["A"]
        self.assertEqual(first["state"],"awaiting_visual_review")
        current=self.batch/first["folder"]/"run"
        shutil.copyfile(source,current/"previews"/"foreign.jpg")
        self.assertEqual(states(self.batch)["A"]["images"],first["images"])
        self.assertNotIn("foreign.jpg",(self.batch/"审阅.html").read_text(encoding="utf8"))
        with self.assertRaises(studio.CurrentReviewError):
            detail_pages.gallery(self.run_dir)
        write(current.parent/"visual-review.json",verdict(current))
        self.assertEqual(states(self.batch)["A"]["state"],"delivered")

    def test_g4_reject_old_or_other_sku_restored_in_new_folder(self):
        for sku in ("A","B"):
            self.reviews["A"]["name"]="new "+sku
            write(self.batch/"review.json",self.reviews)
            target=recipe(self.batch,"A",self.manifest["skus"]["A"],self.reviews["A"],
                          self.manifest["allowed_categories"],"ebay")[-1]
            shutil.copytree(self.batch/self.good[sku]["folder"],target)
            rows=states(self.batch)
            self.assertEqual(rows["A"]["state"],"failed")
            self.assertEqual(rows["A"]["images"],[])
            self.assertEqual(rows["B"]["state"],"delivered")
            self.assertNotIn((target.relative_to(self.batch)/"run/delivery/A-ebay.zip").as_posix(),
                             (self.batch/"审阅.html").read_text(encoding="utf8"))
            with self.assertRaises(studio.CurrentReviewError):
                detail_pages.gallery(target/"run")
            with self.assertRaises(ValueError):
                redo(Args(batch=self.batch,sku="A",platform="ebay",role="hero"),self.manifest,self.reviews)

    def test_g5_unchanged_pending_role_can_arrive_first(self):
        from PIL import Image, ImageDraw
        photo=self.root/"portrait.jpg"
        fixture=Image.new("RGB",(1200,1600),"white")
        ImageDraw.Draw(fixture).rectangle((200,170,990,1380),fill="#235050")
        fixture.save(photo)
        card=self.root/"product.json"
        write(card,dict(sku="QA",name="Test",category="demo",locked_features=["hood"],demo_only=True))
        run=self.root/"original"
        studio.prepare(Args(run=run,card=card,platform="wildberries",market="RU",image=photo,
                            roles="hero,detail",preset=None,brief=None))
        for role in ("hero","detail"):
            studio.dispatch(Args(run=run,role=role,adapter="host_image"))
        other=self.root/"revised"
        studio.fork(Args(run=run,role="hero",dest=other))
        args=Args(run=other,role="detail",image=photo,engine="offline")
        studio.receive(args)
        self.assertEqual(read(other/"receipts/detail.json")["status"],"generated")
        self.assertEqual(read(run/"receipts/detail.json")["status"],"awaiting_image")
        with self.assertRaisesRegex(ValueError,"没有待回传"):
            studio.receive(args)

if __name__=="__main__":
    unittest.main()
