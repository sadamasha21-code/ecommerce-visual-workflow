# HS／Wildberries ТН ВЭД 归类

## 判断顺序

1. 从原始图、可读标签和同 SKU 资料识别商品是什么、主要用途、可见结构及成套情况。只针对会改变编码的属性判断材质、成分或使用方式。金属色和宣传图仅供查找。能辨认商品、且未知属性不影响适用税目时直接推进。
2. 主动查适用的现行官方分类目录与注释，先确定 6 位 HS 子目，再对照 ТН ВЭД ЕАЭС 细分到可支持的 10 位编码。结合用途、结构和同 SKU 资料排除不符的候选。同 SKU 报关、证书或符合性声明可作为依据，遇到类目、商品身份或文件冲突时先核对。
3. 用俄文品类词核对对应的 WB 商品类目（предмет）。有可用的后台资料或已配置的只读 Content API 时，核验该类目能否选择建议的 10 位编码。官方接口为 `GET /content/v2/object/all` 和 `GET /content/v2/directory/tnved?subjectID=<ID>&locale=ru`。用对应市场的生产路径和已有 Content 授权。公开同类商品、全站词典或一般 API 文档可为检索线索。平台可选性以对应类目下拉或该 `subjectID` 的官方返回为准。[WB Content API](https://dev.wildberries.cn/docs/openapi/item-management)
4. 有足够商品归类依据时直接给出建议编码和理由。无法读取后台时标注“WB 可选状态未核验”，图片与文案照常完成。6 位已确定而末位因关键事实不能选择时，给出已确定的 6 位子目和原因，避免补零当成 10 位。如果不同材质、用途或套装属性确实会导向不同编码，且经过核对仍无法合理选择，只询问那项决定信息。后台截图仅在用户明确要求核验后台可选性且没有已授权的查询方式时需要补充。

## 聊天交付

- 给出独立可复制的 HS 6 位子目和能确定的 ТН ВЭД 10 位码，保持开头的零。在 WB 已核验时可突出直接可选的 10 位码。
- 给出归类依据、WB 俄文类目（可得时附 `subjectID`）、权威出处和实际核验范围。推定的商品属性标明推定依据，涉及多个可信选项时注明决定差异的条件。
- 仅进行只读检索和分类建议。分类条目、WB 类目 ID、ОКПД 2 或条形码各有独立用途。[WB 商品卡说明](https://seller.wildberries.ru/instructions/ru/ru/material/how-to-create-card) · [WB 10 位编码说明](https://seller.wildberries.ru/instructions/ru/ru/material/how-to-sell-cim-labeled-items)
