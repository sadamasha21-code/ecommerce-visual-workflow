# Ozon · 规则与导出

适用站点 **RU**，入口为商品卡图库。制作尺寸与压缩品质为工作室输出参数。每条规则按 source 字段回溯来源，来源未公开生效日时记录为 null。

原资料引用跨境 Global 口径。此配置针对 RU 目标的跨境图库制作；具体类目及卖家入口待核。

## 首版核验摘要 · 2026-11-26

- 原稿中的跨境图库口径为 3:4、单张 10 MB、最多 30 张，列及 JPG、PNG、HEIC 与 WebP。
- 服装鞋配与其他类目分开核验，900 × 1200 是此配置的制作目标。

后续修改以下方配置块为准，规则有变动时同步更新本页摘要。

- notes · [[电商作图超级skill（平台规格）]]



## 可编辑配置

编辑下方 JSON 后，新建任务即可采用新版；既有任务保留快照。

```json
{
  "id": "ozon",
  "market": "RU",
  "entry": "商品卡图库",
  "category_scope": "一般商品；特殊类目另核",
  "version": "0.1.0",
  "updated_at": "2026-11-26",
  "effective_at": null,
  "sources": {
    "notes": {
      "label": "电商作图超级skill（平台规格）"
    }
  },
  "export": {
    "size": [
      900,
      1200
    ],
    "format": "JPEG",
    "jpeg_quality": 91,
    "level": "internal"
  },
  "rules": [
    {
      "id": "ozon-p1",
      "scope": "gallery",
      "key": "min_size_other",
      "value": [
        200,
        200
      ],
      "level": "candidate",
      "status": "pending",
      "source": "notes",
      "confidence": "unconfirmed",
      "verified_at": null,
      "effective_at": null,
      "note": "普通类目候选最低像素，服鞋配饰另核。"
    },
    {
      "id": "ozon-p2",
      "scope": "gallery",
      "key": "min_size_fashion",
      "value": [
        900,
        1200
      ],
      "level": "candidate",
      "status": "pending",
      "source": "notes",
      "confidence": "unconfirmed",
      "verified_at": null,
      "effective_at": null,
      "note": "服鞋配饰候选最低像素。"
    },
    {
      "id": "ozon-p3",
      "scope": "gallery",
      "key": "max_size",
      "value": [
        4320,
        7680
      ],
      "level": "candidate",
      "status": "pending",
      "source": "notes",
      "confidence": "unconfirmed",
      "verified_at": null,
      "effective_at": null,
      "note": "原资料最大分辨率。"
    },
    {
      "id": "ozon-p4",
      "scope": "gallery",
      "key": "max_count",
      "value": 30,
      "level": "candidate",
      "status": "pending",
      "source": "notes",
      "confidence": "unconfirmed",
      "verified_at": null,
      "effective_at": null,
      "note": "跨境图库张数候选值。"
    },
    {
      "id": "ozon-p5",
      "scope": "gallery",
      "key": "max_bytes",
      "value": 10000000,
      "level": "candidate",
      "status": "pending",
      "source": "notes",
      "confidence": "unconfirmed",
      "verified_at": null,
      "effective_at": null,
      "note": "原稿单图体积。"
    },
    {
      "id": "ozon-p6",
      "scope": "gallery",
      "key": "formats",
      "value": [
        "JPEG",
        "PNG",
        "HEIC",
        "WEBP"
      ],
      "level": "candidate",
      "status": "pending",
      "source": "notes",
      "confidence": "unconfirmed",
      "verified_at": null,
      "effective_at": null,
      "note": "原稿列出的格式，需核对上传工具。"
    }
  ]
}
```
