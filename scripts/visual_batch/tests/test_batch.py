import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from batch_studio import receive, redo
from intake import read, scan, sha, write
from production import run_batch


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.photos = self.work / "photos"
        self.photos.mkdir()
        self.batch = self.work / "batch"

    def scan(self, mapping=None):
        return scan(SimpleNamespace(photos=self.photos, batch=self.batch, taxonomy=None,
                    references=None, mapping=mapping, categories=None, ocr="off",
                    demo=True, platforms=["ebay", "wildberries"]))

    def seed(self, sku, name, source="DEMO-A"):
        folder = self.photos / sku
        folder.mkdir(exist_ok=True)
        destination = folder / name
        shutil.copyfile(ROOT / "样例原照" / source / "IMG_0001.jpg", destination)
        return destination

    def test_duplicate_loose_bad_photo_and_map(self):
        self.seed("A", "front.jpg")
        self.seed("A", "copy.jpg")
        self.seed("B", "shared.jpg")
        self.seed("", "loose.jpg", "DEMO-B")
        (self.photos / "B" / "bad.png").write_bytes(b"bad")
        self.scan()
        manifest = read(self.batch / "batch.json")["skus"]
        self.assertEqual(len(manifest), 3)
        self.assertEqual(len(manifest["A"]["duplicates"]), 1)
        self.assertEqual(manifest["A"]["shared_with"], ["B"])
        self.assertEqual(len(manifest["B"]["unreadable"]), 1)
        self.assertTrue(all(not r["group_confirmed"] for r in read(self.batch / "review.json").values()))
        mapping = self.work / "mapping.csv"
        mapping.write_text("file,sku,view\nloose.jpg,Chair-1,front\n", encoding="utf-8")
        self.batch = self.work / "remapped"
        self.scan(mapping)
        self.assertTrue(read(self.batch / "review.json")["Chair-1"]["group_confirmed"])

    def test_normalization_and_tampering_are_isolated(self):
        photo = self.seed("A", "front.jpg")
        with Image.open(photo) as image:
            image.save(photo.with_suffix(".bmp"))
        photo.unlink()
        self.seed("B", "front.jpg", "DEMO-B")
        self.scan()
        manifest = read(self.batch / "batch.json")
        p = manifest["skus"]["A"]["photos"][0]
        self.assertNotEqual(p["path"], p["original_path"])
        self.assertEqual(sha(photo.with_suffix(".bmp")), p["original_sha256"])
        reviews = read(self.batch / "review.json")
        for key, label in (("A","L01"),("B","L02")):
            reviews[key]["category"] = label
        write(self.batch / "review.json", reviews)
        (self.batch / p["original_path"]).write_bytes(b"changed")
        rows = run_batch(self.batch, 2)
        self.assertTrue(all(r["state"] == "needs_review" for r in rows if r["sku"]=="A"))
        self.assertEqual({r["state"] for r in rows if r["sku"]=="B"}, {"awaiting_visual_review","awaiting_host"})

    def test_resume_invalid_return_and_single_role_redo(self):
        self.seed("A","front.jpg")
        self.scan()
        reviews = read(self.batch / "review.json")
        reviews["A"]["category"] = "L01"
        write(self.batch / "review.json", reviews)
        manifest = read(self.batch / "batch.json")
        jobs = run_batch(self.batch, 2)
        wb = next(r for r in jobs if r["platform"]=="wildberries")
        detail = self.batch / wb["images"][0]
        stamp = detail.stat().st_mtime_ns
        old_digest = sha(detail)
        self.assertEqual(run_batch(self.batch, 2), jobs)
        self.assertEqual(detail.stat().st_mtime_ns, stamp)
        wrong = self.work / "square.png"
        Image.new("RGB", (300,300), "white").save(wrong)
        request = SimpleNamespace(batch=self.batch, task=wb["pending"][0]["task"], image=wrong, engine="test")
        with self.assertRaisesRegex(ValueError, "画幅"):
            receive(request, manifest, reviews)
        reviews["A"]["name"]="Changed"
        with self.assertRaisesRegex(ValueError, "变更"):
            receive(request, manifest, reviews)
        reviews["A"]["name"]=""
        redo(SimpleNamespace(batch=self.batch,sku="A",platform="wildberries",role="hero"),manifest,reviews)
        new_rows = run_batch(self.batch,2)
        new_wb = next(r for r in new_rows if r["platform"]=="wildberries")
        self.assertNotEqual(new_wb["folder"], wb["folder"])
        self.assertEqual(new_wb["state"], "awaiting_host")
        self.assertEqual(sha(self.batch / new_wb["images"][0]),old_digest)
        self.assertEqual(sha(detail),old_digest)
        self.assertEqual(next(r for r in new_rows if r["platform"]=="ebay"),jobs[0])
        with self.assertRaisesRegex(ValueError,"等待"):
            receive(request,manifest,reviews)


if __name__=="__main__":
    unittest.main()
