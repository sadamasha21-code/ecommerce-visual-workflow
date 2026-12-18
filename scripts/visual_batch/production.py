"""Schedule each SKU × site separately against the existing local gallery workflow."""
import hashlib
import json
import os
import sys
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from PIL import Image

from intake import ROOT, read, write, sha
from review_binding import (ReviewBindingError, active_revision, decision_digest,
                            validate_binding, validate_review_set, verify_sources)
from vision import detail_crop

sys.dont_write_bytecode = True
sys.path.insert(0,str(ROOT.parent))
import studio

EXECUTORS = {"source_framing":"source_frame","source_detail":"original_detail","reference_edit":"host_image"}


@contextmanager
def exclusive(batch):
    # OS releases the lock on process exit, including abnormal termination.
    with (batch/".batch.lock").open("a+b") as handle:
        handle.seek(0,2)
        if not handle.tell():
            handle.write(b"0");handle.flush()
        handle.seek(0)
        try:
            if os.name=="nt":
                import msvcrt
                msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(handle,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("本批次已有执行进程。") from exc
        yield


def profile(site):
    folder=studio.ROOT/"platforms"/studio.identity(site)
    return studio.config(folder,"规则"),studio.config(folder,"构图")


def active_folder(base):
    marker=active_revision(base)
    return base if marker is None else base/"revisions"/marker["revision"]


def checked_input(batch, data, review, categories):
    from intake import validate_category_ids
    validate_category_ids(categories)
    if not isinstance(review,dict):
        raise ValueError("复核项必须是对象。")
    for k in ("group_confirmed","ignore_unreadable","demo_only"):
        if k in review and type(review[k]) is not bool:
            raise ValueError(k+" 只接受 JSON 布尔值 true 或 false。")
    if not isinstance(review.get("name",""),str):
        raise TypeError("name 需为文本，未命名可省略。")
    if review.get("group_confirmed") is not True:
        raise ValueError("请确认 SKU 分组，或用文件映射重新归组。")
    if not data["photos"] or data["unreadable"] and not review.get("ignore_unreadable"):
        raise ValueError("存在不可读的原照，请替换原图或明确排除坏图。")
    if not isinstance(review.get("category"),str) or review["category"] not in categories:
        raise ValueError("品类未确定。请看原照与候选，在 review.json 中选定品类。")
    photos={p["id"]:p for p in data["photos"]}
    verify_sources(batch,data)
    if review.get("hero") not in photos:
        raise ValueError("请补充正面整件照，或核实后在归组表指定本款有效主原照编号。")
    for key in ("angle","detail"):
        if review.get(key) is not None and review[key] not in photos:
            raise ValueError(key+" 视角的照片编号不属于此 SKU。")
    if review.get("crop") is not None:
        box=review["crop"]
        if not isinstance(box,list) or len(box)!=4 or not (0<=box[0]<box[2]<=1 and 0<=box[1]<box[3]<=1):
            raise ValueError("局部裁切须为四个有效的 0–1 坐标。")
    locks=review.get("locked_features")
    if not isinstance(locks,list) or any(not isinstance(v,str) or not v.strip() for v in locks):
        raise ValueError("locked_features 需为可见商品特征的字符串数组。")
    return photos


def recipe(batch,sku,data,review,categories,site,*,manifest=None):
    studio.identity(sku)
    if manifest is None:
        manifest=read(batch/"batch.json")
    validate_binding(manifest,sku,review)
    if (site not in manifest["platforms"] or manifest["skus"][sku]!=data
            or manifest["allowed_categories"]!=categories):
        raise ValueError("当前批次的商品、平台或品类目录已变更。")
    if isinstance(review,dict) and isinstance(review.get("category"),str):
        key=review["category"].strip()
        review=dict(review,category=key if key in categories else key.upper())
    photos=checked_input(batch,data,review,categories)
    rules,plan=profile(site)
    roles=plan["default_roles"]
    original=photos[review["hero"]]
    title=review.get("name","").strip() or categories[review["category"]]
    card=dict(sku=sku,name=title,category=categories[review["category"]],
              _batch_context=dict(source=review["_review_binding"],decision_sha256=decision_digest(review,categories)),
              category_id=review["category"],
              demo_only=bool(review.get("demo_only") or data.get("demo_only")),locked_features=review["locked_features"] or
              ["以本 SKU 所选原照为准，保留可见轮廓、颜色、结构、图案和件数。"],
              unknown=["未核实的尺寸、材质、性能及随货清单"])
    if review["category"].startswith("C") and review["category"] in read(studio.ROOT/"references/market-research/index.json")["categories"]:
        card["research_category"]=review["category"]
    extras={}
    for role in roles:
        ref=review.get(role) if role in ("angle","detail") else None
        if plan["roles"][role].get("needs_other_view") and (not ref or ref==review["hero"]):
            raise ValueError(role+" 需要本 SKU 的独立视角原照。")
        if ref and ref!=review["hero"]:
            extras[role]=photos[ref]
    if "detail" in roles:
        detail=extras.get("detail",original)
        card["crops"]={"detail":review.get("crop") or detail_crop(batch/detail["path"],rules["export"]["size"])}
    # Relative input paths depend on where the review package is unpacked. Hash content and roles only.
    fingerprint=dict(schema=3,card=card,main=original["sha256"],
                     extras={k:x["sha256"] for k,x in extras.items()},rules=rules,plan=plan)
    rev=hashlib.sha256(json.dumps(fingerprint,ensure_ascii=False,sort_keys=True).encode()).hexdigest()[:16]
    card["_batch_context"]["recipe"]=rev
    return rules,roles,card,original,extras,batch/"jobs"/sku/site/rev


def validate_roles(run,job,*,replacing=None):
    for role in job["roles"]:
        task=run/"tasks"/(role+".json")
        ref=read(task)
        if sha(run/ref["reference"])!=ref["reference_sha256"]:
            raise ValueError("任务原照摘要不匹配："+role)
        receipt=run/"receipts"/(role+".json")
        if role!=replacing and receipt.exists():
            record=studio.bound_receipt(run,job,role)
            if record["task_sha256"]!=sha(task):
                raise ValueError("任务内容与回执不一致："+role)
            if record["status"]=="generated" and sha(studio.target(run,role))!=record["master_sha256"]:
                raise ValueError("已生成母版发生变化："+role)


def validate_context(run,expected,*,replacing=None):
    """Check both the internal snapshots and their relationship to this SKU and recipe."""
    rules,roles,card,original,extras,base=expected
    job,_=studio.job_source(run)
    stored=read(run/"product.json")
    extra_paths=stored.pop("extra_images",{})
    site=rules["id"]
    if (job["sku"]!=card["sku"] or job["platform"]!=site or job["market"]!=rules["market"]
            or job["roles"]!=roles or job["source_sha256"]!=original["sha256"]
            or studio.object_sha(stored)!=studio.object_sha(card)
            or not isinstance(extra_paths,dict) or set(extra_paths)!=set(extras)
            or read(run/"rules.json")!=rules or read(run/"strategy.json")!=profile(site)[1]):
        raise ValueError("当前任务与批次的 SKU、商品卡、原照或平台配置不符，请核对恢复目录。")
    for role in roles:
        task=read(run/"tasks"/(role+".json"))
        if task["reference_sha256"]!=extras.get(role,original)["sha256"]:
            raise ValueError(role+" 的实拍来源与本次选图不符。")
    if run.parent!=active_folder(base):
        raise ValueError("当前版本已变更，请重新运行批次。")
    if run.parent!=base:
        if read(base/"active.json").get("job_sha256")!=job["digest"]:
            raise ValueError("修订任务与当前版本记录不符，请核对恢复目录。")
    elif job.get("parent_digest"):
        raise ValueError("基础任务目录被替换为修订任务，请核对恢复目录。")
    validate_roles(run,job,replacing=replacing)
    return job


def preview_files(batch,run,job):
    """Never publish an unrelated JPG found beside an approved or staged image."""
    template=read(run/"review-template.json")
    images=template["images"]
    if not isinstance(images,dict) or set(images)!=set(job["roles"]):
        raise ValueError("预览清单与图位不一致。")
    files=[]
    output=read(run/"rules.json")["export"]
    for role in job["roles"]:
        task=read(run/"tasks"/(role+".json"))
        image=run/"previews"/(task["id"]+".jpg")
        receipt=studio.bound_receipt(run,job,role)
        binding=studio.preview_binding(run,job,task,receipt,output,image)
        item=images[role]
        if (not isinstance(item,dict) or item.get("file")!=image.name
                or item.get("sha256")!=binding["sha256"] or item.get("preview_id")!=studio.object_sha(binding)
                or item.get("expected_copy")!=binding["expected_copy"]
                or read(run/"preview-receipts"/(role+".json"))!=binding):
            raise ValueError("预览与当前复核模板不符。")
        files.append(image.relative_to(batch).as_posix())
    return files


def delivery_state(batch,run):
    try:
        qa=studio.verify_gallery(run,require_current=True,current_review=run.parent/"visual-review.json")
    except studio.CurrentReviewError as exc:
        return dict(state="review_changed",images=[],message=str(exc)+" 核对后重新 finish 或 redo。")
    images=[(run/"delivery"/f["file"]).relative_to(batch).as_posix() for f in qa["files"]]
    return dict(state="delivered",qa=qa["status"],images=images)


def produce(batch,sku,site,data,review,categories,*,manifest=None):
    row=dict(sku=sku,platform=site,state="needs_review",images=[],pending=[])
    try:
        expected=recipe(batch,sku,data,review,categories,site,manifest=manifest)
        rules,roles,card,original,extras,base=expected
        folder=active_folder(base)
        row["folder"]=folder.relative_to(batch).as_posix()
        folder.mkdir(parents=True,exist_ok=True)
        run=folder/"run"
        if not run.exists():
            if folder!=base:
                raise ValueError("找不到当前修订版本，请核对恢复目录。")
            source_card=dict(card)
            if extras:
                source_card["extra_images"]={k:os.path.relpath(batch/v["path"],folder) for k,v in extras.items()}
            write(folder/"card.json",source_card)
            studio.prepare(SimpleNamespace(run=run,card=folder/"card.json",image=batch/original["path"],
                platform=site,market=rules["market"],roles=None,preset=None,brief=None))
        job=validate_context(run,expected)
        review_path=folder/"visual-review.json"
        row["demo_only"]=card["demo_only"]
        if (run/"delivery").exists():
            row.update(delivery_state(batch,run))
        else:
            template=run/"review-template.json"
            for role in roles:
                task=run/"tasks"/(role+".json");task_data=read(task)
                receipt=run/"receipts"/(role+".json")
                master=studio.target(run,role)
                # A crash may have published a master before publishing its receipt.
                existing=read(receipt) if receipt.exists() else None
                if template.exists() and (existing is None or existing["status"]=="awaiting_image"):
                    # The receipt digest is part of the preview ID. Never transfer an old
                    # approval, even if deterministic local generation yields identical pixels.
                    recovery=folder/"recovered"/uuid.uuid4().hex
                    recovery.mkdir(parents=True)
                    if review_path.is_file():
                        review_path.rename(recovery/review_path.name)
                    template.rename(recovery/template.name)
                    row["message"]="回执不完整，旧模板及已有意见保存在 recovered，请重新逐图复核。"
                if master.exists() and (not existing or existing["status"]=="awaiting_image"):
                    recovery=folder/"recovered";recovery.mkdir(exist_ok=True)
                    master.rename(recovery/(role+"-"+uuid.uuid4().hex+".png"))
                if existing is None:
                    studio.dispatch(SimpleNamespace(run=run,role=role,adapter=EXECUTORS[task_data["capability"]]))
                    existing=read(receipt)
                if existing["status"]=="awaiting_image":
                    row["pending"].append(dict(role=role,role_version=job["role_versions"][role],
                        task=task.relative_to(batch).as_posix(),
                        source=(run/task_data["reference"]).relative_to(batch).as_posix(),task_sha256=sha(task)))
                elif existing["status"]!="generated":
                    raise ValueError("无法识别的图位状态。")
                elif master.exists():
                    row["images"].append(master.relative_to(batch).as_posix())
            if row["pending"]:
                row["state"]="awaiting_host"
                return row
            if not template.exists():
                studio.stage(SimpleNamespace(run=run))
            row["images"]=preview_files(batch,run,job)
            if review_path.exists():
                actual=read(review_path)
                if (not isinstance(actual,dict) or not isinstance(actual.get("images"),dict)
                        or any(not isinstance(item,dict) or not studio.text_present(item.get("note"))
                               for item in actual["images"].values())):
                    raise ValueError("请逐图填写观察结论。")
                try:
                    studio.finish(SimpleNamespace(run=run,review=review_path))
                except ValueError as err:
                    qa_file=run/"qa-report.json"
                    if not str(err).startswith("交付已阻止") or not qa_file.is_file():
                        raise
                    row.update(state="visual_rejected",message="、".join(read(qa_file)["failures"]))
                    return row
                row.update(delivery_state(batch,run))
            else:
                row["state"]="awaiting_visual_review"
    except (OSError,ValueError,KeyError,TypeError,zipfile.BadZipFile) as err:
        if row.get("folder") or isinstance(err,TypeError):row["state"]="failed"
        if isinstance(err,ReviewBindingError):row["binding_mismatch"]=True
        row["images"]=[]
        row["pending"]=[]
        row["message"]=str(err)
    return row


def run_batch(batch,workers):
    from report import report_html, report_notice
    if not 1<=workers<=8:
        raise ValueError("workers 取值为 1 到 8。")
    attempt=dict(attempt_id=uuid.uuid4().hex,started=studio.stamp(),state="running")
    rows=[]
    def checkpoint():
        write(batch/"status.json",[dict(row,attempt_id=attempt["attempt_id"]) for row in rows])
        write(batch/"attempt.json",attempt)
    report_notice(batch,"批次运行中","请等待本次复核完成后刷新页面。")
    try:
        checkpoint()
        manifest=read(batch/"batch.json")
        reviews=read(batch/"review.json")
        validate_review_set(manifest,reviews)
        if not isinstance(manifest.get("platforms"),list) or not manifest["platforms"]:
            raise ValueError("平台清单为空。")
        pairs=[(sku,site) for sku in manifest["skus"] for site in manifest["platforms"]]
        if not pairs or len({(k.casefold(),s.casefold()) for k,s in pairs})!=len(pairs):
            raise ValueError("批次任务为空或 SKU、平台重复。")
        rows=[dict(sku=k,platform=s,state="running",images=[],pending=[]) for k,s in pairs]
        checkpoint()
        def work(pair):
            sku,site=pair
            return produce(batch,sku,site,manifest["skus"][sku],reviews[sku],manifest["allowed_categories"],manifest=manifest)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures={pool.submit(work,pair):i for i,pair in enumerate(pairs)}
            for future in as_completed(futures):
                i=futures[future]
                try:
                    rows[i]=future.result()
                except Exception as error:
                    # Isolate one failed SKU while retaining KeyboardInterrupt/SystemExit.
                    rows[i].update(state="failed", message=f"{type(error).__name__}: {error}")
                checkpoint()
        if read(batch/"batch.json")!=manifest or read(batch/"review.json")!=reviews:
            raise ValueError("运行期间批次或归组表发生变化，请重新运行。")
        report_html(batch,manifest,reviews,rows)
        attempt["state"]="partial" if any(row.get("binding_mismatch") or row["state"] in {"failed","visual_rejected","review_changed"}
                                          for row in rows) else "completed"
    except Exception as exc:
        attempt.update(state="failed",message=str(exc))
        report_notice(batch,"批次运行失败",str(exc))
        raise
    finally:
        if attempt["state"]=="running":
            attempt["state"]="interrupted"
            report_notice(batch,"批次运行中断","请重新执行 batch run。")
        attempt["finished"]=studio.stamp()
        checkpoint()
        write(batch/"attempts"/(attempt["attempt_id"]+".json"),dict(attempt,rows=rows))
    return rows
