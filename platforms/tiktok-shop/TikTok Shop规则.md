# TikTok Shop · 规则与导出

适用站点 **US**，入口为商品卡图库。制作尺寸与压缩品质为工作室输出参数。每条规则按 source 字段回溯来源，来源未公开生效日时记录为 null。

仅限 US 商品卡。首图纯白、真实商品与图库图形限制来自美国站政策。

## 首版核验摘要 · 2026-11-26

- 美国站政策给出正方形图库、每张至少 600 × 600、最多 9 张。工作室导出 800 × 800。
- 首图需用实物正面、纯白背景；整组要求准确实拍，核对覆盖在商品或背景上的后加文字、图形、水印及边框。

后续修改以下方配置块为准，规则有变动时同步更新本页摘要。

- notes · [[电商作图超级skill（平台规格）]]
- policy · [TikTok Shop US · Product Listing Policy](https://seller-us.tiktok.com/university/essay?knowledge_id=3196690250417921)



## 可编辑配置

编辑下方 JSON 后，新建任务即可采用新版；既有任务保留快照。

```json
{
  "id": "tiktok-shop",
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
      "label": "TikTok Shop US · Product Listing Policy",
      "url": "https://seller-us.tiktok.com/university/essay?knowledge_id=3196690250417921"
    }
  },
  "export": {
    "size": [
      800,
      800
    ],
    "format": "JPEG",
    "jpeg_quality": 91,
    "level": "internal"
  },
  "rules": [
    {
      "id": "tiktok-shop-v1",
      "scope": "gallery",
      "key": "min_size",
      "value": [
        600,
        600
      ],
      "level": "required",
      "status": "verified",
      "source": "policy",
      "confidence": "high",
      "verified_at": "2026-11-26",
      "effective_at": null,
      "note": "图库每张至少 600×600。"
    },
    {
      "id": "tiktok-shop-v2",
      "scope": "gallery",
      "key": "max_count",
      "value": 9,
      "level": "required",
      "status": "verified",
      "source": "policy",
      "confidence": "high",
      "verified_at": "2026-11-26",
      "effective_at": null,
      "note": "图库上限九张。"
    },
    {
      "id": "tiktok-shop-v3",
      "scope": "gallery",
      "key": "aspect_ratio",
      "value": [
        1,
        1
      ],
      "level": "required",
      "status": "verified",
      "source": "policy",
      "confidence": "high",
      "verified_at": "2026-11-26",
      "effective_at": null,
      "note": "图库图像采用正方形。"
    },
    {
      "id": "tiktok-shop-v4",
      "scope": "hero",
      "key": "visual",
      "value": true,
      "level": "required",
      "status": "verified",
      "source": "policy",
      "confidence": "high",
      "verified_at": "2026-11-26",
      "effective_at": null,
      "note": "首图使用商品实物正面照片并核对白底。"
    },
    {
      "id": "tiktok-shop-v5",
      "scope": "gallery",
      "key": "visual",
      "value": true,
      "level": "required",
      "status": "verified",
      "source": "policy",
      "confidence": "high",
      "verified_at": "2026-11-26",
      "effective_at": null,
      "note": "实物彩照准确反映交付物，画面无后加文字、图形、标志、水印或边框，没有重复角度；核对实际素材来源。"
    },
    {
      "id": "tiktok-shop-p1",
      "scope": "gallery",
      "key": "max_bytes",
      "value": 10000000,
      "level": "candidate",
      "status": "pending",
      "source": "notes",
      "confidence": "unconfirmed",
      "verified_at": null,
      "effective_at": null,
      "note": "原稿文件上限待核。"
    },
    {
      "id": "tiktok-shop-p2",
      "scope": "gallery",
      "key": "formats",
      "value": [
        "JPEG",
        "PNG"
      ],
      "level": "candidate",
      "status": "pending",
      "source": "notes",
      "confidence": "unconfirmed",
      "verified_at": null,
      "effective_at": null,
      "note": "原稿列出的格式。"
    }
  ]
}
```
