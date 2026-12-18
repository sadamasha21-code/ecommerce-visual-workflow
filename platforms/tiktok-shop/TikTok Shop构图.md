# TikTok Shop · 构图与图序

首图正面识别实物，附图再说明在什么情境下使用。

**首图**　正方形，正面实拍完整入图，单一商品或确实随货的一套。

**下一张解决的问题**　快速理解一项可见细节。

**详情页**　沿用商品事实组织使用情境、外观特征和其他实际角度。



## 可编辑配置

编辑下方 JSON 后，新建任务即可采用新版；既有任务保留快照。

```json
{
  "id": "tiktok-shop",
  "version": "0.1.0",
  "evidence": "依据所给笔记拟定的设计默认；待店铺素材或实验数据校正",
  "gallery_sequence": [
    "hero",
    "detail",
    "angle",
    "scene"
  ],
  "default_roles": [
    "hero",
    "detail"
  ],
  "roles": {
    "hero": {
      "capability": "source_framing",
      "goal": "看清售卖商品的真实正面",
      "layout": "正方形，正面实拍完整入图，单一商品或确实随货的一套。",
      "background": "首图使用纯白底实拍；原底不合适时需先取得合适的素材。",
      "text": "图库不后加文字、Logo、水印、边框或图形；保留商品原有标识。"
    },
    "detail": {
      "capability": "source_detail",
      "goal": "快速理解一项可见细节",
      "layout": "用原图或其他角度提供有区别的近景，逐张确认展示内容。",
      "background": "用自然色的照片，避免滤镜。",
      "text": "图库不后加文字、Logo、水印、边框或图形；保留商品原有标识。"
    }
  },
  "detail_page": "沿用商品事实组织使用情境、外观特征和其他实际角度。"
}
```
