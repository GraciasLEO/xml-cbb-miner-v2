# XML-CBB 2.1 / 2.2 原型源码与交付范例索引

返回项目主页：[README.md](../README.md) ｜ 内部模型升级提示词：[prompts/internal_llm_upgrade_prompt.md](../prompts/internal_llm_upgrade_prompt.md)

## 1. V2.2 模糊聚类、红线校验与交互式 HTML 交付范例（推荐先看）

- [xml_cbb_miner_v22_fuzzy_html.py](xml_cbb_miner_v22_fuzzy_html.py)：纯 Python 3.12 标准库实现，演示 Step 2 LCS 近似家族模糊聚类、Step 3 三条防过度泛化红线自动校验（含反面假复用拦截演示）、以及 Step 3/4 离线交互式 HTML 生成。
- [outputs/step3_cbb_review.html](outputs/step3_cbb_review.html)：Step 3 候选 CBB 零后端交互式审核页（绿/黄 Diff 步骤流、3 条红线徽章、复选框与备注编辑、纯前端 JS 一键导出 `approved_cbbs.json`）。
- [outputs/sample_approved_cbbs.json](outputs/sample_approved_cbbs.json)：Step 3 审核通过后传给 Step 4 ATE MCP 的标准 JSON 决策清单样张。
- [outputs/step4_delivery_report.html](outputs/step4_delivery_report.html)：Step 4 模拟调用 ATE MCP 生成脚本 + 静态检查工具 100% PASS 闭环后的最终 HTML 交付说明书。

## 2. V2.1 嵌套控制流 AST 挖掘与原生 DOM 回填原型

- [xml_cbb_miner_v2.py](xml_cbb_miner_v2.py)：V2.1 控制流 AST 原型（内置含 `Sequence` / `for` / `retry` / `if` / `else` 与噪音打印步的 4 份仿真复杂 XML 脚本）。
- [generated_cbbs/CBB_HV_Precharge_With_CondMainRelay.xml](generated_cbbs/CBB_HV_Precharge_With_CondMainRelay.xml)：带 `<if>/<else>` 欠压急停的高压预充 CBB 样张。
- [generated_cbbs/CBB_HV_SafeOff_RetryDischarge60V.xml](generated_cbbs/CBB_HV_SafeOff_RetryDischarge60V.xml)：带 `<retry>` 残压 `<60V` 轮询退机 CBB 样张。
- [generated_cbbs/CBB_DFT_ForLoop_PinPullUp_Check.xml](generated_cbbs/CBB_DFT_ForLoop_PinPullUp_Check.xml)：带 `<for>` 嵌套 `<if>` 的多路低压端子巡检 CBB 样张。
- [generated_cbbs/CBB_UDS_Retry_SessionAndSwVerify.xml](generated_cbbs/CBB_UDS_Retry_SessionAndSwVerify.xml)：带 `<retry>` 容错的 UDS 握手与固件核验 CBB 样张。
- [generated_cbbs/mining_summary.json](generated_cbbs/mining_summary.json)：脱壳压缩率与挖掘耗时汇总。
