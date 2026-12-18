"""Recreate the two public demo references. No network or external data used."""
import argparse
import tempfile
from pathlib import Path

import numpy as np

from intake import ROOT, read, sha, write
from vision import descriptor

SOURCES = (
    ("DEMO-A", "L01", "18722", "564fafdd600999b837544d33caa96a1609a0d7a3e053fef7687d911fd6f90e2a"),
    ("DEMO-B", "L02", "136998", "29772f49f5324dcee3818a3c892eabf154156479f9f6990b797aba9990dc8fe8"),
)


def build(out):
    if out.exists():
        raise ValueError("请指定尚不存在的输出目录。")
    catalog = read(ROOT / "catalog.json")
    manifest, sources, vectors, thumbs = [], [], [], []
    for sku, category, accession, checksum in SOURCES:
        relative = Path("样例原照") / sku / "IMG_0001.jpg"
        image = ROOT / relative
        if category not in catalog or sha(image) != checksum:
            raise ValueError("示例品类或原照 SHA-256 不符，请核对当前版本和原件。")
        vector, thumb, _ = descriptor(image)
        if sha(image) != checksum:
            raise ValueError("原照在读取期间发生变化。")
        case = "AIC-" + accession
        source = "https://www.artic.edu/artworks/" + accession
        manifest.append(dict(sku=sku, category=category, family=case, file=relative.as_posix(),
                             sha256=checksum, source=source, base_case=case,
                             usage="芝加哥艺术博物馆开放馆藏，限本示例用于本地程序验证。",
                             reviewer="随包来源记录见样例原照/来源.md"))
        sources.append(dict(category=category, case=case, source=source, sha256=checksum))
        vectors.append(vector)
        thumbs.append(thumb)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        staging = Path(temp) / "demo"
        staging.mkdir()
        np.savez_compressed(staging / "visual-index.npz",
                            labels=[r["category"] for r in sources],
                            cases=[r["case"] for r in sources],
                            vectors=np.stack(vectors), thumbs=np.stack(thumbs))
        write(staging / "reference-sources.json", sources)
        write(staging / "reference-demo.json", manifest)
        staging.rename(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="保存 3 个索引文件的新目录")
    try:
        build(parser.parse_args().out)
    except (ValueError, OSError) as error:
        parser.error(str(error))
