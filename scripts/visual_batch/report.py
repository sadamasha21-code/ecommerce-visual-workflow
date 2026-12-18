"""Write an offline review surface; edits are exported explicitly as review.json."""
import html
import json
import tempfile
from pathlib import Path
from urllib.parse import quote
from PIL import Image, ImageDraw, ImageOps
from vision import rgb


def contact_sheets(batch, manifest):
    folder=batch/"contact";folder.mkdir(exist_ok=True)
    rows=list(manifest["skus"].items())
    for start in range(0,len(rows),12):
        chunk=rows[start:start+12]
        canvas=Image.new("RGB",(4*260,((len(chunk)+3)//4)*165),"white")
        pen=ImageDraw.Draw(canvas)
        for i,(sku,record) in enumerate(chunk):
            x=(i%4)*260; y=(i//4)*165
            pictures=sorted(record["photos"],key=lambda p:p["view"]!="hero")[:2]
            for n,photo in enumerate(pictures):
                with Image.open(batch/photo["path"]) as im:
                    thumb=ImageOps.contain(rgb(im),(125,132))
                canvas.paste(thumb,(x+n*128+(128-thumb.width)//2,y+(132-thumb.height)//2))
            pen.text((x+4,y+137),sku[:37],fill="#254537")
        canvas.save(folder/f"batch-{start//12+1:03}.jpg",quality=88)

STATE={"running":"运行中","review_changed":"历史已交付 · 当前需复审","needs_review":"待确认商品","awaiting_host":"等待宿主生成图","awaiting_visual_review":"已出图 · 待逐图复核","visual_rejected":"质检未通过 · 已阻止交付","failed":"执行失败","delivered":"已交付"}
def esc(value):
    return html.escape(str(value),quote=True)
def url(path):
    return quote(str(path).replace("\\","/"),safe="/")
def options(pairs,current):
    return "".join(f'<option value="{esc(key)}" {"selected" if key==current else ""}>{esc(label)}</option>' for key,label in pairs)

QA_NAMES={"identity":"实物一致","clarity":"清晰度","composition":"构图","text":"图中文字",
          "distinctness":"图位差异","content":"画面内容"}


def visual_form(batch,job):
    from intake import read
    base=batch/job["folder"];run=base/"run"
    template=read(run/"review-template.json")
    saved=base/"visual-review.json"
    if saved.is_file():
        previous=read(saved)
        if (isinstance(previous,dict) and isinstance(previous.get("images"),dict)
                and set(previous["images"])==set(template["images"])):
            for role,row in template["images"].items():
                old=previous["images"][role]
                if (isinstance(old,dict) and old.get("preview_id")==row["preview_id"]
                        and old.get("sha256")==row["sha256"]):
                    row["note"]=old.get("note") or ""
                    for section in ("checks","platform_visual"):
                        if isinstance(old.get(section),dict):
                            for k in row[section]:
                                row[section][k]=old[section].get(k)
            template["reviewer"]=previous.get("reviewer") or ""
    rules={r["id"]:r["note"] for r in read(run/"rules.json")["rules"]}
    parts=[]
    for role,item in template["images"].items():
        fields=[f'<p>{esc(v)}</p>' for v in item.get("quality",{}).get("warnings",[])]
        if item.get("expected_copy"):
            fields.append(f'<p>期望文字 {esc(" / ".join(item["expected_copy"]))}</p>')
        for section,labels in (("checks",QA_NAMES),("platform_visual",rules)):
            for k,value in item[section].items():
                choices=options([("","待看图"),("pass","通过"),("fail","退回")],value or "")
                fields.append(f'<label>{esc(labels.get(k,k))}<select data-check="{esc(k)}" data-group="{section}">{choices}</select></label>')
        parts.append(f'<fieldset data-role="{esc(role)}"><legend>{esc(role)}</legend><div class="form">{"".join(fields)}</div><label>画面依据<textarea class="qa-note">{esc(item.get("note",""))}</textarea></label></fieldset>')
    raw=html.escape(json.dumps(template,ensure_ascii=False),quote=True)
    return (f'<details class="qa" data-template="{raw}"><summary>填写逐图质检</summary>'
            +''.join(parts)+f'<label>复核人<input class="qa-name" value="{esc(template.get("reviewer",""))}"></label>'
            +'<button type="button" class="qa-save">下载该任务的视觉复核</button>'
            +f'<p>将 visual-review.json 保存至 <code>{esc(job["folder"])}</code>，再执行 run。</p></details>')


def publish_html(batch, contents):
    with tempfile.NamedTemporaryFile("w",encoding="utf8",dir=batch,delete=False) as tmp:
        tmp.write(contents)
    Path(tmp.name).replace(batch/"审阅.html")


def report_notice(batch, title, message):
    """Replace a stale success page even when the current input cannot be parsed."""
    publish_html(batch, '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
        f'<title>{esc(title)}</title><h1>{esc(title)}</h1><p>{esc(message)}</p>'
        '<p>本页暂不提供交付链接。请核对批次文件，运行 batch run 后刷新。</p></html>')


def report_html(batch,manifest,reviews,jobs):
    categories=manifest["allowed_categories"];sections=[]
    reviews={key:(v if isinstance(v,dict) else {}) for key,v in reviews.items()}
    for sku,data in manifest["skus"].items():
        rev=reviews[sku]
        photos="".join(f'<figure><a href="{url(p["path"])}"><img loading="lazy" src="{url(p["path"])}" alt=""></a><figcaption>{esc(p["id"])} · {esc(p["original"])}</figcaption></figure>' for p in data["photos"])
        flags=[]
        for category, hits in data.get("label_evidence",{}).items():
            flags.append("包装文字线索 · "+categories.get(category,category+"（范围外）")+" · "+hits[0]["line"])
        for category,title in data.get("title_evidence",{}).items():
            flags.append("品名线索 · "+categories.get(category,category+"（范围外）")+" · "+title)
        if data["shared_with"]:flags.append("相同图片也出现在 "+", ".join(data["shared_with"]))
        flags.extend("无法读取 "+x["file"]+" · "+x["reason"] for x in data["unreadable"])
        flags.extend("重复照片 "+x["file"]+" 与 "+x["identical_to"]+" 相同" for x in data["duplicates"])
        status=[]
        for j in (x for x in jobs if x["sku"]==sku):
            content=[f'<strong>{esc(j["platform"])} · {esc(STATE[j["state"]])}</strong>']
            if j.get("demo_only"):content.append("演示素材 · 不供正式发布")
            if j.get("message"):content.append(esc(j["message"]))
            if j.get("qa"):content.append("QA "+esc(j["qa"]))
            if j.get("images"):
                content.append('<div class="strip">'+''.join(f'<a href="{url(f)}"><img loading="lazy" src="{url(f)}" alt="出图预览"></a>' for f in j["images"])+'</div>')
            for t in j["pending"]:
                content.append(f'<a href="{url(t["task"])}">{esc(t["role"])} 作图任务</a> · <a href="{url(t["source"])}">该图参考原照</a>')
                if t.get("role_version"):
                    content.append(f'回传版本 <code>{esc(t["role_version"])}</code>')
            if j["state"] in {"awaiting_visual_review","visual_rejected"}:
                content.append(f'<a href="{url(j["folder"])}/run/review-template.json">逐图复核模板</a>')
                content.append(visual_form(batch,j))
                if (batch/j["folder"]/"run"/"similarity.html").is_file():
                    content.append(f'<a href="{url(j["folder"])}/run/similarity.html">检查相似视角</a>')
            if j["state"] in ("delivered","review_changed"):
                z=f'{j["folder"]}/run/delivery/{sku}-{j["platform"]}.zip'
                content.append(f'<a href="{url(z)}">打开图库 ZIP</a>')
            status.append('<aside>'+'<br>'.join(content)+'</aside>')
        rank=" · ".join(f'{esc(categories[c["category"]])} {c["similarity"]:.2f}' for c in data["candidates"]) or "无可比较的参考"
        views=[(p['id'],p['id']+" "+p['original']) for p in data['photos']]
        fields=[]
        for k,label in [('hero','主原照'),('detail','独立细节照'),('angle','另一角度')]:
            fields.append(f'<label>{label}<select data-key="{k}">{options([("","未选")]+views,rev.get(k) or "")}</select></label>')
        fields.append(f'<label>本品名称<input data-key="name" value="{esc(rev.get("name") or "")}"></label>')
        locked="\n".join(x for x in rev.get("locked_features",[]) if isinstance(x,str)) if isinstance(rev.get("locked_features"),list) else ""
        fields.append(f'<label>要保留的实物特征（每行一条）<textarea data-key="locked_features">{esc(locked)}</textarea></label>')
        sections.append(f'''<section data-sku="{esc(sku)}"><h2>{esc(data['label'])}</h2><small>{esc(sku)} · {esc(data['grouping'])}</small>
<div class="strip">{photos}</div><p>{esc(data['decision_reason'] or "需要看图选择品类")}<br><small>参考相似度（非概率）　{rank}</small></p>
<p class="flag">{'<br>'.join(map(esc,flags))}</p><div class="form"><label>品类<select data-key="category">{options([("","待确认")]+list(categories.items()),rev.get("category"))}</select></label>
{''.join(fields)}</div><p><label><input type="checkbox" data-key="group_confirmed" {"checked" if rev.get("group_confirmed") is True else ""}> 已确认这些照片属于同一 SKU</label></p>
{('<label><input type="checkbox" data-key="ignore_unreadable" '+('checked' if rev.get('ignore_unreadable') is True else '')+'> 排除已列出的不可读文件后继续</label>') if data["unreadable"] else ''}
{''.join(status)}</section>''')
    snapshot=json.dumps(reviews,ensure_ascii=False).replace("<","\\u003c")
    template='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>批次审阅</title>
<style>*{box-sizing:border-box}body{margin:auto;max-width:1150px;padding:38px 24px;background:#f7f7f2;color:#20372f;font:16px/1.55 "Microsoft YaHei",sans-serif}h1{font-size:32px;margin:0}h2{margin:0}header{border-bottom:2px solid #324f43;padding-bottom:18px}section{margin:20px 0;padding:22px;background:white;border:1px solid #d0dad4;border-radius:8px}small,figcaption{color:#4b6358}figure{margin:0;width:145px;word-break:break-word}figcaption{font-size:12px}.strip{display:flex;gap:10px;flex-wrap:wrap;margin:10px 0}.strip img{width:140px;height:130px;object-fit:contain;background:#f3f4ef}aside{padding:12px;border-top:1px solid #d4dcd6;margin-top:12px}a{color:#14614e}.flag{color:#88421e}.form{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px}select,input:not([type]),textarea{display:block;width:100%;padding:6px;font:inherit;border:1px solid #a9b8b0}button{border:0;background:#225843;color:white;padding:10px 16px;border-radius:5px;cursor:pointer;font:inherit}</style>
<header><h1>原照与批次审阅</h1><p>按 SKU 核对分组、品类和原照。编辑后下载复核表，替换此批次目录中的 review.json，再执行 run。</p><button id="save">下载复核表</button></header>'''
    script='''<script>const state=SNAPSHOT;document.getElementById("save").onclick=()=>{for(const row of document.querySelectorAll("section[data-sku]")){const r=state[row.dataset.sku];for(const f of row.querySelectorAll("[data-key]")){const k=f.dataset.key;r[k]=f.type==="checkbox"?f.checked:k==="locked_features"?f.value.split(/\\r?\\n/).map(x=>x.trim()).filter(Boolean):["hero","angle","detail"].includes(k)?f.value||null:f.value}}const u=URL.createObjectURL(new Blob([JSON.stringify(state,null,2)],{type:"application/json"}));const a=document.createElement("a");a.href=u;a.download="review.json";a.click();setTimeout(()=>URL.revokeObjectURL(u),2000)};</script></html>'''.replace("SNAPSHOT",snapshot)
    qa_script='''<script>for(const panel of document.querySelectorAll(".qa"))panel.querySelector(".qa-save").onclick=()=>{const qa=JSON.parse(panel.dataset.template);qa.reviewer=panel.querySelector(".qa-name").value.trim();if(!qa.reviewer){alert("请填写复核人");return}for(const group of panel.querySelectorAll("[data-role]")){const row=qa.images[group.dataset.role];row.note=group.querySelector(".qa-note").value.trim();if(!row.note){alert("请逐图写下观察依据");return}for(const field of group.querySelectorAll("[data-check]")){if(!field.value){alert("仍有未查看的质检项");return}row[field.dataset.group][field.dataset.check]=field.value}}const u=URL.createObjectURL(new Blob([JSON.stringify(qa,null,2)],{type:"application/json"}));const a=document.createElement("a");a.href=u;a.download="visual-review.json";a.click();setTimeout(()=>URL.revokeObjectURL(u),2000)};</script>'''
    script=script.replace("</html>",qa_script+"</html>")
    sheet_links="　".join(f'<a href="{url(f.relative_to(batch))}">第 {i} 张看图表</a>' for i,f in enumerate(sorted((batch/"contact").glob("*.jpg")),1))
    template+="<p>"+sheet_links+"</p>"
    mapping=[]
    for record in manifest["skus"].values():
        names={p["id"]:p for p in record["photos"]}
        files=[(p["original"],p["view"]) for p in names.values()]
        files += [(d["file"],names[d["identical_to"]]["view"]) for d in record["duplicates"]]
        files += [(p["file"],"") for p in record["unreadable"]]
        known=record["grouping"]!="散图待归组"
        for path,view in files:
            entry=esc(record["label"]) if known else ""
            title=record.get("file_titles",{}).get(path,"")
            mapping.append(f'<label>{esc(path)}<input class="map-sku" data-path="{esc(path)}" data-view="{esc(view)}" data-title="{esc(title)}" value="{entry}" placeholder="实际 SKU"></label>')
    template+='<details><summary>调整散图归属或拆分混组</summary><p>逐个填写实际 SKU；空白行继续按原目录或散图规则处理。下载 CSV 后在新批次 scan 时指定 --mapping。</p><div class="form">'+''.join(mapping)+'</div><button type="button" id="mapping-save">下载归组清单</button></details>'
    mapping_script=r'''<script>document.getElementById("mapping-save").onclick=()=>{
      const cell=s=>'"'+s.replaceAll('"','""')+'"';
      const rows=[["file","sku","view","title"]];
      for(const field of document.querySelectorAll(".map-sku")){
        const sku=field.value.trim();
        if(sku)rows.push([field.dataset.path,sku,field.dataset.view,field.dataset.title]);
      }
      const blob=new Blob(["\uFEFF"+rows.map(r=>r.map(cell).join(",")).join("\r\n")],{type:"text/csv;charset=utf-8"});
      const u=URL.createObjectURL(blob),a=document.createElement("a");
      a.href=u;a.download="mapping.csv";a.click();setTimeout(()=>URL.revokeObjectURL(u),2000);
    };</script>'''
    script=script.replace("</html>",mapping_script+"</html>")
    publish_html(batch,template+"".join(sections)+script)
