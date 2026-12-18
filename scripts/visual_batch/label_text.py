"""Read on-photo wording locally where Windows OCR is already present."""
import json
import os
import re
import subprocess
import tempfile
import unicodedata
from pathlib import Path
from PIL import Image
from vision import rgb

ROOT=Path(__file__).resolve().parent


def read_labels(files, mode):
    if mode=="off" or os.name!="nt":
        return {}, "已关闭" if mode=="off" else "系统无 Windows OCR"
    exe=Path(os.environ.get("SystemRoot","C:/Windows"))/"System32/WindowsPowerShell/v1.0/powershell.exe"
    if not exe.is_file():
        return {}, "未找到系统 OCR 运行环境"
    with tempfile.TemporaryDirectory() as tmp:
        temp=Path(tmp)
        inputs={}
        for i,path in enumerate(files):
            try:
                with Image.open(path) as opened:
                    picture=rgb(opened)
                    picture.thumbnail((1350,1350))
                    if picture.width<500 and picture.height<500:
                        scale=min(2,700/max(picture.size))
                        picture=picture.resize((max(1,round(picture.width*scale)),max(1,round(picture.height*scale))))
                    dest=temp/(str(i)+".png")
                    picture.save(dest)
                inputs[str(dest)]=path
            except (ValueError,OSError,Image.DecompressionBombError):
                continue
        if not inputs:return {}, "无可读原照"
        listing=temp/"files.json";out=temp/"ocr.json"
        listing.write_text(json.dumps(list(inputs)),encoding="utf8")
        try:
            proc=subprocess.run([str(exe),"-NoProfile","-NonInteractive","-File",str(ROOT/"windows_ocr.ps1"),
                                 str(listing),str(out)],capture_output=True,timeout=max(35,5*len(inputs)),
                                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            if proc.returncode or not out.exists():
                return {}, "系统 OCR 不可用，已使用外观分类"
            data=json.loads(out.read_text(encoding="utf-8-sig"))
            results={inputs[row["file"]]:row["lines"] for row in data["rows"] if "error" not in row}
            return results, data["language"]+f" · 成功读取 {len(results)}/{len(inputs)} 张"
        except (OSError,ValueError,subprocess.TimeoutExpired):
            return {}, "系统 OCR 读取失败，已使用外观分类"


def matches(lines, catalog, synonyms):
    found={}
    normalized=[(raw,unicodedata.normalize("NFKC",raw).strip().casefold()) for raw in lines]
    for key,name in catalog.items():
        # Keep the full official label. Splitting labels at "/" would, for
        # example, incorrectly match 手机壳 (a case) to 手机／整机 (a phone).
        for term in dict.fromkeys([name,*synonyms.get(key,[])]):
            token=unicodedata.normalize("NFKC",term).strip().casefold()
            for raw,line in normalized:
                if re.search("[\u3400-\u9fff]",token):
                    hit=re.sub(r"\s+","",token) in re.sub(r"\s+","",line)
                else:
                    hit=re.search(r"(?<!\w)"+re.escape(token)+r"(?!\w)",line) is not None
                if hit:
                    found[key]=raw.strip()[:140]
                    break
            if key in found:break
    return found


def reconcile(ranking, visual_reason, words, terms):
    first=ranking[0]["category"] if ranking else None
    if not words:
        return (first,visual_reason) if visual_reason else (None,None)
    if len(words)>1:
        return None,None
    key,hits=next(iter(words.items()))
    if visual_reason and first!=key:
        return None,None
    if visual_reason:
        return first,visual_reason
    literals={re.sub(r"\s+","",term).casefold() for term in terms[key]}
    exact={match["photo"] for match in hits if re.sub(r"\s+","",match["line"]).casefold() in literals}
    corroborated=any(row["category"]==key and row["similarity"]>=.78 for row in ranking)
    if exact and (corroborated or len(exact)>=2):
        return key,"独立品类字样与外观候选或第二张原照互证"
    return None,None



def category_decision(ranking, visual_reason, ocr_words, titles, catalog, terms):
    """Keep title matches separate from OCR votes. These signals never identify a SKU."""
    title_evidence = matches(titles, catalog, terms)
    signs = set(ocr_words) | set(title_evidence)
    category, reason = reconcile(ranking, visual_reason, ocr_words, terms)
    if ranking and visual_reason:
        signs.add(ranking[0]["category"])
    if len(signs)>1:
        return None, "资料、包装或外观候选冲突，待人工核对：" + "、".join(sorted(signs)), title_evidence
    if title_evidence:
        candidate = next(iter(title_evidence))
        if category == candidate:
            reason = "品名与" + reason + "一致"
        elif not category:
            reason = "商家品名提示 " + candidate + "，待核对整件或包装"
    if not category and not reason and ocr_words:
        reason = "包装文字仅作线索，待实物复核"
    return category, reason, title_evidence
