# eBay · 构图与图序

让买家判断这一件实物的状态，尤其是磨损和附件情况。

**首图**　方幅容纳原始全貌，保留边缘、成色和可见瑕疵。

**下一张解决的问题**　判断一个真实表面或使用痕迹。

**详情页**　图库优先提供真实状态和其他实拍角度，描述中可补已确认的缺陷。



## 可编辑配置

编辑下方 JSON 后，新建任务即可采用新版；既有任务保留快照。

```json
{
  "id": "ebay",
  "version": "0.1.0",
  "evidence": "依据所给笔记拟定的设计默认；待店铺素材或实验数据校正",
  "gallery_sequence": [
    "hero",
    "detail",
    "angle",
    "package"
  ],
  "default_roles": [
    "hero",
    "detail"
  ],
  "roles": {
    "hero": {
      "capability": "source_framing",
      "goal": "辨认当前售卖物品的整体状态",
      "layout": "方幅容纳原始全貌，保留边缘、成色和可见瑕疵。",
      "background": "真实、平整、少干扰的实拍背景。",
      "text": "照片不加文字、边框、水印及营销图形。"
    },
    "detail": {
      "capability": "source_detail",
      "goal": "判断一个真实表面或使用痕迹",
      "layout": "从本件实拍裁出局部，清晰呈现接缝、标签或磨损。",
      "background": "保留划痕与色差。",
      "text": "照片不加文字、边框、水印及营销图形。"
    }
  },
  "detail_page": "图库优先提供真实状态和其他实拍角度，描述中可补已确认的缺陷。"
}
```
