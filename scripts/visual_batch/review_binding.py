"""Bind grouping decisions to the current scan, without making editable fields immutable."""
import hashlib
import json
import re


class ReviewBindingError(ValueError):
    """The current scan, original assets or revision could not be verified."""


def decision_digest(review, categories):
    """Hash editable decisions as of production, keeping category spelling aliases stable."""
    values = {key: review.get(key) for key in (
        "category", "group_confirmed", "ignore_unreadable", "name", "hero", "detail",
        "angle", "crop", "locked_features", "demo_only")}
    if isinstance(values["category"], str):
        key = values["category"].strip()
        values["category"] = key if key in categories else key.upper()
    data = json.dumps(values, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf8")).hexdigest()


def expected_binding(manifest, sku):
    """Use per-product source data including the scan's shared-photo decisions."""
    batch_id = manifest.get("batch_id")
    if not isinstance(batch_id, str) or not batch_id.strip():
        raise ReviewBindingError("旧批次没有扫描编号。请保留原档，在新目录重新 scan 和确认归组。")
    if sku not in manifest["skus"]:
        raise ReviewBindingError("当前归组清单中没有该 SKU。")
    data = dict(batch_id=batch_id, sku=sku, product=manifest["skus"][sku],
                demo_only=manifest.get("demo_only"), categories=manifest.get("allowed_categories"),
                platforms=manifest.get("platforms"))
    encoded = json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return dict(batch_id=batch_id, sku=sku, sha256=hashlib.sha256(encoded.encode("utf8")).hexdigest())


def bind_reviews(manifest, reviews):
    """Only called by scan when starting a new batch, never when loading a user's review."""
    for sku, row in reviews.items():
        row["_review_binding"] = expected_binding(manifest, sku)


def validate_binding(manifest, sku, review):
    expected = expected_binding(manifest, sku)
    if not isinstance(review, dict) or review.get("_review_binding") != expected:
        raise ReviewBindingError("归组意见与本批次、SKU 或归档照片不符。请从本批次 review-original.json 恢复该项，重新核对。")


def validate_review_set(manifest, reviews):
    if (not isinstance(manifest, dict) or not isinstance(manifest.get("skus"), dict)
            or not isinstance(reviews, dict) or set(reviews) != set(manifest["skus"])):
        raise ReviewBindingError("复核表内的 SKU 与冻结清单不一致。")


def verify_sources(batch, item):
    """Check the batch originals as well as the normalized copies used by the job."""
    def matches(path, digest):
        h = hashlib.sha256()
        try:
            with (batch / path).open("rb") as stream:
                for block in iter(lambda: stream.read(1048576), b""):
                    h.update(block)
        except OSError:
            return False
        return h.hexdigest() == digest

    for photo in item["photos"]:
        if not matches(photo["path"], photo["sha256"]):
            raise ReviewBindingError("已归档原照发生变化或缺失：" + photo["original"])
        if (photo.get("original_path", photo["path"]) != photo["path"]
                and not matches(photo["original_path"], photo["original_sha256"])):
            raise ReviewBindingError("转换前的原始照片发生变化或缺失：" + photo["original"])


def active_revision(base):
    """A missing or superseded pointer must not implicitly reactivate an old sign-off."""
    def read_record(path):
        try:
            return json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError,ValueError) as error:
            raise ReviewBindingError("批次修订记录不可读，请核对备份。") from error

    marker = base / "active.json"
    revisions = base / "revisions"
    if not marker.exists():
        if revisions.is_dir() and any(revisions.glob("v-*")):
            raise ReviewBindingError("批次修订标记 active.json 缺失，请恢复当前版本记录后再继续。")
        return None
    record = read_record(marker)
    if (not isinstance(record, dict) or not isinstance(record.get("revision"), str)
            or not re.fullmatch(r"v-[a-f0-9]{12}", record["revision"])
            or not isinstance(record.get("job_sha256"), str)
            or not re.fullmatch(r"[a-f0-9]{64}",record["job_sha256"])):
        raise ReviewBindingError("批次修订标记无效，请核对备份。")
    if not (revisions/record["revision"]/"run/job.json").is_file():
        raise ReviewBindingError("当前修订任务缺失，请恢复当前版本记录。")
    for path in revisions.glob("v-*/run/job.json"):
        if path.parents[1].name == record["revision"]:
            continue
        child = read_record(path)
        if isinstance(child, dict) and child.get("parent_digest") == record["job_sha256"]:
            raise ReviewBindingError("存在更晚的修订，active.json 与版本链不符，请核对备份。")
    return record


def check_batch_location(run, job, card):
    """A detached batch job may be inspected as an archive, but cannot authorize a new action."""
    context = card.get("_batch_context")
    if context is None:
        return
    def read(file):
        return json.loads(file.read_text(encoding="utf-8-sig"))
    run = run.resolve()
    base = run.parent
    if job.get("parent_digest"):
        base = base.parent.parent
    sku = job["sku"]
    if len(base.parents) < 4:
        raise ReviewBindingError("缺少批次工作目录。")
    batch = base.parents[3]
    if base != batch / "jobs" / sku / job["platform"] / context["recipe"]:
        raise ReviewBindingError("当前图库与批次任务路径不符，请核对恢复目录。")
    manifest = read(batch / "batch.json")
    reviews = read(batch / "review.json")
    validate_review_set(manifest, reviews)
    review = reviews[sku]
    validate_binding(manifest, sku, review)
    verify_sources(batch, manifest["skus"][sku])
    if (context["source"] != review["_review_binding"] or
            context["decision_sha256"] != decision_digest(review, manifest["allowed_categories"])):
        raise ReviewBindingError("归组、选图或商品信息已变更，请重新运行批次。")
    marker = active_revision(base)
    expected = base / "run"
    if marker is not None:
        expected = base / "revisions" / marker["revision"] / "run"
        if marker["job_sha256"] != job["digest"]:
            raise ReviewBindingError("批次已切换修订版本。")
    if expected != run:
        raise ReviewBindingError("本图库已不是当前修订版本。")
    return batch
