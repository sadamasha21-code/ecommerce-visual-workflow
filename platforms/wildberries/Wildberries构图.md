# Wildberries · 构图与图序

让搜索缩略图先读出完整商品轮廓，再用近景回答做工问题。

**首图**　竖版，正面单主体居中，保持商品边缘、原有标识与随货主体完整入画，四周留连续呼吸空间。

**下一张解决的问题**　看清原有表面和连接细节。

**详情页**　先给整体与近景，尺寸和礼品场景分别以商家数据和可用图为依据。



[WB 专项与八图用法](WB专项.md)。快速两图沿用原有输出；完整套图使用下方 `presets.wb-series` 与本 SKU 分镜。

## 可编辑配置

编辑下方 JSON 后，新建任务即可采用新版；既有任务保留快照。

```json
{
  "id": "wildberries",
  "version": "1.0.0",
  "evidence": "依据所给笔记拟定的设计默认；待店铺素材或实验数据校正",
  "gallery_sequence": [
    "hero",
    "detail",
    "scene",
    "dimensions"
  ],
  "default_roles": [
    "hero",
    "detail"
  ],
  "roles": {
    "hero": {
      "capability": "reference_edit",
      "goal": "在手机端识别完整单件商品",
      "layout": "竖幅单主体清楚居中，保持原视角；完整显示商品及有依据的随货部分。",
      "background": "平整浅暖灰棚拍背景，左上方柔光，只保留接触阴影。",
      "text": "本次图库不加字、角标、水印或道具。"
    },
    "detail": {
      "capability": "source_detail",
      "goal": "看清原有表面和连接细节",
      "layout": "从原始正面照片取有证据的局部，保留纹理方向和原有色差。",
      "background": "沿用实拍光线，尽量让真实局部填满画面。",
      "text": "本次图库不加字、角标、水印或道具。"
    },
    "use": {
      "requires_brief": true,
      "capability": "reference_edit",
      "goal": "解释一种已知的实际用途",
      "layout": "以原图可支持的角度展示实际接触关系，留出动作空间。",
      "background": "沿用套图已锁定的色温、光向和背景。",
      "text": "先交无字底图；有俄语终稿的图位按分镜独立排版。"
    },
    "views": {
      "requires_brief": true,
      "capability": "reference_edit",
      "goal": "辨认有依据的另一视角或补充的可见部位",
      "layout": "引入同 SKU 补充实拍；仅有一个视角时改为可见部位取景。",
      "background": "沿用套图已锁定的色温、光向和背景。",
      "text": "先交无字底图；有俄语终稿的图位按分镜独立排版。"
    },
    "size": {
      "requires_brief": true,
      "evidence_topic": "dimensions",
      "capability": "reference_edit",
      "goal": "说明有依据的实际尺寸或经选定的替代信息",
      "layout": "尺寸有实测值、单位和方向时制作无字底图，标线和文字另排。",
      "background": "沿用套图已锁定的色温、光向和背景。",
      "text": "先交无字底图；有俄语终稿的图位按分镜独立排版。"
    },
    "contents": {
      "requires_brief": true,
      "evidence_topic": "contents",
      "capability": "reference_edit",
      "goal": "明确真实随货范围或经选定的结构补充",
      "layout": "只有经确认的清单才能用于分件展示；否则采用分镜注明的可见区域。",
      "background": "沿用套图已锁定的色温、光向和背景。",
      "text": "先交无字底图；有俄语终稿的图位按分镜独立排版。"
    },
    "feature": {
      "requires_brief": true,
      "capability": "reference_edit",
      "goal": "回答一个有证据的购买问题",
      "layout": "单一主视角突出相关部件，避免无依据的性能演示。",
      "background": "沿用套图已锁定的色温、光向和背景。",
      "text": "先交无字底图；有俄语终稿的图位按分镜独立排版。"
    },
    "guide": {
      "requires_brief": true,
      "capability": "reference_edit",
      "goal": "解释一项有依据的操作或补充可见细节",
      "layout": "按同 SKU 使用资料安排步骤，缺说明书时采用分镜明确的真实局部。",
      "background": "沿用套图已锁定的色温、光向和背景。",
      "text": "先交无字底图；有俄语终稿的图位按分镜独立排版。"
    }
  },
  "detail_page": "先给整体与近景，尺寸和礼品场景分别以商家数据和可用图为依据。",
  "presets": {
    "wb-series": {
      "roles": [
        "hero",
        "use",
        "views",
        "detail",
        "size",
        "contents",
        "feature",
        "guide"
      ],
      "export_profile": "series",
      "requires_brief": true
    }
  }
}
```
