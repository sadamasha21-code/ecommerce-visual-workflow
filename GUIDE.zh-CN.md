# 电商视觉工作室 v1.7.0 使用指南

[平台与尺寸表](PLATFORM-SIZES.md) · [多款多站点对照与防幻觉](BATCH-CONTEXT.md) · [回到首页](README.md)

先用一款商品、一张照片、一个站点跑通流程。完成后，你会得到首图 JPEG、中文文案、图位规格、复核记录和交付 ZIP。详情页是可选步骤。

## 只要分镜或文案时

将商品照片和资料提供给 Codex，在对话中点名 Skill，说明交付范围。可以直接使用这段请求。

> 使用 $ecommerce-visual-workflow，按我提供的实拍图和商品卡，为 Shopify 中国站设计一张首图和两张附图。首图不加字，附图分别展示帽兜和拉链。请只给我三张执行卡、中文标题和需要补证的事实。先不要生图或上传。

没有证据的尺寸、性能、赠品和优惠先列入待核项。只做文案或审稿时可以在这里结束。

## 1. 准备工作目录

下面的命令都在包含 `SKILL.md` 和 `scripts/` 的 Skill 根目录运行。建议用 Python 3.12，在独立虚拟环境中安装依赖。若你的 Python 命令为 `python3`，请统一替换。

```shell
python -m pip install Pillow numpy fonttools
python scripts/studio.py deliver --help
```

在 Skill 文件夹**旁边**创建 `my-product`。把有权使用的本款正面实拍图放入其中，所有 JSON 文件以 UTF-8 保存。原照、商家资料和交付任务请保存在私有工作区。

```text
工作区/
├── ecommerce-visual-workflow/
│   ├── SKILL.md
│   └── scripts/
└── my-product/
    ├── front.png
    ├── product.json
    └── request.json
```

以下示例使用虚构货号 `JKT-BLK`，假设商品为一件黑色连帽拉链冲锋衣。可先用一张正方形、至少 1200 × 1200 像素的成品实拍照完成本地练习。若原图是 JPEG，在 JSON 和后续命令中填实际文件名。请按实物替换示例资料。

### 商品卡 product.json

```json
{
  "sku": "JKT-BLK",
  "category": "C07",
  "common": {
    "name": "黑色连帽外套",
    "color": "黑色",
    "visible_features": [
      "连帽",
      "正面拉链"
    ]
  },
  "localized": {
    "zh-CN": {
      "title": "黑色连帽拉链外套",
      "description": "这款黑色外套带有帽兜，正面采用拉链开合。"
    }
  },
  "assets": [
    {
      "file": "front.png",
      "sku": "JKT-BLK",
      "role": "whole"
    }
  ]
}
```

- `sku` 标识具体款色，必须和素材所属 SKU、命令中的 `--sku` 一致。不同款色分开建单。
- `C07` 对应冲锋衣／雨衣。其他品类查 `scripts/visual_batch/catalog.json`。
- `common` 放通用事实，`localized` 放目标地区的标题和文案。`file` 相对于商品卡所在目录。

### 图位请求 request.json

```json
{
  "category": "C07",
  "targets": [
    {
      "platform": "shopify",
      "market": "CN",
      "images": [
        {
          "slot": "hero",
          "case": "hero-image",
          "assets": [
            0
          ],
          "image_text": []
        }
      ]
    }
  ]
}
```

这里的 `assets: [0]` 选择商品卡中第一张照片。`image_text: []` 表示该图不新增可读文字，实物原有标记仍需保留。换平台前，在 `scripts/visual_batch/composition/platforms/` 查询对应配置，核对市场、图位、张数和具体入口。市场对应的语言见 `scripts/visual_batch/composition/locales.json`。

## 2. 创建任务并核对计划

`run-01` 由命令创建，请选用尚不存在的目录。

```shell
python scripts/studio.py deliver plan --product ../my-product/product.json --request ../my-product/request.json --sku JKT-BLK --run ../my-product/run-01
```

打开 `../my-product/run-01/plan.json`，找到 `tasks` 的第一项。示例中的目标编号为 `target-01`，首图任务编号为 `target-01-01`。

| 检查项 | 下一步 |
| --- | --- |
| `state` 为 `awaiting_image` | 核对选用原照、`specification.size` 和提示词，再制作这张图 |
| `state` 为 `held` | 阅读 `reason`，补齐素材或修正请求，在新目录重新建单 |
| `plan.json` 未生成 | 查看终端错误，先解决 SKU、路径、格式或证据问题 |

本例输出尺寸是工作室配置的 1200 × 1200 像素。实际投放前仍要核对店铺主题和发布入口。建单会保存原照快照和提示词，后续请勿直接修改 `plan.json`、`assets/` 或 `prompts/`。

## 3. 接收首图并检查文案

若实拍照已符合构图和像素要求，可以直接交回原图，下面这条命令不会调用在线生图服务。

```shell
python scripts/studio.py deliver receive --run ../my-product/run-01 --task target-01-01 --image ../my-product/front.png --engine "实拍原图"
```

如需另行制作，使用该任务的 `prompts/target-01-01.txt` 和对应参考图。完成后把上方的 `--image` 改为实际成图路径，`--engine` 改为实际作图工具。**每个图位只选一种回传方式**。多个图位按各自编号分别回传。

打开任务目录中的 `images/target-01-01.jpg` 核对最终成图。然后检查 `copy-draft.json` 中 `target-01` 的中文稿。保留目标编号，至少填写 `title` 和有效的 `description` 或 `bullets`。如有图内文字，终稿的 `image_text` 按计划中的图位顺序排列。需要改动图内文字时请更新请求并重新建单。

## 4. 生成审核表并逐项复核

```shell
python scripts/studio.py deliver review --run ../my-product/run-01 --copy ../my-product/run-01/copy-draft.json --dest ../my-product/run-01/review-01.json
```

打开刚生成的 `review-01.json`。建单时附带的 `review-template.json` 仅供预览，不能用于提交。请依据实际观察填写下列字段。

| 位置 | 要记录的内容 |
| --- | --- |
| 顶层 `reviewer` | 实际复核人 |
| `images` 下每张图的 `observation` | 对照原照检查款色、轮廓、构造、标记与裁切，写下具体观察 |
| 每张图的 `text_observation` | 逐字核对新增文字及原标。无叠字也要检查有无意外生成的文字 |
| `copies` 下每个目标的 `observation`、`language`、`facts`、`platform` | 分别记录整体意见、语言与单位、事实来源、店铺与图位适用性 |
| 每张图及每份文案的 `approved` | 确认通过才填布尔值 `true`。仍有疑点时保留 `false` |

保留程序生成的编号、摘要、文字清单和 OCR 记录。没有 OCR 转录时由人工核字。已提供转录时，按 `ocr_resolution` 中的疑点逐项裁定，真实错字要退回修图。提交前不要移动或另存当前审核表与终稿。

## 5. 验收并打包

```shell
python scripts/studio.py deliver finish --run ../my-product/run-01 --copy ../my-product/run-01/copy-draft.json --review ../my-product/run-01/review-01.json
```

查看 `run-01/delivery-check.json`。状态为 `reviewed_delivery` 时，从 `run-01/delivery/delivery.zip` 取得交付包。包内含图片、文案、规格、提示词、商品资料和审核依据，转交前请确认收件人适合接收这些信息。此步骤只在本地打包，未上传店铺。

## 6. 可选生成连续详情页

保留完整任务目录和当前复核原件，先导出中文分镜。

```shell
python scripts/studio.py detail-draft --run ../my-product/run-01 --target target-01 --locale zh --dest ../my-product/page.json
```

编辑 `page.json` 中每屏的 `title` 和 `body`。从 `available_evidence` 选取实际支持该屏内容的键，写入模块的 `evidence` 数组。保留原始证据清单、来源绑定和图位编号。审完后填写 `reviewed_by`，再输出到新目录。

```shell
python scripts/studio.py detail-render --run ../my-product/run-01 --plan ../my-product/page.json --dest ../my-product/page-01
```

查看 `page-01/detail.png`、分片和 `details.zip`，在手机上检查可读性。若默认字体不可用或缺字，追加 `--font` 并传入有使用权、覆盖目标文字的 OTF 或 TTF 文件路径。

## 如何给数字和促销文案提供依据

只在有真实记录时填写证据。假设货号对应的成衣确有衣长 68 厘米的测量记录，可以在 `request.json` 顶层、与 `targets` 平级加入以下对象中的 `evidence` 字段。示例数值和来源请按实测替换。

```json
{
  "evidence": {
    "length": {
      "sku": "JKT-BLK",
      "topic": "dimensions",
      "source": "本款成衣测量表第 3 行",
      "status": "confirmed",
      "value": "衣长 68 cm",
      "channel": "shopify",
      "market": "CN",
      "locale": "zh-CN"
    }
  }
}
```

重新建单后，可在适用目标的文案中引用该事实。详情页使用 `claim.length`。请区分成衣、人体和包装尺寸，尺码不同的记录分别核对。带市场或渠道限制的资料只能用于相应目标。

报价还需本次适用的 `promotion_terms`，包括单一有效价格、币种及适用人群。海报标题、副标题、价格和行动语须与逐图文字顺序一致。多档活动拆开核对，另外人工确认有效期、库存和资格。

## 出错后从哪里继续

| 情况 | 处理办法 |
| --- | --- |
| 文件找不到或素材无法使用 | 检查相对路径、SKU、市场、语言、渠道与使用许可。换素材后用新目录建单 |
| 有效像素不足或比例不符 | 按 `specification.size` 提供符合画幅的高分辨率原件 |
| 仅需更改尚未交付的正文 | 在工作文案中改稿，重新执行 `deliver review`，把 `--dest` 改为新文件名，如 `review-02.json`。重新逐项复核，`finish` 改用该表 |
| 审核表过期、路径或 OCR 记录不符 | 使用最新签发的表和原路径终稿。恢复原始 `review-head.json` 及已有的 `ocr-evidence.json`。无法恢复时重新建单 |
| 提交结果为 `needs_review` | 查看 `delivery-check.json` 的 `issues`。补齐缺项后重试。保持打包过程中文件不变 |
| 已接收的图片要替换、已打包后要改稿，或继续旧版完整交付 | 保留原目录，用更新后的原始输入另建 `run-02` 并重新回传、复核和打包 |

更多字段说明见 Skill 根目录下的 `references/交付与恢复.md`。
