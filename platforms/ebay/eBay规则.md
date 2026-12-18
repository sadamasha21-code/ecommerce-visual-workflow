# eBay · 规则与导出

适用站点 **US**，入口为商品卡图库。制作尺寸与压缩品质为工作室输出参数。每条规则按 source 字段回溯来源，来源未公开生效日时记录为 null。

普通美国站商品刊登图库；汽车等专用入口需单独核对。

## 首版核验摘要 · 2026-11-26

- 普通美国站刊登至少 1 张、最多 24 张，电脑上传每张最多 12 MB。图片政策给出长边至少 500 px。
- 官方建议约 1600 × 1600；商品状态要准确，不叠字、营销图、边框或水印。

后续修改以下方配置块为准，规则有变动时同步更新本页摘要。

- notes · [[电商作图超级skill（平台规格）]]
- policy · [eBay · 图片政策](https://www.ebay.com/help/policies/listing-policies/picture-policy?id=4370)
- upload · [eBay · 添加刊登图片](https://www.ebay.com/help/selling/listings/creating-managing-listings/x?id=4148)



## 可编辑配置

编辑下方 JSON 后，新建任务即可采用新版；既有任务保留快照。

```json
{
  "id": "ebay",
  "market": "US",
  "entry": "商品卡图库",
  "category_scope": "一般商品；特殊类目另核",
  "version": "0.1.0",
  "updated_at": "2026-11-26",
  "effective_at": null,
  "sources": {
    "notes": {
      "label": "电商作图超级skill（平台规格）"
    },
    "policy": {
      "label": "eBay · 图片政策",
      "url": "https://www.ebay.com/help/policies/listing-policies/picture-policy?id=4370"
    },
    "upload": {
      "label": "eBay · 添加刊登图片",
      "url": "https://www.ebay.com/help/selling/listings/creating-managing-listings/x?id=4148"
    }
  },
  "export": {
    "size": [
      1600,
      1600
    ],
    "format": "JPEG",
    "jpeg_quality": 91,
    "level": "internal"
  },
  "rules": [
    {
      "id": "ebay-v1",
      "scope": "gallery",
      "key": "min_long_edge",
      "value": 500,
      "level": "required",
      "status": "verified",
      "source": "policy",
      "confidence": "high",
      "verified_at": "2026-11-26",
      "effective_at": null,
      "note": "照片长边至少 500 px。"
    },
    {
      "id": "ebay-v2",
      "scope": "gallery",
      "key": "min_count",
      "value": 1,
      "level": "required",
      "status": "verified",
      "source": "upload",
      "confidence": "high",
      "verified_at": "2026-11-26",
      "effective_at": null,
      "note": "至少一张。"
    },
    {
      "id": "ebay-v3",
      "scope": "gallery",
      "key": "max_count",
      "value": 24,
      "level": "required",
      "status": "verified",
      "source": "upload",
      "confidence": "high",
      "verified_at": "2026-11-26",
      "effective_at": null,
      "note": "普通刊登图库最多 24 张。"
    },
    {
      "id": "ebay-v4",
      "scope": "gallery",
      "key": "max_bytes",
      "value": 12000000,
      "level": "required",
      "status": "verified",
      "source": "upload",
      "confidence": "high",
      "verified_at": "2026-11-26",
      "effective_at": null,
      "note": "电脑上传入口单张上限 12 MB。"
    },
    {
      "id": "ebay-v5",
      "scope": "gallery",
      "key": "visual",
      "value": true,
      "level": "required",
      "status": "verified",
      "source": "policy",
      "confidence": "high",
      "verified_at": "2026-11-26",
      "effective_at": null,
      "note": "如实展示该件商品，无后加边框、文字、营销图或水印。二手、损坏品使用该实物照片。"
    },
    {
      "id": "ebay-p1",
      "scope": "gallery",
      "key": "formats",
      "value": [
        "JPEG",
        "PNG",
        "GIF",
        "TIFF",
        "BMP",
        "WEBP",
        "HEIC",
        "AVIF"
      ],
      "level": "candidate",
      "status": "pending",
      "source": "notes",
      "confidence": "unconfirmed",
      "verified_at": null,
      "effective_at": null,
      "note": "原稿所列格式在具体上传端可能有差异。"
    },
    {
      "id": "ebay-rec-size",
      "scope": "gallery",
      "key": "preferred_size",
      "value": [
        1600,
        1600
      ],
      "level": "recommended",
      "status": "verified",
      "source": "upload",
      "confidence": "high",
      "verified_at": "2026-11-26",
      "effective_at": null,
      "note": "普通刊登图片的推荐拍摄尺寸。"
    }
  ]
}
```
