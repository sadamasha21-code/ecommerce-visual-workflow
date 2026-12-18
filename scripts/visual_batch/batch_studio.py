"""Multi-SKU offline intake, category review and resumable gallery production."""
import argparse
import json
import sys
import uuid
import zipfile
from pathlib import Path
from types import SimpleNamespace
from PIL import Image, ImageOps

sys.dont_write_bytecode = True
from intake import read, scan, sha, write
from production import (active_folder, exclusive, profile, recipe, run_batch, studio,
                        validate_context, delivery_state, preview_files)
from report import STATE, contact_sheets, report_html, report_notice
from review_binding import validate_review_set


def parser():
    cli=argparse.ArgumentParser(description=__doc__)
    commands=cli.add_subparsers(dest="action",required=True)
    compose=commands.add_parser("compose", help="按国家、平台、商品与已核素材选图型并排出审阅稿")
    compose.add_argument("--brief", type=Path, required=True)
    compose.add_argument("--out", type=Path, required=True)
    compose.add_argument("--batch", type=Path, help="从冻结批次按 SKU 与照片编号取图")
    s=commands.add_parser("scan",help="导入原照并分类")
    for name in ("photos","batch"):
        s.add_argument("--"+name,required=True,type=Path)
    for name in ("references","mapping","taxonomy"):
        s.add_argument("--"+name,type=Path)
    s.add_argument("--platforms",required=True,help="例如 ebay,wildberries")
    s.add_argument("--categories",help="已知经营范围，例如 C10,C11；默认使用全目录")
    s.add_argument("--demo",action="store_true")
    s.add_argument("--ocr",choices=["auto","off"],default="auto",help="使用本机已安装 Windows OCR 读取包装品类字样")
    for cmd in ("run","report","receive","redo"):
        s=commands.add_parser(cmd)
        s.add_argument("--batch",required=True,type=Path)
        if cmd in ("run","receive","redo"):
            s.add_argument("--workers",default=2,type=int,choices=range(1,9))
        if cmd=="receive":
            s.add_argument("--task",required=True,help="status.json 中 pending.task 的完整相对路径")
            s.add_argument("--image",required=True,type=Path)
            s.add_argument("--engine",required=True)
            s.add_argument("--role-version",help="回传时核对 pending.role_version。")
            s.add_argument("--reuse-reason",help="已核实跨款或修订版复用同一母版的具体依据。")
        if cmd=="redo":
            for key in ("sku","platform","role"):
                s.add_argument("--"+key,required=True)
    return cli


def current_recipe(batch,manifest,review,sku,site):
    if sku not in manifest["skus"] or site not in manifest["platforms"]:
        raise ValueError("未知 SKU 或平台。")
    return recipe(batch,sku,manifest["skus"][sku],review[sku],manifest["allowed_categories"],site,manifest=manifest)


def refreshed_rows(batch,manifest,review,rows):
    """Refresh displayed approvals without executing jobs or changing saved attempt history."""
    result=[]
    for row in rows:
        if row["state"] not in {"delivered","review_changed","visual_rejected","awaiting_visual_review","awaiting_host"}:
            result.append(row)
            continue
        sku,site=row["sku"],row["platform"]
        try:
            expected=current_recipe(batch,manifest,review,sku,site)
            folder=active_folder(expected[-1])
            if row.get("folder")!=folder.relative_to(batch).as_posix():
                raise ValueError("批次已变更，请重新运行。")
            run=folder/"run"
            job=validate_context(run,expected)
            if row["state"] in {"delivered","review_changed"}:
                fresh=dict(sku=sku,platform=site,pending=[],folder=row["folder"],
                           demo_only=expected[2]["demo_only"],**delivery_state(batch,run))
            elif row["state"]=="awaiting_host":
                paths=[]
                for role in job["roles"]:
                    if studio.bound_receipt(run,job,role)["status"]=="generated":
                        paths.append(studio.target(run,role).relative_to(batch).as_posix())
                fresh=dict(row,images=paths)
            else:
                fresh=dict(row,images=preview_files(batch,run,job))
        except (ValueError,KeyError,OSError,TypeError,zipfile.BadZipFile) as exc:
            fresh=dict(sku=sku,platform=site,state="failed",images=[],pending=[],message=str(exc))
        result.append(fresh)
    return result


def receive(args,manifest,review):
    batch=args.batch
    pending=[(job,t) for job in read(batch/"status.json") for t in job["pending"] if t["task"]==args.task.replace("\\","/")]
    if len(pending)!=1:
        raise ValueError("此图位未在清单中等待回传。")
    job,slot=pending[0]
    if job["state"]!="awaiting_host":
        raise ValueError("该任务已不再等待回传。")
    expected=current_recipe(batch,manifest,review,job["sku"],job["platform"])
    run=active_folder(expected[-1])/"run"
    task=run/"tasks"/(slot["role"]+".json")
    if task.resolve()!=(batch/slot["task"]).resolve() or sha(task)!=slot["task_sha256"]:
        raise ValueError("分镜或选图已变更，请先重新运行批次。")
    validate_context(run,expected)
    if not studio.text_present(args.engine):
        raise ValueError("请记录实际使用的宿主工具。")
    w,h=read(task)["size"]
    with Image.open(args.image) as im:
        image=ImageOps.exif_transpose(im)
        if abs(image.width/image.height/(w/h)-1)>.02:
            raise ValueError("回传图画幅与任务不符，请按原任务输出。")
    studio.receive(SimpleNamespace(run=run,role=slot["role"],image=args.image,engine=args.engine,
        role_version=getattr(args,"role_version",None) or slot.get("role_version"),
        reuse_reason=getattr(args,"reuse_reason",None)))


def redo(args,manifest,review):
    expected=current_recipe(args.batch,manifest,review,args.sku,args.platform)
    base=expected[-1]
    run=active_folder(base)/"run"
    job=validate_context(run,expected,replacing=args.role)
    if args.role not in job["roles"]:
        raise ValueError("未知图位。")
    tag="v-"+uuid.uuid4().hex[:12]
    target=base/"revisions"/tag/"run"
    studio.fork(SimpleNamespace(run=run,role=args.role,dest=target))
    new_job,_=studio.job_source(target)
    write(base/"active.json",{"revision":tag,"job_sha256":new_job["digest"]})


def main():
    args=parser().parse_args()
    if args.action=="compose":
        from composition_engine import command
        command(args)
        return 0
    args.batch=args.batch.resolve()
    if args.action=="scan":
        platforms=[s.strip() for s in args.platforms.split(",")]
        if not platforms or len(platforms)!=len(set(platforms)):
            raise ValueError("需要唯一的平台列表。")
        for site in platforms:profile(site)
        args.platforms=platforms
        batch=scan(args)
        contact_sheets(batch,read(batch/"batch.json"))
        report_html(batch,read(batch/"batch.json"),read(batch/"review.json"),[])
        print(batch/"审阅.html")
        return 0
    if not (args.batch/"batch.json").is_file():
        if (args.batch/"review-original.json").is_file():
            report_notice(args.batch,"批次清单缺失","请恢复本次扫描的 batch.json。")
        raise ValueError("找不到导入完成的批次。")
    with exclusive(args.batch):
        if args.action!="run":
            try:
                manifest=read(args.batch/"batch.json");review=read(args.batch/"review.json")
                validate_review_set(manifest,review)
            except (ValueError,TypeError,KeyError,OSError) as exc:
                report_notice(args.batch,"批次清单核对失败",str(exc))
                raise
        if args.action=="report":
            try:
                f=args.batch/"status.json"
                rows=refreshed_rows(args.batch,manifest,review,read(f) if f.exists() else [])
                report_html(args.batch,manifest,review,rows)
            except Exception as exc:
                report_notice(args.batch,"批次审阅页刷新失败",str(exc))
                raise
            print(args.batch/"审阅.html")
            return 0
        if args.action=="receive":
            receive(args,manifest,review)
        if args.action=="redo":
            redo(args,manifest,review)
        rows=run_batch(args.batch,args.workers)
    for row in rows:
        print(row["sku"],row["platform"],STATE[row["state"]],row.get("message",""))
    return 1 if any(row.get("binding_mismatch") or row["state"] in {"failed","visual_rejected","review_changed"} for row in rows) else 0


if __name__=="__main__":
    try:
        sys.exit(main())
    except (ValueError,KeyError,OSError,TypeError) as err:
        sys.exit(str(err))
