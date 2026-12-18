# Amazon · 规则与导出

适用站点 **US**，入口为商品卡图库。制作尺寸与压缩品质为工作室输出参数。每条规则按 source 字段回溯来源，来源未公开生效日时记录为 null。

已核最长边范围。85% 的量测口径、类目例外、张数和上传体积应在目标类目后台复核。

## 首版核验摘要 · 2026-11-26

- 已对照美国站公开说明，图库至少 1 张，图像长边 500–10000 px。此预设导出 1600 × 1600。
- 首图用干净白底实拍。商品占幅、类目例外、上传大小等保留来源，发布前在类目入口确认。

后续修改以下方配置块为准，规则有变动时同步更新本页摘要。

- notes · [[电商作图超级skill（平台规格）]]
- seller · [Amazon · 商品摄影与图片要求](https://sell.amazon.com/blog/product-photos?mons_sel_locale=en_US)



## 可编辑配置

编辑下方 JSON 后，新建任务即可采用新版；既有任务保留快照。

```json
{
  "id": "amazon",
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
    "seller": {
      "label": "Amazon · 商品摄影与图片要求",
      "url": "https://sell.amazon.com/blog/product-photos?mons_sel_locale=en_US"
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
      "id": "amazon-v1",
      "scope": "gallery",
      "key": "min_long_edge",
      "value": 500,
      "level": "required",
      "status": "verified",
      "source": "seller",
      "confidence": "high",
      "verified_at": "2026-11-26",
      "effective_at": null,
      "note": "长边下限 500 px。"
    },
    {
      "id": "amazon-v2",
      "scope": "gallery",
      "key": "max_long_edge",
      "value": 10000,
      "level": "required",
      "status": "verified",
      "source": "seller",
      "confidence": "high",
      "verified_at": "2026-11-26",
      "effective_at": null,
      "note": "长边上限 10000 px。"
    },
    {
      "id": "amazon-v3",
      "scope": "gallery",
      "key": "min_count",
      "value": 1,
      "level": "required",
      "status": "verified",
      "source": "seller",
      "confidence": "high",
      "verified_at": "2026-11-26",
      "effective_at": null,
      "note": "商品至少一张图片。"
    },
    {
      "id": "amazon-p1",
      "scope": "gallery",
      "key": "max_bytes",
      "value": 10000000,
      "level": "candidate",
      "status": "pending",
      "source": "notes",
      "confidence": "unconfirmed",
      "verified_at": null,
      "effective_at": null,
      "note": "原稿中的体积上限需核对上传入口。"
    },
    {
      "id": "amazon-p2",
      "scope": "gallery",
      "key": "max_count",
      "value": 9,
      "level": "candidate",
      "status": "pending",
      "source": "notes",
      "confidence": "unconfirmed",
      "verified_at": null,
      "effective_at": null,
      "note": "原稿张数不作通用硬上限。"
    },
    {
      "id": "amazon-p3",
      "scope": "hero",
      "key": "occupancy",
      "value": "85%",
      "level": "candidate",
      "status": "pending",
      "source": "notes",
      "confidence": "unconfirmed",
      "verified_at": null,
      "effective_at": null,
      "note": "原稿的量测方法及类目适用范围需核实。"
    },
    {
      "id": "amazon-p4",
      "scope": "gallery",
      "key": "formats",
      "value": [
        "JPEG",
        "PNG",
        "TIFF",
        "GIF"
      ],
      "level": "candidate",
      "status": "pending",
      "source": "notes",
      "confidence": "unconfirmed",
      "verified_at": null,
      "effective_at": null,
      "note": "原稿格式清单待对照类目入口。"
    }
  ]
}
```
