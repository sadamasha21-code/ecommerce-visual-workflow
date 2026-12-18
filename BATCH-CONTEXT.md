# 批量做图时，怎样避免串款、串站和 AI 编造卖点

两款外套只差一个颜色，模型却把黑款的银色拉链画到了蓝款上。转做俄语站时，它又沿用了美国站的会员价。遇到这类问题，先把**哪些信息可以沿用、哪些必须重新取证**写清楚。每次生成只给当前图位的原照、任务单和可用事实。

以下用两款虚构冲锋衣演示。照片、测量值和报价均需替换为自己的真实资料。所有命令从仓库根目录运行。

## 两条工作流各自负责什么

| 任务 | 入口和依据 | 交付与复核 |
| --- | --- | --- |
| 多款商品一起归组，按平台制作图库 | `batch scan` → `batch run`。从当前批次的 `batch.json` 和 `review.json` 读取同款照片、视角与可见特征 | 每个 SKU × 平台有独立状态和任务目录。每组单独提交 `visual-review.json` |
| 一款商品需要多个站点的图片、文案和规格 | `deliver plan` 为一个 SKU 建单，`targets` 列出各站点。商品卡和请求提供事实证据 | 同一单内逐图回传、逐目标审稿。通过 `deliver review` 签发复核表，再由 `deliver finish` 打包 |

两条流程可以配合使用。先在批次中确认照片归属，做图文整包时再把对应素材和凭证明确写入商品卡与请求。**批次归组表不会自动变成完整交付的证据账本。** 即使图片相同，两条流程也分别检查图位、尺寸和审批。

## 一张表决定哪些信息能带到下一张图

| SKU × 目标 | 本款实物必须保留 | 本目标有依据的文字 | 需要排除 |
| --- | --- | --- | --- |
| JKT-BLK × eBay 美国站 | 黑色、银色拉链、固定帽 | 本款测量表支持衣长 68 cm。美国活动单列明仅会员 USD 89 | 不得省略会员条件，不把价格放在禁字首图 |
| JKT-BLK × Wildberries 俄站 | 仍用黑款原照，保留银色拉链 | 只有俄站核过的外观描述，未提供本站适用的尺寸和价格依据 | 不把上一行的尺寸、价格或币种直接翻译过去 |
| JKT-NVY × eBay 美国站 | 藏蓝色、同色拉链、固定帽 | 蓝款独立测量表支持衣长 70 cm，没有活动单 | 不复制黑款的拉链颜色、68 cm 或会员价 |
| JKT-NVY × Wildberries 俄站 | 蓝款原照，保留同色拉链 | 只描述照片能确认的结构 | 不凭品类名称推断防水等级、面料或赠品 |

可以共用柔光、留白、镜头高度等视觉风格。切换 SKU 后要重选原照、核对颜色和结构。切换站点后要重读图位规则、语言和证据范围。上表的数字与报价仅用于演示整包文案如何核证，批次图片先只呈现实物。

## 第一步　分开原照，再按款归组

把照片放到仓库外的私有目录。文件名中的 `front`、`detail` 提示视角，两个文件夹分别代表两个 SKU。

```text
../jackets/photos/
├── JKT-BLK/
│   ├── front.jpg
│   └── detail.jpg
└── JKT-NVY/
    ├── front.jpg
    └── detail.jpg
```

```shell
python scripts/studio.py batch scan --photos ../jackets/photos --batch ../jackets/batch-01 --platforms "ebay,wildberries" --categories C07 --ocr off
```

打开 `../jackets/batch-01/审阅.html`，把正面和拉链细节并排看。文件夹分错、两款共用一张图、只有局部照时，先查归属和视角。需要拆分时下载映射 CSV，用 `--mapping` 重新扫描到新目录。公开版收录 80 个品类名称，内置图像参考只有茶壶和扶手椅。限定 `C07` 只缩小候选范围，仍要看实物确认。可按[自有参考库说明](scripts/visual_batch/使用与审阅.md)扩充。

在网页中确认，下载并替换本批次的 `review.json`。也可直接编辑同一份文件。对每款核实以下字段，保留原来的 `_review_binding`。

| 字段 | 核对方式 |
| --- | --- |
| `category`、`group_confirmed` | 实物符合冲锋衣／雨衣品类后选 `C07`。确认照片属于同一款色后才填布尔值 `true` |
| `hero`、`detail`、`angle` | 使用该 SKU 在 `batch.json` 中的照片编号。即使两款都有 `0001`，所指的文件也可能不同 |
| `name`、`locked_features` | 黑款可写 `["黑色衣身","银色拉链","固定帽"]`，蓝款写 `["藏蓝色衣身","同色拉链","固定帽"]`。只锁定已确认的可见特征 |

不要把报价、功效参数或未确认赠品塞进 `locked_features`。这个字段会进入作图提示词。数值和商业条件走后面的证据流程。

```shell
python scripts/studio.py batch run --batch ../jackets/batch-01 --workers 2
```

两款 × 两站会形成四条状态记录。按当前默认配置，eBay 美国站的首图与细节图都可从原照制作，图库导出为 1600 × 1600。Wildberries 俄站的细节图来自原照，首图需宿主作图并回传，图库导出为 1800 × 2400。**同一俄站在 `deliver` 首图和附图中使用 900 × 1200，图组至少两张且要有区别。** 这些是 v1.7.0 内置工作流配置，具体任务以当前任务单和发布入口为准。增加 `--workers` 只调整本地任务并行数。

## 第二步　作图前后对照同一条任务

每次从 `status.json` 找到当前 `sku`、`platform` 和 `state`。只有 `awaiting_host` 中的 `pending` 才是待回传图位。

| 什么时候 | 应读取的记录 | 遇到差异时 |
| --- | --- | --- |
| 首次作图 | `pending[].task` 指向任务单，`source` 指向选中原照。两者路径都相对于批次根目录 | 打开原照，按任务单中的 `role`、`size`、`prompt`、`locked_features` 和 `unknown` 核对后再画 |
| 切换会话或接手他人任务 | 重新打开本批 `batch.json` 和最新 `status.json`，对照原先记下的 `batch_id`、`task`、`task_sha256`、`role_version` | 任务或图位版本改变时暂停旧图回传，重新取当前任务 |
| 从黑款切到蓝款 | 只附蓝款任务与蓝款原照。把可复用风格写成短句 | 不把上一款成图当作当前商品的结构依据 |
| 从首图切到细节图 | 对照首图与选中的局部原照，检查拉链头、走线、颜色与实际裁切 | 看不清就换细节照，不让模型补画内部结构 |

### 可直接交给 Codex 或设计师的说明

> 本轮只处理 JKT-NVY、wildberries、hero。请从这批最新的 status.json 读取对应 pending 记录，核对任务单和 source 原照。先复述 SKU、市场、图位、画幅、锁定特征与未核项。仅沿用上一轮的柔光和留白。用蓝款原照确认衣身、同色拉链和帽型，保留原标识，不加价格、参数、徽章或赠品。若任务与照片不符，指出冲突并停止本图。完成后给出成图文件、实际工具和与原照逐项对照的结果，暂不签审或上传。

为了让交接能跨会话核对，建议在派发时把该条 `pending` 记录单独保存到私有工作单。下面两段 PowerShell 在同一个终端内依次使用。第一段在**开始作图前**选出唯一任务。

```powershell
$batch = "../jackets/batch-01"
$rows = Get-Content "$batch/status.json" -Raw -Encoding UTF8 | ConvertFrom-Json
$job = @($rows | Where-Object {
    $_.sku -eq "JKT-NVY" -and $_.platform -eq "wildberries" -and $_.state -eq "awaiting_host"
})
if ($job.Count -ne 1) { throw "请核对本批 SKU、平台及当前状态" }
$slot = @($job[0].pending | Where-Object { $_.role -eq "hero" })
if ($slot.Count -ne 1) { throw "当前没有唯一待回传首图" }
$task = $slot[0].task
$version = $slot[0].role_version
$slot[0] | Format-List
Get-Content (Join-Path $batch $task) -Raw -Encoding UTF8
```

作图完成并人工对照后，填写真实工具名和成图路径，使用派发时保存的版本回传。不要在旧成图上改填新的图位版本。

```powershell
$engine = Read-Host "实际作图工具名"
python scripts/studio.py batch receive --batch $batch --task $task --role-version $version --image "../jackets/JKT-NVY-wb-hero.png" --engine $engine
```

程序会检查任务路径、任务摘要、版本和画幅。若同图位旧母版或同批其他款素材与回传图像素完全相同，要先核对文件来源。只有确实允许复用且已核实，才用 `--reuse-reason` 记录理由。裁切、重压缩和局部重绘后的相似图仍需看图确认。

## 第三步　让参数和促销条件跟随证据

需要将图片、价格和本地化终稿一起交付时，每款分别执行 [完整交付](GUIDE.zh-CN.md) 的 `deliver plan`。同一款可以在一个请求的 `targets` 中列出多个站点。以下展示黑款请求顶层的 `evidence` 部分，实际建单时还需指定图位和对应目标语言的文案。

```json
{
  "evidence": {
    "black_length_us": {
      "sku": "JKT-BLK", "topic": "dimensions", "status": "confirmed",
      "channel": "ebay", "market": "US", "locale": "en-US",
      "source": "黑款测量表第 3 行", "value": "Length 68 cm"
    },
    "promotion_terms": {
      "sku": "JKT-BLK", "topic": "promotion_terms", "status": "confirmed",
      "channel": "ebay", "market": "US", "locale": "en-US",
      "source": "美国站会员活动确认单", "value": "Members only USD 89"
    }
  }
}
```

1. 在 `plan.json` 查看 `evidence_by_target`。若第一个目标是 eBay US、第二个是 Wildberries RU，上面两项只应出现在 `target-01`。证据未注明范围时可能适用于多个目标，站点专属凭证应写清限制。
2. 将美国站稿中的金额、币种和会员条件一起核对。换俄站没有适用凭证时，先删掉相应主张或补充本款可用证据。不能自行换汇或推断两站活动相同。
3. 蓝款另建单并使用自己的 70 cm 凭证。图内文字按每个图位的 `image_text` 填写，禁字首图传 `[]`。在详情页引用美站黑款长度时，使用该目标提供的 `claim.black_length_us`。

程序可核对已识别的数值、单位、条件和证据范围。原始证明是否真实、自然语言中的隐含承诺、图上实物和文字是否与稿件一致，仍由复核人判断。

## 第四步　退回哪一张，就重做哪一张

批次状态为 `awaiting_visual_review` 时，逐图打开最终预览，与本款原照和同组其他图片并排核对。检查颜色、拉链、标识、件数、裁切、文字和图位差异。将网页导出的 `visual-review.json` 放到该条状态的 `folder` 目录，再次执行 `batch run`。复核人应写出具体可定位的差异，不能只写“符合要求”。

例如蓝款俄站首图被画成了银色拉链。原照与锁定信息都正确时，可针对这一个图位重做。

```shell
python scripts/studio.py batch redo --batch ../jackets/batch-01 --sku JKT-NVY --platform wildberries --role hero
```

新任务会保留历史版本，未替换的合格图位可沿用。读取新的 `pending`，重新回传并复核整组。若根因是归组错误或照错了商品，先改映射或原始资料并重扫。若原照选择或锁定信息错误，在当前归组表中纠正后重新运行批次。只需刷新页面时执行 `python scripts/studio.py batch report --batch ../jackets/batch-01`。

完整交付使用另一套审核记录。正文变化时在首次打包前重新运行 `deliver review`，选择新的输出文件名，只提交最新审核表及原路径终稿。保留 `review-head.json` 和已有的 OCR 快照。已经交付或需要修改冻结的图位、证据、提示词时，用新目录重新建单。详见[交付与恢复](references/交付与恢复.md)。
