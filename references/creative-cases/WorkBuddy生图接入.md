# 从已建任务制作并回传成图

在包含 `SKILL.md` 的工作室根目录打开终端。下例假设任务目录为 `../job`，图位为 `target-01-01`。按实际任务替换路径和编号。开始前先读 `plan.json`，只制作处于 `awaiting_image` 的图位。

## 用已有宿主完成制作

1. 打开 `../job/prompts/target-01-01.txt`，按任务中的 `source_assets` 找到冻结原照。任务中的路径以任务目录为基准。保持原提示词文件不变。
2. 在 WorkBuddy、Codex 或已授权的制作工具中，以这一图位的提示词和原照制作一张图。检查主体、画幅、可读文字及有效像素。将所选文件保存到独立位置。
3. 手动回传时，`--engine` 写实际工具名。以下命令假定使用 WorkBuddy，并把结果保存在 `../artwork/hero.png`。

```powershell
python scripts/studio.py deliver receive --run ../job --task target-01-01 --image ../artwork/hero.png --engine WorkBuddy
```

如果已使用下方的通道派发，请回传该通道的对应输出文件，并如实填写通道名。切勿把其他任务、其他款式或旧版本的结果当作本次回传。

## 可选的本地命令桥接

`deliver dispatch` 可对接用户自行安装的命令行桥接程序。先在当前终端通过 `DREAMINA_BIN` 或 `APIZ_BIN` 配置对应的本地可执行程序路径。账号和服务配置由本地工具管理。公开模板不携带服务密钥，把密钥留在本地凭证管理工具中。

桥接程序需要接收 `--prompt-file`、`--size`、`--output-dir` 以及可重复的 `--image`。`--size` 是请求画幅比例。程序应把完成的单帧 JPG、PNG 或 WebP 文件写进输出目录，再返回成功状态。最终交付仍按任务中的目标像素检查。

先执行下面的预检命令。省略 `--execute` 时只查看生成参数、图源数量、比例及可用性。

```powershell
python scripts/studio.py deliver dispatch --run ../job --task target-01-01 --channel dreamina
```

使用另一通道时将 `dreamina` 换成 `apiz`。确认所选程序能接收这些参数，并确认服务费用以及商品原照和提示词是否可以发给该服务。只有确认后才在预检命令末尾追加 `--execute`。实际执行需要明确通道。检查 `../job/dispatch/target-01-01.json` 中记录的请求编号和输出，再用 `deliver receive` 回传选中的结果。若记录显示 `unknown`，先查询原请求，避免重复计费。

如原通道输出经过授权修图，核实原始请求后，回传时一并填写 `--request-id` 与 `--replacement-reason`，保留修订根据。

## 复核交付

逐图回传完毕，核实文案后生成本轮审核表。

```powershell
python scripts/studio.py deliver review --run ../job --copy ../job/copy-draft.json --dest ../job/review.json
```

由复核人实际查看各图、文字及所引证据，填写观察结论后再执行 `deliver finish`。需要新一轮复核时选新的表名。保留当前审核表、终稿、复核索引及已有 OCR 快照。详细步骤见[交付与恢复](../交付与恢复.md)。
