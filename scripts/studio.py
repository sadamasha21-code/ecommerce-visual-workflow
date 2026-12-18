"""Create a versioned, model-independent single-SKU image job. Python 3.8+ and Pillow."""
import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
import unicodedata
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageOps
from photo_io import photo_rgb
from image_quality import inspect_image, pixel_digest
from brief import apply_frame, validate_brief
from research import arguments as research_arguments, prepare_reference

ROOT = Path(__file__).resolve().parents[1]
REVIEW_KEYS = ("identity", "clarity", "composition", "text", "distinctness", "content")
SAFE_NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}\Z")


def identity(value):
    if not isinstance(value, str) or not SAFE_NAME.fullmatch(value):
        raise ValueError("标识符请使用英文字母、数字、下划线或连字符。")
    return value


def stamp():
    return datetime.now(timezone.utc).isoformat()


def sha(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def read(file):
    return json.loads(file.read_text(encoding="utf-8-sig"))


def write(file, data):
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_name(file.name + "." + uuid.uuid4().hex + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(file)


def config(directory, kind):
    files = list(directory.glob("*" + kind + ".md"))
    if len(files) != 1:
        raise ValueError(f"{directory} 需要恰好一篇{kind}配置。")
    block = re.findall(r"^```json\s*\n(.*?)\n```", files[0].read_text(encoding="utf-8"), re.M | re.S)
    if len(block) != 1:
        raise ValueError(f"{files[0]} 需要一个 JSON 配置块。")
    return json.loads(block[0])


def text_present(value):
    return isinstance(value, str) and any(
        not c.isspace() and unicodedata.category(c)[0] != "C" for c in value)


def object_sha(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        allow_nan=False, separators=(",", ":")).encode("utf8")).hexdigest()


def freeze(run, job):
    """Capture every dispatch input only after all roles and sources are present."""
    files = ["product.json", "rules.json", "strategy.json"]
    if job.get("brief_sha256"):
        files.append("brief.json")
    files += [p.relative_to(run).as_posix() for p in sorted((run/"source").iterdir())]
    files += ["tasks/" + role + ".json" for role in job["roles"]]
    job["inputs"] = {name: sha(run/name) for name in files}
    job["job_id"] = uuid.uuid4().hex
    job["schema"] = "gallery/v2"
    job.setdefault("role_versions", {r: uuid.uuid4().hex for r in job["roles"]})
    job.pop("digest", None)
    job["digest"] = object_sha(job)
    write(run/"job.json", job)


def prepare(args):
    directory = ROOT / "platforms" / identity(args.platform)
    rules, plan = config(directory, "规则"), config(directory, "构图")
    if rules["id"] != args.platform or plan["id"] != args.platform or args.market != rules["market"]:
        raise ValueError("当前配置与目标平台或站点不匹配。")
    card = read(args.card)
    if not isinstance(card, dict):
        raise ValueError("商品卡必须是对象。")
    sku = identity(card["sku"])
    if (not text_present(card.get("name")) or not text_present(card.get("category")) or
            type(card.get("demo_only", False)) is not bool or
            not isinstance(card.get("locked_features"), list) or
            not all(text_present(v) for v in card["locked_features"]) or
            not isinstance(card.get("unknown", []), list) or
            not all(text_present(v) for v in card.get("unknown", []))):
        raise ValueError("商品名称、品类和每条可见特征需为非空文字，demo_only 必须是布尔值。")
    if not card["locked_features"]:
        raise ValueError("商品卡缺少名称、品类或可观察的身份特征。")
    preset = {}
    if args.preset:
        if args.preset not in plan.get("presets", {}):
            raise ValueError("所选平台未配置该预设。")
        preset = plan["presets"][args.preset]
        if "export_profile" in preset:
            rules["export"].update(rules["export_profiles"][preset["export_profile"]])
    roles = args.roles.split(",") if args.roles else preset.get("roles", plan["default_roles"])
    if not roles or roles[0] != "hero" or len(roles) != len(set(roles)):
        raise ValueError("本版本的图库任务从 hero 开始，每个角色一次。")
    if any(role not in plan["roles"] for role in roles):
        raise ValueError("当前构图配置未定义全部选中图位。")
    if not args.brief and (preset.get("requires_brief") or any(plan["roles"][r].get("requires_brief") for r in roles)):
        raise ValueError("这组图位需要 --brief 分镜，以确定卖点与替代图型。")
    brief = validate_brief(read(args.brief),card,rules,roles) if args.brief else None
    research = prepare_reference(args.platform, card["category"],
                                 getattr(args, "research_category", None) or card.get("research_category"))
    with Image.open(args.image) as im:
        im.load()
        if im.format not in {"PNG","JPEG","WEBP"}:
            raise ValueError("输入须为 PNG/JPEG/WebP。")
        ext = {"PNG":"png","JPEG":"jpg","WEBP":"webp"}[im.format]
        size = ImageOps.exif_transpose(im).size
    if args.run.exists():
        raise ValueError("运行目录已存在。请另取版本名。")
    args.run.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.run.parent) as temp:
        run = Path(temp) / "job"
        (run / "source").mkdir(parents=True)
        orig = run / "source" / ("original." + ext)
        shutil.copyfile(args.image, orig)
        write(run / "product.json", card)
        write(run / "rules.json", rules)
        write(run / "strategy.json", plan)
        job = dict(sku=sku, platform=args.platform, market=args.market, category=card["category"],
                   entry=rules["entry"], roles=roles, source=orig.relative_to(run).as_posix(),
                   source_sha256=sha(orig), source_size=size, created_at=stamp())
        if args.preset:
            job["preset"] = args.preset
        if research:
            job["composition_research"] = research
        if brief:
            write(run / "brief.json", brief)
            job["brief_sha256"] = sha(run / "brief.json")
        for index, role in enumerate(roles, 1):
            identity(role)
            recipe = plan["roles"][role]
            if brief:
                recipe = apply_frame(recipe, brief, role)
            reference = orig
            if recipe.get("needs_other_view") or card.get("extra_images", {}).get(role):
                value = card.get("extra_images", {}).get(role)
                if not value:
                    raise ValueError(f"{role} 需要独立实拍角度，在商品卡 extra_images 中填入图片路径。")
                extra = getattr(args,"migration_refs",{}).get(role,args.card.parent / value)
                if sha(extra) == job["source_sha256"] or pixel_digest(extra) == pixel_digest(orig):
                    raise ValueError("补充角度与主图像素相同，请提供独立角度。")
                with Image.open(extra) as image:
                    image.load()
                    formats = {"PNG":"png","JPEG":"jpg","WEBP":"webp"}
                    if image.format not in formats:
                        raise ValueError("补充角度须为 PNG/JPEG/WebP。")
                    reference = run / "source" / (role + "." + formats[image.format])
                    shutil.copyfile(extra, reference)
            task = dict(recipe, id=f"{sku}-{args.platform}-{index:02d}-{role}", role=role,
                        reference=reference.relative_to(run).as_posix(), reference_sha256=sha(reference),
                        platform=args.platform, market=args.market, category=card["category"],
                        locked_features=card["locked_features"], unknown=card.get("unknown", []),
                        size=rules["export"]["size"], crop=card.get("crops", {}).get(role))
            task["prompt"] = "\n".join([
                f"商品：{card['name']}。用途：{recipe['goal']}。画幅：{task['size'][0]} × {task['size'][1]}。",
                "参考原图，仅使用可见角度。锁定：" + "；".join(task["locked_features"]),
                "构图：" + recipe["layout"], "背景与光线：" + recipe["background"],
                "文字：" + recipe["text"], "未知项不作展示承诺：" + "、".join(task["unknown"]),
                "保留原标识；避免新增配件、遮挡、变色或截断主体。细节图只放大指定的真实局部。"])
            if brief:
                facts = "；".join(item["fact"] for item in recipe["evidence"].values())
                task["prompt"] += "\n套图风格：" + recipe["style_lock"] + "\n该图可用依据：" + facts
            if research:
                task["composition_research"] = research
                if not brief:
                    task["prompt"] += "\n策划参考的购买问题：" + research["question"] + "。只呈现本图角色和本品实物依据支持的部分。"
            criteria = [r for r in rules["rules"] if r["key"] == "visual" and
                        r["status"] == "verified" and r["scope"] in ("gallery", role)]
            if criteria:
                task["visual_rules"] = {r["id"]:r["note"] for r in criteria}
                task["prompt"] += "\n本图平台复核项：" + "；".join(task["visual_rules"].values())
            write(run / "tasks" / (role + ".json"), task)
        freeze(run,job)
        run.rename(args.run)
    print(args.run)


def job_source(run):
    job = read(run / "job.json")
    if not isinstance(job,dict) or job.get("schema") != "gallery/v2":
        raise ValueError("这是旧版任务。请保留原档，使用 migrate 在新目录重建快照并重新复核。")
    if job.get("digest") != object_sha({k:v for k,v in job.items() if k!="digest"}):
        raise ValueError("job.json 与建档时不一致。")
    for name, original in job["inputs"].items():
        file = run/name
        if not file.is_file() or sha(file) != original:
            raise ValueError(f"{name} 与建档快照不符，请核对原件并另建修订。")
    card, rules = read(run/"product.json"), read(run/"rules.json")
    if (card["sku"] != job["sku"] or card["category"] != job["category"]
            or rules["id"] != job["platform"] or rules["market"] != job["market"]):
        raise ValueError("任务、商品卡与平台规则的 SKU、品类或市场不一致。")
    source = run / job["source"]
    if job["inputs"].get(job["source"]) != job["source_sha256"]:
        raise ValueError("原图与建档时摘要不同。")
    if job.get("brief_sha256") != job["inputs"].get("brief.json"):
        raise ValueError("分镜快照与建档时不一致。")
    for role in job["roles"]:
        task=read(run/"tasks"/(role+".json"))
        if (task["role"]!=role or task["platform"]!=job["platform"] or task["market"]!=job["market"]
                or task["reference_sha256"]!=job["inputs"].get(task["reference"])):
            raise ValueError(f"{role} 的任务单或参考图与快照不符。")
    return job, source


def mutable_job(run):
    if (run/"delivery").exists():
        raise ValueError("该版本已经交付，修改请新建修订。")
    job=job_source(run)[0]
    check_batch_job(run,job)
    return job


def check_batch_job(run,job):
    from visual_batch.review_binding import check_batch_location
    try:
        card=read(run/"product.json")
        check_batch_location(run,job,card)
    except (OSError,TypeError,ValueError,KeyError) as err:
        raise CurrentReviewError("请从完整批次的当前任务继续。"+str(err)) from err
    if card.get("_batch_context") is not None:
        return run.parent/"visual-review.json"


def task_binding(run, job, role):
    task_path = run/"tasks"/(role+".json")
    return dict(role=role, role_version=job["role_versions"][role], task_sha256=sha(task_path))


def bound_receipt(run, job, role):
    row = read(run/"receipts"/(role+".json"))
    if not isinstance(row,dict) or any(row.get(k)!=v for k,v in task_binding(run,job,role).items()):
        raise ValueError(f"{role} 回执的图位、版本或任务不匹配。")
    if row["status"] == "generated":
        if sha(target(run,role)) != row.get("master_sha256"):
            raise ValueError(f"{role} 母版与回执不同。")
    elif row["status"]!="awaiting_image":
        raise ValueError(f"{role} 回执状态未知。")
    return row


def preflight(run, task, image, fit="exact"):
    # Training fixtures may illustrate a modest enlargement, never production.
    demo = read(run/"product.json").get("demo_only") is True
    return inspect_image(image, task["size"], fit=fit, max_upscale=8 if demo else 1,
                         aspect_tolerance=.02 if fit=="exact" else None)


def target(run, role):
    return run / "masters" / (identity(role) + ".png")


def dispatch(args):
    job = mutable_job(args.run)
    if args.role not in job["roles"]:
        raise ValueError("图型不在本次计划。")
    task = read(args.run / "tasks" / (args.role + ".json"))
    source = args.run / task["reference"]
    if sha(source) != task["reference_sha256"]:
        raise ValueError("任务参考图与建档时不一致。")
    adapter = identity(args.adapter)
    path = ROOT / "adapters" / (adapter + ".py")
    spec = importlib.util.spec_from_file_location("image_adapter", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if task["capability"] not in module.CAPABILITIES:
        raise ValueError("执行器未声明当前任务需要的能力。")
    master = target(args.run, args.role)
    if master.exists():
        raise ValueError("该图已有母版。用 fork 建立新版本。")
    master.parent.mkdir(exist_ok=True)
    input_quality = preflight(args.run,task,source,"contain") if adapter=="source_frame" else None
    with tempfile.TemporaryDirectory(dir=master.parent) as temp:
        candidate = Path(temp) / "result.png"
        status = module.generate(task, source, candidate)
        receipt = dict(adapter=adapter, status=status, time=stamp(), **task_binding(args.run,job,args.role))
        if status == "generated":
            with Image.open(candidate) as im:
                im.load()
                if im.format != "PNG":
                    raise ValueError("适配器应写出 PNG 母版。")
            quality = preflight(args.run,task,candidate)
            receipt["quality"] = input_quality or quality
            receipt["master_sha256"] = sha(candidate)
            candidate.rename(master)
        elif status != "awaiting_image":
            raise ValueError("未知的适配器返回状态。")
    write(args.run / "receipts" / (args.role + ".json"), receipt)
    print(status, args.run / "tasks" / (args.role + ".json"))


def reuse_matches(run, job, role, pixels):
    """Compare decoded pixels with prior revisions and other SKUs in this scan only."""
    matches = [v for v in job.get("prior_returns",{}).get(role,[])
               if v["pixel_sha256"] == pixels]
    if not read(run/"product.json").get("_batch_context"):
        return matches
    # mutable_job has checked this location and its grouping against the current scan.
    base = run.resolve().parent
    if job.get("parent_digest"):
        base = base.parent.parent
    batch = base.parents[3]
    manifest = read(batch/"batch.json")
    for sku, data in manifest["skus"].items():
        if sku == job["sku"]:
            continue
        for photo in data["photos"]:
            if photo.get("pixel_sha256") == pixels:
                matches.append(dict(sku=sku, photo=photo["id"], kind="batch_source"))
        # Read only receipt metadata. No scans of master image bytes or other projects.
        folder=batch/"jobs"/identity(sku)
        for pattern in ("*/*/run/receipts/*.json","*/*/revisions/*/run/receipts/*.json"):
            for path in folder.glob(pattern):
                try:
                    row=read(path)
                except (OSError,ValueError):
                    continue  # A broken sibling's own job is checked separately.
                if (not isinstance(row,dict) or row.get("status")!="generated"
                        or row.get("adapter")!="host_image" or not isinstance(row.get("quality"),dict)
                        or row["quality"].get("pixel_sha256")!=pixels):
                    continue
                match=dict(kind="batch_return",sku=sku,role=row.get("role"),
                           role_version=row.get("role_version"),master_sha256=row.get("master_sha256"))
                if match not in matches:
                    matches.append(match)
    return matches


def receive(args):
    job = mutable_job(args.run)
    role = identity(args.role)
    if not text_present(args.engine) or role not in job["roles"]:
        raise ValueError("请提供实际使用的工具名和有效图位。")
    task = read(args.run/"tasks"/(role+".json"))
    receipt_file = args.run / "receipts" / (role + ".json")
    receipt = bound_receipt(args.run,job,role)
    version=getattr(args,"role_version",None)
    if version is not None and version!=receipt["role_version"]:
        raise ValueError("回传图位版本已变化，请先核对当前任务和原输出。")
    master = target(args.run, role)
    if role not in job["roles"] or receipt["status"] != "awaiting_image" or master.exists():
        raise ValueError("当前图型没有待回传的任务。")
    # A fork of an all-pending job has receipts but no generated master directory yet.
    master.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=master.parent) as temp:
        candidate = Path(temp) / "received.png"
        # Digest and decode the same bytes, even if an upstream file is being replaced.
        original = Path(temp) / "input"
        shutil.copyfile(args.image,original)
        with Image.open(original) as im:
            quality = preflight(args.run,task,im)
            oriented = ImageOps.exif_transpose(im)
            mode = "RGBA" if "A" in oriented.getbands() or "transparency" in oriented.info else "RGB"
            oriented.convert(mode).save(candidate, "PNG")
        matches=reuse_matches(args.run,job,role,quality["pixel_sha256"])
        reason=getattr(args,"reuse_reason",None)
        if matches:
            owners="、".join(sorted({v["sku"] for v in matches}))
            if not text_present(reason):
                raise ValueError(f"回传图与 {owners} 的原照或历史母版像素相同。请核对图位和实物，确认复用时提供 --reuse-reason。")
            quality["warnings"].append(f"与 {owners} 共用像素，请复核实物、用途和复用依据。{reason.strip()}")
        receipt.update(input_sha256=sha(original),input_name=Path(args.image).name,
                       reuse_matches=matches,reuse_reason=reason.strip() if text_present(reason) else None)
        candidate.rename(master)
    receipt.update(status="generated", engine=args.engine, received_at=stamp(), master_sha256=sha(master), quality=quality)
    write(receipt_file, receipt)


def preview_binding(run,job,task,receipt,output,file):
    role=task["role"]
    return dict(**task_binding(run,job,role), task_id=task["id"], reference_sha256=task["reference_sha256"],
                product_sha256=job["inputs"]["product.json"], rules_sha256=job["inputs"]["rules.json"],
                receipt_sha256=sha(run/"receipts"/(role+".json")), master_sha256=receipt["master_sha256"],
                expected_copy=task.get("final_copy",[]), output=output, file=file.name, sha256=sha(file))


def render_preview(master,size,quality,file):
    with Image.open(master) as image:
        final=ImageOps.fit(photo_rgb(image),tuple(size),method=Image.Resampling.LANCZOS)
        final.save(file, format="JPEG", quality=quality, optimize=True, subsampling=0)


def stage(args):
    from visual_batch.visual_review import duplicate_review
    run=args.run
    job=mutable_job(run)
    output=read(run/"rules.json")["export"]
    if output["format"]!="JPEG":
        raise ValueError("当前导出器仅实现 JPEG。")
    out=run/"previews"
    out.mkdir(exist_ok=True)
    review={}
    for role in job["roles"]:
        task=read(run/"tasks"/(role+".json"))
        receipt=bound_receipt(run,job,role)
        if receipt["status"]!="generated":
            raise ValueError(f"{role} 仍在等待回传。")
        master=target(run,role)
        preflight(run,task,master)
        file=out/(task["id"]+".jpg")
        render_preview(master,output["size"],output["jpeg_quality"],file)
        binding=preview_binding(run,job,task,receipt,output,file)
        write(run/"preview-receipts"/(role+".json"),binding)
        review[role]=dict(file=file.name, sha256=binding["sha256"], preview_id=object_sha(binding),
                          checks={k:None for k in REVIEW_KEYS},
                          platform_visual={k:None for k in task.get("visual_rules",{})}, note="",
                          expected_copy=binding["expected_copy"], quality=receipt["quality"])
    pairs=duplicate_review([(r,out/v["file"]) for r,v in review.items()],run/"similarity.html")
    write(run/"review-template.json",dict(reviewer="",images=review,similar_pairs=pairs,
        demo_only=read(run/"product.json").get("demo_only",False)))
    print(run/"review-template.json")


def limit_test(key, value, image, file, total, output):
    checks = {
        "min_size": lambda: image.width >= value[0] and image.height >= value[1],
        "min_long_edge": lambda: max(image.size) >= value,
        "max_long_edge": lambda: max(image.size) <= value,
        "max_bytes": lambda: file.stat().st_size <= value,
        "formats": lambda: image.format in value,
        "min_count": lambda: total >= value,
        "max_count": lambda: total <= value,
        "min_encoding_quality": lambda: output["jpeg_quality"] >= value,
        "aspect_ratio": lambda: image.width * value[1] == image.height * value[0],
    }
    if key not in checks:
        raise ValueError("未实现的已核验规则：" + key)
    return bool(checks[key]())


def archive_records(job):
    return ["job.json","qa-report.json"]+[n for n in job["inputs"] if not n.startswith("source/")]+[
        f"{folder}/{r}.json" for folder in ("receipts","preview-receipts") for r in job["roles"]]


class CurrentReviewError(ValueError):
    """A valid historical archive has no matching active approval."""


def review_location(run, path):
    try:
        return os.path.relpath(path.resolve(), run.resolve())
    except ValueError:  # A reviewer can work on a different Windows drive.
        return str(path.resolve())


def review_path_digest(run, path):
    # Bind the working path without exporting the reviewer's local directory in the ZIP.
    return object_sha(os.path.normcase(review_location(run, path)).replace("\\", "/"))


def check_review_path(run, path, report):
    if (run/"delivery").resolve() in path.resolve().parents:
        raise CurrentReviewError("交付目录的归档副本不能作为当前复核表。")
    expected = report.get("review_path_sha256")
    if expected is None:
        # Pre-1.7 archives have no path digest. Never take the latest retry's path
        # as authority: recover the original success from the append-only history.
        history = [read(item) for item in (run/"attempts").glob("*.json")]
        first = min((a for a in history if isinstance(a,dict) and a.get("state")=="delivered"),
                    key=lambda a: a.get("started",""), default={})
        if not text_present(first.get("review_file")):
            raise CurrentReviewError("缺少首次签审路径记录，请恢复原任务或另建修订。")
        expected = review_path_digest(run,run/first["review_file"])
    if review_path_digest(run,path) != expected:
        raise CurrentReviewError("复核路径与首次交付不符，请使用原工作文件。")


def check_current_review(run, archived_review, expected_path=None, *, report=None):
    try:
        attempt=read(run/"finish-check.json")
        if not isinstance(attempt,dict) or attempt.get("state")!="delivered":
            raise CurrentReviewError("当前复核尚未通过，不能继续使用历史交付。")
        active=attempt.get("review_file")
        if not text_present(active):
            raise CurrentReviewError("缺少当前复核路径，请重新执行 finish。")
        path=(run/active).resolve()
        check_review_path(run,path,report if report is not None else read(run/"qa-report.json"))
        if expected_path is not None and path!=expected_path.resolve():
            raise CurrentReviewError("当前复核文件与本批次的审核位置不一致。")
        if not path.is_file() or object_sha(read(path))!=object_sha(archived_review):
            raise CurrentReviewError("当前复核意见与交付档案不一致，请重新复核。")
    except CurrentReviewError:
        raise
    except (OSError,ValueError,TypeError) as exc:
        raise CurrentReviewError("当前复核记录缺失或不可读，请核对后重新执行 finish。") from exc


def verify_gallery(run, *, require_current=False, current_review=None):
    """Verify the archive. Downstream consumers can also require active approval."""
    job,_=job_source(run)
    delivery=run/"delivery"
    archive=delivery/(job["sku"]+"-"+job["platform"]+".zip")
    report=read(run/"qa-report.json")
    if (report.get("job_sha256")!=job["digest"] or report["status"] not in {"PASS","WARNING"}
            or report["failures"] or [f["role"] for f in report["files"]]!=job["roles"]):
        raise ValueError("交付的质检记录与本次任务不符。")
    expected=set(archive_records(job))|{"visual-review.json"}|{row["file"] for row in report["files"]}
    proof=read(delivery/"archive.json")
    if proof.get("file")!=archive.name or proof["sha256"]!=sha(archive) or proof["job_sha256"]!=job["digest"]:
        raise ValueError("交付档案已变化。")
    with zipfile.ZipFile(archive) as z:
        if z.testzip() or len(z.namelist())!=len(expected) or set(z.namelist())!=expected:
            raise ValueError("交付包文件集或校验无效。")
        for n in archive_records(job):
            if z.read(n)!=(run/n).read_bytes():
                raise ValueError("交付记录已更改："+n)
        if hashlib.sha256(z.read("visual-review.json")).hexdigest()!=report["review_sha256"]:
            raise ValueError("交付复核记录不一致。")
        for row in report["files"]:
            if (sha(delivery/row["file"])!=row["sha256"] or
                    hashlib.sha256(z.read(row["file"])).hexdigest()!=row["sha256"]):
                raise ValueError("交付图片与档案不符。")
        if require_current or current_review is not None:
            batch_review=check_batch_job(run,job)
            check_current_review(run,json.loads(z.read("visual-review.json")),
                                 batch_review or current_review,report=report)
    return report


def finish_to(run,review_path,staging):
    job,_=job_source(run)
    profile=read(run/"rules.json")
    output=profile["export"]
    review_blob=review_path.read_bytes()
    review=json.loads(review_blob.decode("utf-8-sig"))
    if (not isinstance(review,dict) or not text_present(review.get("reviewer"))
            or not isinstance(review.get("images"),dict) or set(review["images"])!=set(job["roles"])):
        raise ValueError("复核人或复核图单不完整。")
    demo=read(run/"product.json").get("demo_only",False)
    failures,notices,rows=[],[],[]
    seen,pixels,masters=set(),set(),set()
    scopes={"gallery", *job["roles"]}
    for rule in profile["rules"]:
        if rule["status"] not in ("verified","internal") and rule["scope"] in scopes:
            notices.append(rule["id"]+" · "+rule["note"])
    if demo:
        notices.append("演示参考素材，商家实物身份待确认。仅供演示。")
    delivery=staging/"delivery"
    delivery.mkdir()
    for role in job["roles"]:
        task=read(run/"tasks"/(role+".json"))
        r=review["images"][role]
        if (not isinstance(r,dict) or not isinstance(r.get("checks"),dict)
                or not isinstance(r.get("platform_visual",{}),dict)):
            raise ValueError(f"{role} 复核记录类型不正确。")
        receipt=bound_receipt(run,job,role)
        if receipt["status"]!="generated":
            raise ValueError(f"{role} 缺母版。")
        name=task["id"]+".jpg"
        file=delivery/name
        shutil.copyfile(run/"previews"/name,file)
        digest=sha(file)
        binding=preview_binding(run,job,task,receipt,output,file)
        # Independently render using the frozen export settings. Pairwise hashes alone
        # cannot catch a stale JPEG when its old review is copied along with it.
        reference=staging/"from-master.jpg"
        render_preview(target(run,role),output["size"],output["jpeg_quality"],reference)
        master_pixels=pixel_digest(target(run,role))
        checks=dict(review_binding=digest==r.get("sha256") and name==r.get("file"),
                    note=text_present(r.get("note")), expected_copy=r.get("expected_copy")==binding["expected_copy"],
                    preview_binding=read(run/"preview-receipts"/(role+".json"))==binding
                                    and r.get("preview_id")==object_sha(binding),
                    master_binding=sha(reference)==digest,
                    task_binding=receipt["task_sha256"]==job["inputs"]["tasks/"+role+".json"],
                    unique_file=digest not in seen, unique_master=master_pixels not in masters)
        seen.add(digest)
        masters.add(master_pixels)
        metrics=dict(bytes=file.stat().st_size, jpeg_quality=output["jpeg_quality"],
                     source_quality=receipt["quality"])
        notices.extend(role+" · "+v for v in receipt["quality"]["warnings"])
        with Image.open(file) as im:
            im.load()
            view=pixel_digest(im)
            checks.update(export_size=list(im.size)==output["size"], export_format=im.format==output["format"],
                          unique_pixels=view not in pixels)
            pixels.add(view)
            metrics.update(size=list(im.size),format=im.format,pixel_sha256=view)
            for rule in profile["rules"]:
                if rule["status"]=="verified" and rule["level"]=="required" and rule["scope"] in ("gallery",role):
                    if rule["key"]=="visual":
                        checks[rule["id"]]=r.get("platform_visual",{}).get(rule["id"])=="pass"
                    else:
                        checks[rule["id"]]=limit_test(rule["key"],rule["value"],im,file,len(job["roles"]),output)
        for k in REVIEW_KEYS:
            checks["visual_"+k]=r["checks"].get(k)=="pass"
        failures.extend(role+" / "+k for k,val in checks.items() if not val)
        rows.append(dict(role=role,file=name,sha256=digest,metrics=metrics,checks=checks,
                         preview_id=object_sha(binding),review_note=r.get("note")))
    status="FAIL" if failures else ("WARNING" if notices else "PASS")
    report=dict(status=status,reviewed_by=review["reviewer"],time=stamp(),failures=failures,
                review_path_sha256=review_path_digest(run,review_path),
                review_sha256=hashlib.sha256(review_blob).hexdigest(),job_sha256=job["digest"],
                notices=notices,files=rows,demo_only=demo,scope="演示专用" if demo else
                "所选站点图库已核验字段、内部出图规格及视觉复核项。")
    write(run/"qa-report.json",report)
    if failures:
        raise ValueError("交付已阻止："+"，".join(failures))
    job_source(run)
    # Capture all JSON bytes once. Verify this same set after writing the archive.
    records={n:(run/n).read_bytes() for n in archive_records(job)}
    records["visual-review.json"]=review_blob
    for n,blob in records.items():
        if n in job["inputs"] and hashlib.sha256(blob).hexdigest()!=job["inputs"][n]:
            raise ValueError("打包时输入发生变化："+n)
    if json.loads(records["job.json"])!=job or json.loads(records["qa-report.json"])!=report:
        raise ValueError("打包时任务或质检记录已改变。")
    for r in rows:
        role=r["role"]
        binding=json.loads(records[f"preview-receipts/{role}.json"])
        receipt=records[f"receipts/{role}.json"]
        if (object_sha(binding)!=r["preview_id"] or hashlib.sha256(receipt).hexdigest()!=binding["receipt_sha256"]
                or sha(target(run,role))!=binding["master_sha256"]):
            raise ValueError(role+" 打包时回执或母版发生变化。")
    archive=delivery/(job["sku"]+"-"+job["platform"]+".zip")
    with zipfile.ZipFile(archive,"w",zipfile.ZIP_DEFLATED) as z:
        for row in rows:
            z.write(delivery/row["file"],row["file"])
        for n,blob in records.items():
            z.writestr(n,blob)
    with zipfile.ZipFile(archive) as z:
        if (z.testzip() or len(z.namelist())!=len(records)+len(rows)
                or any(z.read(n)!=data for n,data in records.items())
                or any(hashlib.sha256(z.read(r["file"])).hexdigest()!=r["sha256"] for r in rows)):
            raise ValueError("交付包复验失败。")
    write(delivery/"archive.json",dict(file=archive.name,sha256=sha(archive),demo_only=demo,
                                       job_sha256=job["digest"]))
    check_batch_job(run,job)
    if review_path.read_bytes()!=review_blob or review_path_digest(run,review_path)!=report["review_path_sha256"]:
        raise CurrentReviewError("打包期间复核表发生变化，请重新核对。")
    delivery.rename(run/"delivery")
    return report


def finish(args):
    run=args.run
    if not (run/"job.json").is_file():
        raise ValueError("请指定已创建的工作目录。")
    attempt=dict(attempt_id=uuid.uuid4().hex,started=stamp(),state="running")
    review_file=args.review.resolve()
    attempt["review_file"]=review_location(run,review_file)
    write(run/"finish-check.json",attempt)
    try:
        job=job_source(run)[0]
        batch_review=check_batch_job(run,job)
        if batch_review is not None and batch_review.resolve()!=review_file:
            raise CurrentReviewError("批次任务请使用 run 同级的 visual-review.json。")
        if (run/"delivery").exists():
            report=verify_gallery(run)
            check_review_path(run,review_file,report)
            review=read(args.review)
            with zipfile.ZipFile(run/"delivery"/(job["sku"]+"-"+job["platform"]+".zip")) as archive:
                if object_sha(review)!=object_sha(json.loads(archive.read("visual-review.json"))):
                    raise ValueError("历史版本已交付，复核意见已改变。请另建修订复审。")
            check_batch_job(run,job)
        else:
            with tempfile.TemporaryDirectory(dir=run) as temp:
                report=finish_to(run,review_file,Path(temp))
        attempt.update(state="delivered",qa=report["status"],issues=[])
    except (ValueError,TypeError,KeyError,OSError,zipfile.BadZipFile) as error:
        attempt.update(state="needs_review",issues=[str(error)],archived=(run/"delivery").exists())
        raise
    finally:
        attempt["finished"]=stamp()
        write(run/"attempts"/(attempt["attempt_id"]+".json"),attempt)
        write(run/"finish-check.json",attempt)
    print(report["status"],run/"delivery")


def fork(args):
    job,_=job_source(args.run)
    if args.role not in job["roles"] or args.dest.exists():
        raise ValueError("请选择已规划角色和全新的目标目录。")
    args.dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.dest.parent) as temp:
        copy=Path(temp)/"job"
        for name,checksum in job["inputs"].items():
            file=copy/name
            file.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(args.run/name,file)
            if sha(file)!=checksum:
                raise ValueError("复制时来源数据已改变："+name)
        for role in job["roles"]:
            receipt=args.run/"receipts"/(role+".json")
            if not receipt.exists():
                continue
            if role==args.role:
                # The role being repaired may have lost its master. Preserve any
                # available previous host fingerprint without requiring that file.
                try:
                    old=read(receipt)
                except (ValueError,OSError):
                    old=None
                if (isinstance(old,dict) and old.get("status")=="generated" and old.get("adapter")=="host_image"
                        and all(old.get(k)==v for k,v in task_binding(args.run,job,role).items())
                        and isinstance(old.get("quality"),dict) and old["quality"].get("pixel_sha256")):
                    history=job.setdefault("prior_returns",{}).setdefault(role,[])
                    history.append(dict(kind="prior_revision",sku=job["sku"],role=role,
                        role_version=old["role_version"],master_sha256=old.get("master_sha256"),
                        pixel_sha256=old["quality"]["pixel_sha256"]))
                continue
            record=bound_receipt(args.run,job,role)
            write(copy/"receipts"/(role+".json"),record)
            if record["status"]=="generated":
                target(copy,role).parent.mkdir(exist_ok=True)
                shutil.copyfile(target(args.run,role),target(copy,role))
        job.update(parent_run=args.run.name,parent_digest=job["digest"],
                   revised_role=args.role,created_at=stamp())
        job["role_versions"][args.role]=uuid.uuid4().hex
        freeze(copy,job)
        copy.rename(args.dest)
    print(args.dest)


def migrate(args):
    """Rebuild a legacy job in a new directory. Never import its sign-offs."""
    old=args.run
    job=read(old/"job.json")
    if args.dest.exists() or not isinstance(job,dict) or job.get("schema"):
        raise ValueError("migrate 仅适用于旧版单品图库，目标须为新目录。")
    source=old/job["source"]
    card=read(old/"product.json")
    rules=read(old/"rules.json")
    if (source.parent.resolve()!=(old/"source").resolve() or sha(source)!=job["source_sha256"]
            or card["sku"]!=job["sku"] or card["category"]!=job["category"]
            or rules["id"]!=job["platform"] or rules["market"]!=job["market"]):
        raise ValueError("旧任务的实物图、商品身份或平台不一致，请重新建单。")
    brief=old/"brief.json" if job.get("brief_sha256") else None
    if brief and sha(brief)!=job["brief_sha256"]:
        raise ValueError("旧分镜与建档时不一致。")
    files=["job.json","product.json","rules.json","strategy.json"]+(["brief.json"] if brief else [])
    previous={}
    extras={}
    for key in job["roles"]:
        role=identity(key)
        task_path=old/"tasks"/(role+".json")
        task=read(task_path)
        ref=old/task["reference"]
        if (ref.parent.resolve()!=(old/"source").resolve() or sha(ref)!=task["reference_sha256"]
                or task["role"]!=role or task["platform"]!=job["platform"] or task["market"]!=job["market"]):
            raise ValueError(f"{role} 旧版任务或原照不一致。")
        if ref!=source:
            extras[role]=ref
        files.append("tasks/"+role+".json")
        proof=old/"receipts"/(role+".json")
        if proof.is_file():
            row=read(proof)
            if row["task_sha256"]!=sha(task_path):
                raise ValueError(f"{role} 旧版任务摘要不符。")
            if row["status"]=="generated" and sha(target(old,role))!=row["master_sha256"]:
                raise ValueError(f"{role} 旧版母版摘要不符。")
            files.append("receipts/"+role+".json")
            previous[role]=row
    archived=(old/"delivery").exists()
    if archived:
        with zipfile.ZipFile(old/"delivery"/(job["sku"]+"-"+job["platform"]+".zip")) as archive:
            if archive.testzip() or any(archive.read(n)!=(old/n).read_bytes() for n in files):
                raise ValueError("旧版记录与已归档文件不一致。")
    args.dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.dest.parent) as temp:
        new=Path(temp)/"run"
        prepare(argparse.Namespace(run=new,image=source,card=old/"product.json",platform=job["platform"],
                market=job["market"],roles=",".join(job["roles"]),preset=job.get("preset"),brief=brief,
                research_category=(job.get("composition_research") or {}).get("rid"),migration_refs=extras))
        records={}
        drift=[n for n in ("rules.json","strategy.json") if read(old/n)!=read(new/n)]
        for role in job["roles"]:
            before=read(old/"tasks"/(role+".json"))
            after=read(new/"tasks"/(role+".json"))
            oldrow=previous.get(role,{})
            record=records[role]=dict(changed_fields=sorted(k for k in set(before)|set(after)
                                                          if before.get(k)!=after.get(k)))
            if drift or record["changed_fields"] or oldrow.get("status")!="generated":
                record["action"]="dispatch_required"
                continue
            adapter=oldrow["adapter"]
            if adapter not in {"host_image","source_frame","original_detail"}:
                record["action"]="dispatch_required"
                continue
            try:
                dispatch(argparse.Namespace(run=new,role=role,adapter=adapter))
                if adapter=="host_image":
                    receive(argparse.Namespace(run=new,role=role,image=target(old,role),
                                              engine="复用旧版已核摘要母版 · "+str(oldrow.get("engine","unknown"))))
                record["action"]="stage_required"
            except ValueError as err:
                record.update(action="check_input",reason=str(err))
        write(new/"migration.json",dict(source_job_sha256=sha(old/"job.json"),verified_against_archive=archived,
            changed_configs=drift,images=records,review="旧版审核不自动沿用，请核对来源和商品事实后重新 stage 与复核。"))
        new.rename(args.dest)
    print(args.dest/"migration.json")


def main():
    if sys.argv[1:2] == ["deliver"]:
        entry = ROOT / "scripts" / "delivery.py"
        raise SystemExit(subprocess.call([sys.executable, "-B", "-X", "utf8", str(entry), *sys.argv[2:]]))
    if sys.argv[1:2] == ["batch"]:
        entry = ROOT / "scripts" / "visual_batch" / "batch_studio.py"
        raise SystemExit(subprocess.call([sys.executable, "-B", "-X", "utf8", str(entry), *sys.argv[2:]]))
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True)
    sub.add_parser("deliver", help="生成图片、本土化文案与平台规格交付包。使用 deliver --help 查看。")
    sub.add_parser("batch", help="多 SKU 导入、批量制作及图位构图。使用 batch --help 查看命令。")
    from detail_pages import arguments as detail_arguments
    detail_arguments(sub)
    research_arguments(sub.add_parser("research", help="按渠道、子类或单品查已审阅的构图依据"))
    commands = {migrate:("dest",),prepare:("image","card","platform","market","roles","preset","brief"), dispatch:("role","adapter"),
                receive:("role","image","engine"), stage:(), finish:("review",), fork:("role","dest")}
    for action, fields in commands.items():
        p = sub.add_parser(action.__name__)
        p.add_argument("--run", required=True, type=Path)
        if action is prepare:
            p.add_argument("--research-category", help="研究子类编号或完整名称；覆盖商品卡中的研究子类")
        if action is receive:
            p.add_argument("--role-version",help="核对回执中的图位版本，避免迟到的旧输出。")
            p.add_argument("--reuse-reason",help="已核实跨款或修订版复用同一母版的具体依据。")
        for key in fields:
            p.add_argument("--"+key, required=key not in {"roles","preset","brief"}, type=Path if key in {"image","card","review","dest","brief"} else str)
        p.set_defaults(action=action)
    args=parser.parse_args()
    args.action(args)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, TypeError, zipfile.BadZipFile) as error:
        sys.exit(str(error))
