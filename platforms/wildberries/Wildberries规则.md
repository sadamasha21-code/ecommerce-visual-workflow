# Wildberries · 规则与导出

适用站点 **RU**，入口为商品卡图库。制作尺寸与压缩品质为工作室输出参数。每条规则按 source 字段回溯来源，来源未公开生效日时记录为 null。

站点与品类例外、富媒体详情规格以及其他展示入口需另核。

## 首版核验摘要 · 2026-11-26

- 两篇官方说明均列出 JPG、PNG、WebP，单张最多 10 MB、压缩质量至少 65%；照片规范给出图库最多 30 张。
- 两份官方说明给出的最低尺寸分别为 700 × 900 和 700 × 933。快速图库预设取 1800 × 2400，八图套系预设取 1200 × 1600，保留原始冲突记录。

两个尺寸都是内部制作预设。八图用法见 [WB 专项](WB专项.md)。后续修改以下方配置块为准，规则有变动时同步更新本页摘要。

- notes · [[电商作图超级skill（平台规格）]]
- photo · [WB 卖家中心 · 商品照片规范](https://seller.wildberries.ru/instructions/ru/ru/material/item-photo-rules-recommendations-and-common-mistakes)
- card · [WB 卖家中心 · 创建商品卡](https://seller.wildberries.ru/instructions/ru/ru/material/how-to-create-card)



## 可编辑配置

编辑下方 JSON 后，新建任务即可采用新版；既有任务保留快照。

```json
{
  "id": "wildberries",
  "market": "RU",
  "entry": "商品卡图库",
  "category_scope": "一般商品；特殊类目另核",
  "version": "1.0.0",
  "updated_at": "2026-11-26",
  "effective_at": null,
  "sources": {
    "notes": {
      "label": "电商作图超级skill（平台规格）"
    },
    "photo": {
      "label": "WB 卖家中心 · 商品照片规范",
      "url": "https://seller.wildberries.ru/instructions/ru/ru/material/item-photo-rules-recommendations-and-common-mistakes"
    },
    "card": {
      "label": "WB 卖家中心 · 创建商品卡",
      "url": "https://seller.wildberries.ru/instructions/ru/ru/material/how-to-create-card"
    }
  },
  "export": {
    "size": [
      1800,
      2400
    ],
    "format": "JPEG",
    "jpeg_quality": 91,
    "level": "internal"
  },
  "rules": [
    {
      "id": "wb-formats",
      "scope": "gallery",
      "key": "formats",
      "value": [
        "JPEG",
        "PNG",
        "WEBP"
      ],
      "level": "required",
      "status": "verified",
      "source": "photo",
      "confidence": "high",
      "verified_at": "2026-11-26",
      "effective_at": null,
      "note": "图库接受的三种格式。"
    },
    {
      "id": "wb-size",
      "scope": "gallery",
      "key": "max_bytes",
      "value": 10000000,
      "level": "required",
      "status": "verified",
      "source": "photo",
      "confidence": "high",
      "verified_at": "2026-11-26",
      "effective_at": null,
      "note": "10 MB；校验器采用十进制。"
    },
    {
      "id": "wb-count",
      "scope": "gallery",
      "key": "max_count",
      "value": 30,
      "level": "required",
      "status": "verified",
      "source": "photo",
      "confidence": "high",
      "verified_at": "2026-11-26",
      "effective_at": null,
      "note": "同一商品卡图库共用张数。"
    },
    {
      "id": "wb-quality",
      "scope": "gallery",
      "key": "min_encoding_quality",
      "value": 65,
      "level": "required",
      "status": "verified",
      "source": "card",
      "confidence": "high",
      "verified_at": "2026-11-26",
      "effective_at": null,
      "note": "检查本次 JPEG 编码器设置。"
    },
    {
      "id": "wb-min-a",
      "scope": "gallery",
      "key": "min_size",
      "value": [
        700,
        900
      ],
      "level": "required",
      "status": "conflict",
      "source": "photo",
      "confidence": "mixed",
      "verified_at": "2026-11-26",
      "effective_at": null,
      "note": "照片规范写 700×900；建卡页写 700×933。"
    },
    {
      "id": "wb-min-b",
      "scope": "gallery",
      "key": "min_size",
      "value": [
        700,
        933
      ],
      "level": "required",
      "status": "conflict",
      "source": "card",
      "confidence": "mixed",
      "verified_at": "2026-11-26",
      "effective_at": null,
      "note": "按较严尺寸制作，保留冲突供发布前复核。"
    },
    {
      "id": "wb-scope",
      "scope": "gallery",
      "key": "category_exceptions",
      "value": null,
      "level": "candidate",
      "status": "pending",
      "source": "notes",
      "confidence": "unconfirmed",
      "verified_at": null,
      "effective_at": null,
      "note": "玩具类目例外、入口补充要求待核。"
    }
  ],
  "export_profiles": {
    "series": {
      "size": [
        1200,
        1600
      ]
    }
  }
}
```
