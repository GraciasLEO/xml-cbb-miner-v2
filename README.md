# XML 脚本 CBB 智能挖掘、自动打分与参数化生成 2.3（控制流 AST + 模糊聚类 + S/A/B/C 评分闭环）

面向复杂嵌套控制流 XML 自动化测试脚本的 **公共基础模块（CBB, Common Building Block）** 智能挖掘、100 分制质量价值评分、分支泛化审核与 MCP 自动化交付参考架构及纯 Python 3.12 标准库范例。

- 一键下载最新完整离线包：[xml-cbb-miner-v2.3-bundle.zip](xml-cbb-miner-v2.3-bundle.zip)
- **完整工程技术陈述（路线演进、瓶颈剖析与演进方法论）**：[docs/cbb-methodology-and-roadmap.md](docs/cbb-methodology-and-roadmap.md)
- **提示词合集（可直接投喂本地开发/Agent 模型）**：
  - V2.2 模糊聚类 + 防过度泛化红线 + HTML 审核闭环提示词：[prompts/internal_llm_upgrade_prompt.md](prompts/internal_llm_upgrade_prompt.md)
  - **V2.3 CBB 综合质量评分引擎（Gate 0 + 70 分确定性 + 30 分 Rubric）升级提示词**：[prompts/cbb_scoring_upgrade_prompt.md](prompts/cbb_scoring_upgrade_prompt.md)
- **V2.3 自动评分与 S/A/B/C 分级排序 HTML 审核范例**：[code/xml_cbb_miner_v23_scoring_html.py](code/xml_cbb_miner_v23_scoring_html.py)
  - 带总分圆盘、5 维得分进度条与 C/REJECT 折叠抽屉的离线审核页：[code/outputs/step3_cbb_review_v23_scored.html](code/outputs/step3_cbb_review_v23_scored.html)
  - 评分结构化汇总 JSON（含 55 分标杆择优分）：[code/outputs/cbb_scoring_summary.json](code/outputs/cbb_scoring_summary.json)
- **V2.2 模糊聚类 + 3 条红线 + 交互式 HTML 完整范例**：[code/xml_cbb_miner_v22_fuzzy_html.py](code/xml_cbb_miner_v22_fuzzy_html.py)
  - 生成的 Step 3 离线交互审核页（绿/黄 Diff 流程、勾选备注与一键导出 JSON）：[code/outputs/step3_cbb_review.html](code/outputs/step3_cbb_review.html)
  - 生成的 Step 4 MCP + 静态质检交付说明书：[code/outputs/step4_delivery_report.html](code/outputs/step4_delivery_report.html)
- **V2.1 控制流 AST 挖掘与原生 DOM 回填原型**：[code/xml_cbb_miner_v2.py](code/xml_cbb_miner_v2.py)（[代码与样张索引](code/index.md)）
- 表格可复制底稿：[assets/01-XML-CBB-2.0方案-表格文字底稿.md](assets/01-XML-CBB-2.0方案-表格文字底稿.md)（[图示资源索引](assets/index.md)）

## 1. 为什么纯提示词（Skill）直喂原始 XML 方案容易“慢、漏、质量低”

典型 ATE 自动化测试脚本采用复杂的嵌套 XML 结构：顶层为 `<testUnit name="xxx">`，包含大小写敏感的 `<inputArgs>` 与 `<OutputArgs/>`，主体由大量 `<testStep testStepID="..." testStepName="..." testStepEnName="..." cmdClassName="..." cabinetshare="..." syncwaittimeout="..." validate="..." primary="..." riskyitem="...">` 节点以及 `<Sequence>`、`<for>`、`<retry>`、`<if>`/`<else>` 控制流容器组成。

直接将整份原始 XML 与提示词规则喂给本地部署的小/中参数模型时，通常会遇到四个瓶颈：

- **噪音 Token 占比极高**：每个 `<testStep>` 上挂载了大量运行时元数据属性（`testStepID`、中英文展示名 `testStepName`、`syncwaittimeout` 等），噪音占比超过 80%，导致推理极慢且长上下文尾部漏检严重。
- **命名与包装壳差异导致漏识别**：同一套底层 `cmdClassName` 动作在不同产品线中常有不同的步骤命名，或有的脚本外层套了 `<Sequence>`、有的未套，或在中间夹杂 `CmdLogPrint` 调试步，纯文本比对极易断开。
- **控制流与变量作用域易被切碎**：线性切片容易破坏 `<for>` / `<retry>` / `<if-else>` 结构，误将 `<for var="ch">` 局部循环变量抽成外部入参，或遗漏下游引用的出参导致数据流断裂。
- **大模型直接生成 XML 幻觉高发**：模型手写复杂 XML 极易拼错标签大小写（如误改 `<OutputArgs/>`）或丢失 `cabinetshare` / `riskyitem` / `validate` 属性，导致生成的模块无法直接导入平台运行。

## 2. 2.1 混合架构：确定性控制流 AST 引擎 + 轻量模型语义标注 + 原生 DOM 回填

核心设计准则：**凡是能用确定性 XML DOM 解析与图/树算法完成的任务，全部交由确定性代码执行；本地模型严禁通读冗长原始 XML，更严禁直接生成 XML，只负责对极简短骨架做小体积 JSON 语义命名与审核。**

![XML脚本CBB智能挖掘与生成2.1四阶段架构图](assets/01-XML-CBB-2.0四阶段混合架构图.svg)

### 2.1 四阶段流水线拆解

1. **Stage 1：控制流 AST 递归解析与透明脱壳**（Python `ElementTree`）
   - 原生解析 `<Sequence>`、`<for>`、`<retry>`、`<if>`、`<else>` 多层嵌套结构，透明展开无语义的 `<Sequence>` 包装壳，并按 `NOISE_CMD_WHITELIST` 自动跳过 `CmdLogPrint` 等纯打印日志噪音步。
   - 忽略 `testStepID`、`testStepName`、`testStepEnName`、`syncwaittimeout` 等噪音属性，自底向上生成整棵控制子树的 Merkle 结构指纹（将 `<if condition="${v} >= 390">` 归一化为 `${VAR}>=<NUM>`）。
2. **Stage 2：控制流树结构挖掘与贪心非重叠覆盖**（毫秒级穷举）
   - 允许一整棵 `<for>`、`<retry>` 或 `<if-else>` 嵌套子树作为原子节点参与频繁挖掘，天然保证 100% 不切碎任何控制流块。
   - 引入两项工程约束：同一原子 CBB 内强制保持 `riskyitem` 风险域一致（防止非高压前序工序与高压加载序列硬粘连）；采用贪心非重叠 AST 区间占位（按 `(覆盖文件数 - 1) × 原子步数` 降序），消除相邻块粘连重叠。
3. **Stage 3：递归作用域差分 / Def-Use 数据流解算 + 本地轻量模型极简 JSON 审核**
   - **局部循环作用域保护**：递归跟踪 `<for var="...">` 声明的循环迭代变量（如 `${pin_idx}`、`${ch}`、`${io_id}`），零误抽为外部 `<inputArg>`。
   - **控制流属性与阈值自动参数化**：跨脚本对比 `stepParams` 以及 `retry` 的 `maxCount/delayMs`、`for` 的 `to`、`if` 的条件比较阈值——一致锁死为常量（如安全残压 `60V`），差异项自动提炼为 `<inputArgs>` 并附历史实测样本；扫描块后下游所有嵌套引用自动提升为 `<OutputArgs>`。
   - **轻量模型语义介入**：仅将压缩后的极简 AST 骨架与差异参数表（411～880 字符）送往本地模型，只输出几十字节 JSON 完成模块合理性判定、规范英文命名、入出参可读命名与泛化步骤名。
4. **Stage 4：原始嵌套 XML DOM 树递归深拷贝回填 + 检查工具联动复用**
   - 递归深拷贝真实合法的嵌套 XML 节点树，同步参数化步骤实参、`for/retry` 控制属性和 `if` 条件表达式中的变量名，自动剔除噪音日志子节点，100% 保留 `cabinetshare`、`syncwaittimeout`、`validate`、`primary`、`riskyitem` 及 `<OutputArgs>` 大小写，导出可直接导入平台运行的标准 CBB XML。

### 2.2 本机实测原型验证（4 份复杂控制流 XML 压力测试）

纯 Python 3.12 标准库原型 [code/xml_cbb_miner_v2.py](code/xml_cbb_miner_v2.py) 内置 4 份仿真复杂控制流 XML 脚本（覆盖 400V OBC、800V OBC、100kW 储能 PCS 与 750V 直流电源，混合 `<Sequence>` 套壳与裸放、`CmdLogPrint` 噪音步插入、不同循环变量名与重试阈值），实测结果如下：

![1.0纯Skill方案与2.1控制流AST混合架构核心维度对照卡](assets/02-新旧方案核心指标与分工对照卡.svg)

- **脱壳压缩与挖掘耗时**：4 份复杂控制流 XML 共 `22,261` 字符 → 核心 AST 结构指纹 `2,649` 字符（噪音压缩 88.1%）；全库穿透 `<Sequence>` 并跳过日志步，仅耗时 `~3 ms` 即 100% 召回全部 4 个零重叠跨线标准 CBB。
- **极低送模体积**：4 个候选簇送往本地模型的 Payload 仅 `411～880` 字符（相比整库原始 XML 缩减 96.0%～98.2%）。
- **4 份实测自动生成的嵌套控制流 CBB 样张**（全部通过二次 XML 解析校验）：
  1. [CBB_HV_Precharge_With_CondMainRelay.xml](code/generated_cbbs/CBB_HV_Precharge_With_CondMainRelay.xml)（4/4 跨线通用，6 步，完整保留 `<if>/<else>` 欠压急停分支，自动提炼 5 个入参含 `BusReadyMinVolt_V` 条件阈值 + 1 个下游依赖 `<OutputArgs>` `MeasuredBusVolt_V`）。
  2. [CBB_HV_SafeOff_RetryDischarge60V.xml](code/generated_cbbs/CBB_HV_SafeOff_RetryDischarge60V.xml)（4/4 跨线通用，3 步，自动跳过调试日志步，参数化 `<retry maxCount/delayMs>`，锁死安全残压红线 `60V`）。
  3. [CBB_DFT_ForLoop_PinPullUp_Check.xml](code/generated_cbbs/CBB_DFT_ForLoop_PinPullUp_Check.xml)（3/4 跨线通用，3 步，完整保留 `<for>` 嵌套 `<if>`，精准参数化 `TotalPinCount` 与 `PullUpMinVolt_V`，且零误抽循环局部变量 `${pin_idx}`）。
  4. [CBB_UDS_Retry_SessionAndSwVerify.xml](code/generated_cbbs/CBB_UDS_Retry_SessionAndSwVerify.xml)（2/4 通用，2 步，自动过滤调试日志步，参数化 `<retry>` 次数延时与固件前缀）。

### 2.3 本地运行方式

```bash
# 运行 V2.1：验证嵌套控制流 (Sequence/for/retry/if-else) AST 挖掘与原生 DOM 回填
python code/xml_cbb_miner_v2.py

# 运行 V2.2：验证 LCS 近似家族模糊聚类 + 3 条防过度泛化红线 + Step 3/4 交互式 HTML 范例生成
python code/xml_cbb_miner_v22_fuzzy_html.py

# 运行 V2.3：验证 Gate 0 硬门禁 + 70 分确定性 + 30 分 Rubric 自动评分与 S/A/B/C 分级排序 HTML
python code/xml_cbb_miner_v23_scoring_html.py
```

无需任何第三方依赖，Python 3.10+ 标准库即可直接复现。运行完 V2.2 后，直接双击 `code/outputs/step3_cbb_review.html` 即可在浏览器体验绿/黄 Diff 流程图、红线校验徽章与一键导出 `approved_cbbs.json`。

---

## 3. 2.1 极简 JSON Skill 提示词模板（适配本地小参数模型）

该模板将模型职责严格收敛为“读短骨架 + 吐小段 JSON”，避免模型接触长 XML 标签和手工拼接 XML：

```text
你是电力电子自动化测试（ATE）CBB 架构评审助手。
你将收到一段已经过静态解析提取的【高频测试步骤 AST 短骨架】与【跨脚本差异参数表】。
严禁输出任何 XML 代码或长篇解释，请严格仅输出合法 JSON，完成以下 4 项判断：

1. is_valid_cbb (布尔值)：判断该步骤序列是否构成一个完整、可独立复用的硬件测试业务单元（若明显割裂了成对的上电/下电或加锁/解锁逻辑，请填 false）。
2. cbb_name (字符串)：按 `CBB_<业务域>_<核心动作>` 规范给出简明英文名称（例如 `CBB_HV_Precharge_MainRelay`）。
3. rename_inputs / rename_outputs (字典)：将机械生成的 `In_N3_VoltageV` 等占位名，重命名为清晰、带物理单位的工程变量名（例如 `TargetBusVolt_V`）。
4. generic_step_names (列表)：按顺序为每个步骤生成去掉具体电压/功率/机型数字的通用中文展示名（例如将“设置400V直流母线预充源”泛化为“设置直流母线预充源”）。

输出 JSON 严格格式：
{
  "is_valid_cbb": true,
  "cbb_name": "CBB_...",
  "business_desc": "一句话业务说明",
  "rename_inputs": {"原占位名": "新工程变量名"},
  "rename_outputs": {"原出参名": "新出参名"},
  "generic_step_names": ["通用步骤名1", "通用步骤名2"]
}
```

---

## 4. 工程落地 3 项进阶扩展建议

1. **可配置噪音指令跳过白名单**：在 Stage 1 中维护 `NOISE_CMD_WHITELIST`（日志打印、空延时、备注步），实现抗中间插入干扰的高召回挖掘。
2. **条件跳转闭环校验（Jump Closure）**：若平台 XML 支持步骤级失败跳转属性（如 `onFailJumpTo`），在 Stage 2 增加闭环约束——块内任意跳转目标必须落在同一 CBB 内部，避免切出悬空跳转。
3. **离线定标 + 静态检查工具联动推广**：先离线扫描存量脚本库，人工审核定标 Top 20～40 个高频高质量标准 CBB 并入库其 AST 指纹；随后集成至脚本静态检查工具中，在新脚本提交评审时自动扫描并推送现成标准 CBB 一键替换，形成自然高效的复用闭环。
