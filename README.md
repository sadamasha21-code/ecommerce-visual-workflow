# 电商视觉工作室

**Ecommerce Visual Workflow · Codex Skill · v1.7.0**

从一款商品的实拍图和已核实资料开始，制作平台分镜、图内文案和商品详情页。每张图记录所用素材和可引用的证据，交付前由人逐图审核。

[下载 v1.7.0 安装包](https://github.com/sadamasha21-code/ecommerce-visual-workflow/releases/download/v1.7.0/ecommerce-visual-workflow-v1.7.0.zip)　·　[中文使用指南](GUIDE.zh-CN.md)　·　[平台尺寸速查](PLATFORM-SIZES.md)　·　[批量上下文与 AI 幻觉](BATCH-CONTEXT.md)　·　[版本记录](CHANGELOG.md)　·　[MIT 协议](LICENSE)

> A Codex skill for planning product images, checking localized claims and exporting reviewed galleries and product detail pages. Bring your own product photos and image tools. The offline demo uses two public-domain museum objects.

## 这套工具解决什么问题

| 做图时常遇到的情况 | 工作室怎样处理 | 交付前看哪里 |
| --- | --- | --- |
| 同款铺多个站点，方图裁掉了帽子，封面尺寸又不一样 | 按市场、商品子类和图位选画布，分开准备首图、附图、详情和封面 | 任务规格、裁切后的预览和待核原因 |
| 几十个 SKU 同时制作，颜色、细节或附件串到其他款 | 归组后保留每款的原照、视角和图位编号，检查重复图片与修订版本 | 批次审阅页与同款原照 |
| 跨语言改稿后，竞品参数变成了自家卖点，会员价丢了条件 | 按 SKU、渠道、市场和语言筛凭证，核对参数、单位、包装和优惠条件 | 终稿、逐图文字及对应证据 |
| 只改第二张图，旧文件却被当成最新结果 | 记录母版、回执和复核轮次，提交前重新检查工作图与签审版本 | 当前复核表、交付清单与 ZIP |

## 先选你要的结果

| 需要 | 入口 | 可以拿到 |
| --- | --- | --- |
| 首图策划、文案或审稿 | 在 Codex 中点名 Skill | 买家问题、证据缺口、分镜和设计执行卡 |
| 单款多站点交付 | [deliver 工作流](GUIDE.zh-CN.md) | 独立图片、本地化终稿、规格、复核记录与 ZIP |
| 多款商品归组 | [batch 使用说明](scripts/visual_batch/使用与审阅.md) | 款色与视角候选、批次审阅页、逐款状态 |
| 已审图片排详情页 | [连续详情页](references/连续详情页.md) | 长图、无缝分片、引用依据和 ZIP |

内置 **25 个视觉场景模板、16 个渠道的构图配置、9 个单品图库导出配置、80 类文字目录**。各入口覆盖范围不同，遇到待核项会暂停。实际尺寸、活动条件、类目和上传要求仍需按具体站点确认。

## 平台数据与尺寸速查

研究库记录了 **158 条公开案例和 559 条逐图观察**。按 77 个研究子类整理的 358 个渠道组合中，116 个有同渠道资料，242 个只有跨渠道参考。构图和文字识别使用更大的 80 类目录。研究笔记用于回答“该拍什么”，商品卡及本款证据用于回答“可以宣称什么”。

下表列出图文整包 `deliver` 的首图和附图默认画布，单位为 px，顺序为宽 × 高。6 个市场共 20 组渠道与站点。各入口的限制、图数、允许文字、研究覆盖与 9 套图库导出规格见[完整尺寸表](PLATFORM-SIZES.md)。

| 渠道与市场 | 首图 / 附图 | 其他图位或例外 |
| --- | --- | --- |
| 淘宝、天猫、拼多多、抖音小店、小红书、视频号／微信小店 · CN | 1200×1200 | 天猫直播预告 900×1600 或 1600×900。微信小店短视频封面 900×1440 |
| 京东 · CN | 800×800 | 京东快报长文封面 1200×900 |
| Amazon · US / GB，eBay · US | 1600×1600 | Amazon US 详情图作模块草图，另核 A+ 模块与品牌资格 |
| Shopify · US / GB / DE / CN | 1200×1200 | 详情单图同尺寸，另核店铺主题裁切 |
| TikTok Shop、Temu · US | 1200×1200 | Temu 的 C07 冲锋衣／雨衣为 1350×1800 |
| Shopee、Lazada · SG | 1200×1200 | 视频封面与 Feed 首幅分别按 900×1440 和 1200×1200 试排 |
| Wildberries、Ozon · RU | 900×1200 | Wildberries 单品图库默认 1800×2400，八图预设 1200×1600 |

以上是工作室配置。商家后台的现行要求需按账号和实际入口核实。Temu US 和 Ozon RU 的商家站内静态内容封面仍待核，不能用商品图画布代替。

## 从一张图到整批交付

1. **确定范围。** 先说 SKU、站点、图位、是否允许加字。只需要策划时，交付证据缺口和执行卡即可。
2. **选素材。** 原照按款色入库，核对整件、侧背和局部。批次流程建立逐款图库。整包流程按单一 SKU 建单，在同一个请求里列多个目标。
3. **制作与回传。** 每次只使用当前任务的冻结原照和提示词。可以使用实拍、原照排版、宿主作图工具或自备适配器。每张成图按编号收回。
4. **核对与修改。** 先对照原照看商品，再检查叠字、语言、卖点和组图顺序。图库可单图修订。图文整包的已冻结输入需要改动时重新建单。
5. **导出。** 通过复核后导出文案、规格和图片 ZIP，或把已审图排成连续详情页。长图默认宽 750 px，可按模块导出无缝分片。

## 批量上下文与 AI 幻觉

例如黑款与藏蓝款外套共用灯光和构图。黑款的银色拉链、美国站衣长凭证和会员价分别属于不同层级，不能因两款相似就一起复用。

| 切换任务 | 可以沿用 | 必须重新对照 |
| --- | --- | --- |
| 黑款首图 → 黑款细节图 | 同款原照、已核外观和套图风格 | 局部视角、裁切及该图位可用文字 |
| 黑款美国站 → 黑款俄站 | 同款结构与适用的实物照片 | 站点凭证、语言、币种、价格、图位尺寸 |
| 黑款 → 藏蓝款 | 经确认的品牌风格和构图方法 | 照片、拉链颜色、规格、附件、价格与审核意见 |
| 终止会话后继续 | 当前任务目录、批次状态和回执 | 最新图位版本、未决事项和实际待处理文件 |

**没有证据时**，把数据列为待核，或改拍能从实物看清的结构。**生成后**，程序能检查已登记参数、重复像素、工作图变化和提供的 OCR 记录。模型画错纹理、虚构口袋、漏掉细节、混用相似款等情况仍需真人对照原照。查看[两款两站的完整示例和跨会话交接提示](BATCH-CONTEXT.md)。

## 安装

1. 从 [Releases](https://github.com/sadamasha21-code/ecommerce-visual-workflow/releases/tag/v1.7.0) 选择附件 ecommerce-visual-workflow-v1.7.0.zip，解压后保留整个 ecommerce-visual-workflow 文件夹。
2. 将文件夹放入 Codex 的 skills 目录。Windows 默认使用 %USERPROFILE%\.codex\skills，macOS 和 Linux 默认使用 ~/.codex/skills。已有同名版本时先将旧目录备份到 skills 外，避免混装。确认 SKILL.md 就在 ecommerce-visual-workflow 目录下。
3. 进入该目录，用 Python 3.12 安装本地脚本依赖。建议使用独立虚拟环境。

```shell
python -m pip install -r requirements.txt
python scripts/studio.py deliver --help
```

也可以直接克隆本仓库，将仓库根目录作为 Skill 目录。在新的 Codex 会话中输入下面的示例，并附上自己有权使用的照片和资料。

> 使用 $ecommerce-visual-workflow，为这款黑色连帽外套做一张 Shopify 中国站首图和两张附图。首图不加字，附图展示帽兜和拉链。先交分镜和中文短句。没有实测依据的参数列为待核，不要生图或上传。

## 不用外部服务即可试排

在仓库根目录运行以下命令。输出目录请使用新名称。

```shell
python scripts/studio.py batch compose --brief "scripts/visual_batch/示例分镜/02-WB附图.json" --out "../teapot-preview"
```

打开输出目录中的 decision.json 和预览图，核对原照、图位与裁切。演示素材来自[公共领域馆藏](scripts/visual_batch/样例原照/来源.md)。内置视觉索引只用于演示茶壶与扶手椅。制作实际商品时按[操作说明](scripts/visual_batch/使用与审阅.md)导入自己的参考库并核对归组。

## 换成自己的商品

将 [商品卡示例](examples/product.json) 和 [图位请求](examples/request.json) 复制到私有工作目录，放入自己的 front.png，按实物更新字段。按[第一款商品的完整操作](GUIDE.zh-CN.md)完成建单、收图、复核和打包。

- 只做策划时无需生成或回传图片。工具没有附带模型、密钥或付费额度。要出图时可使用实拍照、宿主工具或[自行配置的桥接程序](references/creative-cases/WorkBuddy生图接入.md)。
- 商品照片、报价、用户资料和交付结果保存在仓库之外。确认授权及费用后才向外部服务发送材料。工作室不会自动将商品发布到店铺。
- 历史案例供构图研究使用。商品主张需要本款证据，图片中的字、商标、实物和审稿意见仍需人工确认。遇到缺图或撤审，查看[交付与恢复](references/交付与恢复.md)。

## 继续阅读

[创意模板](references/creative-cases/导览.md) · [渠道与图位](references/platform-playbooks.md) · [商品图研究](references/商品图研究检索.md) · [来源与许可](THIRD_PARTY_NOTICES.md)

提交问题时请提供运行环境、最小复现步骤及已脱敏的错误提示。请勿上传商家原图、签审原件、订单或密钥。
