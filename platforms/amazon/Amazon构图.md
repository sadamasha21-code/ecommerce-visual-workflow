# Amazon · 构图与图序

让买家在纯白主图中准确辨认随货商品，再用辅图解决细节疑问。

**首图**　用干净的实物图，紧凑居中，保留全轮廓。

**下一张解决的问题**　核对材质外观与部件关系。

**详情页**　图库与 A+ 页面按各自入口设计；上架前核对具体类目的主图例外。



## 可编辑配置

编辑下方 JSON 后，新建任务即可采用新版；既有任务保留快照。

```json
{
  "id": "amazon",
  "version": "0.1.0",
  "evidence": "依据所给笔记拟定的设计默认；待店铺素材或实验数据校正",
  "gallery_sequence": [
    "hero",
    "detail",
    "feature",
    "scene"
  ],
  "default_roles": [
    "hero",
    "detail"
  ],
  "roles": {
    "hero": {
      "capability": "source_framing",
      "goal": "识别单个可售 SKU 的完整轮廓",
      "layout": "用干净的实物图，紧凑居中，保留全轮廓。",
      "background": "优先使用已在纯白背景上拍摄的源图，边缘曝光自然。",
      "text": "主图不加图层文案、角标、边框或水印。"
    },
    "detail": {
      "capability": "source_detail",
      "goal": "核对材质外观与部件关系",
      "layout": "只展示原图能支撑的局部，优先接口、接缝或可见工艺。",
      "background": "色温稳定，阴影保留层次。",
      "text": "主图不加图层文案、角标、边框或水印。"
    }
  },
  "detail_page": "图库与 A+ 页面按各自入口设计；上架前核对具体类目的主图例外。"
}
```
