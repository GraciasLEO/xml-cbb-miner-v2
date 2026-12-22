# XML-CBB 2.1 原型源码与生成样张索引

返回项目主页：[README.md](../README.md)

## 1. 核心原型源码

- [xml_cbb_miner_v2.py](xml_cbb_miner_v2.py)：V2.1 控制流 AST 增强版原型（纯 Python 3.12 标准库，内置含 `Sequence` / `for` / `retry` / `if` / `else` 与噪音打印步的 4 份仿真复杂 XML 脚本）。

## 2. 自动生成的 4 份嵌套控制流 CBB XML 样张

- [CBB_HV_Precharge_With_CondMainRelay.xml](generated_cbbs/CBB_HV_Precharge_With_CondMainRelay.xml)：4/4 跨线通用高压预充 + `<if>/<else>` 欠压急停切主接触器 CBB（6 步，自动提炼 5 个 `<inputArgs>` + 1 个下游依赖 `<OutputArgs>`）。
- [CBB_HV_SafeOff_RetryDischarge60V.xml](generated_cbbs/CBB_HV_SafeOff_RetryDischarge60V.xml)：4/4 跨线通用软卸载 + 泄放 + `<retry>` 残压 `<60V` 轮询退机 CBB（3 步，自动跳过噪音日志步、参数化 `maxCount/delayMs` 并锁死 `60V` 安全红线）。
- [CBB_DFT_ForLoop_PinPullUp_Check.xml](generated_cbbs/CBB_DFT_ForLoop_PinPullUp_Check.xml)：3/4 跨线通用 `<for>` 嵌套 `<if>` 多路低压信号端子上拉巡检 CBB（3 步，自动参数化 `TotalPinCount` 与阈值，零误抽循环局部变量）。
- [CBB_UDS_Retry_SessionAndSwVerify.xml](generated_cbbs/CBB_UDS_Retry_SessionAndSwVerify.xml)：2/4 通用 `<retry>` UDS 扩展会话握手与固件版本核验 CBB（2 步，自动过滤调试日志步）。
- [mining_summary.json](generated_cbbs/mining_summary.json)：V2.1 脱壳压缩率、挖掘耗时与各候选簇统计报告。
