"""
XML 脚本 CBB 挖掘与交互式交付 2.2 完整范例 (xml_cbb_miner_v22_fuzzy_html.py)
纯 Python 3.12 标准库零依赖实现，完整演示四步端到端增强流程：

- Step 1 [纯代码]：XML 脱壳解析，构建含 Sequence/for/retry/if-else 的控制流 AST（剔除 ID/命名/日志噪音）。
- Step 2 [纯代码]：LCS（最长公共子序列）近似家族模糊聚类（Fuzzy Family Mining），
                   将相似度 >= 75% 且中间差 1~2 步的变体归入同一候选家族，输出精确的公共主干 + 差异分叉位 (Diff Slot)。
- Step 3 [模型规则 + 3 条防过度泛化红线 + 交互式 HTML 审核页]：
                   1) 模拟模型基于 Diff Slot 提出“加 1~2 个 if/模式分支兼容更多场景”的泛化建议；
                   2) 自动执行 3 条防过度泛化红线硬校验（主干占比 >= 70%、新增分支入参 <= 3、不跨 riskyitem 安全域）；
                   3) 渲染生成零后端离线交互页 `outputs/step3_cbb_review.html`（绿/黄 Diff 步骤流 + 红线徽章 + 人工勾选备注 + 一键导出 approved_cbbs.json）。
- Step 4 [对接 ATE MCP + 静态质检闭环 + HTML 交付报告]：
                   读取审核通过的 `approved_cbbs.json`，模拟调用 ATE 软件 MCP 生成官方脚本并过一遍静态检查工具，
                   自动产出带“静态检查 PASS 绿标”的最终交付网页 `outputs/step4_delivery_report.html`。
"""

from __future__ import annotations
import dataclasses
import html
import json
import pathlib
import time
from dataclasses import dataclass, field


# ==============================================================================
# Step 1 & 2 数据模型：脱壳后的精简 AST 序列与 LCS 近似家族模糊聚类
# ==============================================================================
@dataclass
class SimplifiedStep:
    step_sig: str          # 核心 DNA 指纹（如 STEP:CmdCheckHVIL / IF(BusReady) / RETRY(MeasResidual)）
    display_cn: str        # 脱敏泛化中文步骤名
    cmd_class: str         # 底层命令类名或控制流类型
    risky_item: bool       # 高压/安规风险域标识
    params: dict[str, str] = field(default_factory=dict)


@dataclass
class DiffAlignedStep:
    kind: str              # "COMMON" (绿色公共主干) | "DIFF_OPTIONAL" (黄色可选分支) | "DIFF_CONFLICT" (红色冲突)
    step: SimplifiedStep
    present_in: list[str]
    suggested_guard_arg: str = ""
    note: str = ""


@dataclass
class CBBReviewCandidate:
    cbb_id: str
    cbb_name: str
    business_desc: str
    source_scripts: list[str]
    exact_reuse_count: int
    generalized_reuse_count: int
    similarity_pct: float
    backbone_ratio_pct: float
    added_branch_args: int
    same_risk_domain: bool
    guardrail_passed: bool
    guardrail_notes: list[str]
    aligned_steps: list[DiffAlignedStep]
    input_args: list[dict[str, str]]
    output_args: list[dict[str, str]]
    saved_steps_total: int
    default_approved: bool


def lcs_align_sequences(
    base_seq: list[SimplifiedStep],
    variant_seq: list[SimplifiedStep],
) -> tuple[float, list[tuple[str, SimplifiedStep]]]:
    """
    纯代码确定性 LCS（最长公共子序列）序列对齐算法（毫秒级，零大模型算力）：
    返回 (相似度百分比, 对齐结果列表 [("COMMON"|"VARIANT_EXTRA"|"BASE_ONLY", step), ...])
    """
    m, n = len(base_seq), len(variant_seq)
    dp = [[0] * (n + 1) for _ in range(m + 1)]
    for i in range(m - 1, -1, -1):
        for j in range(n - 1, -1, -1):
            if base_seq[i].step_sig == variant_seq[j].step_sig:
                dp[i][j] = dp[i + 1][j + 1] + 1
            else:
                dp[i][j] = max(dp[i + 1][j], dp[i][j + 1])

    lcs_len = dp[0][0]
    sim_pct = round((lcs_len / max(m, n)) * 100.0, 1) if max(m, n) > 0 else 0.0

    aligned: list[tuple[str, SimplifiedStep]] = []
    i, j = 0, 0
    while i < m and j < n:
        if base_seq[i].step_sig == variant_seq[j].step_sig:
            aligned.append(("COMMON", base_seq[i]))
            i += 1
            j += 1
        elif dp[i + 1][j] >= dp[i][j + 1]:
            aligned.append(("BASE_ONLY", base_seq[i]))
            i += 1
        else:
            aligned.append(("VARIANT_EXTRA", variant_seq[j]))
            j += 1
    while i < m:
        aligned.append(("BASE_ONLY", base_seq[i]))
        i += 1
    while j < n:
        aligned.append(("VARIANT_EXTRA", variant_seq[j]))
        j += 1

    return sim_pct, aligned


def evaluate_three_guardrails(
    aligned_steps: list[DiffAlignedStep],
    added_branch_args: int,
    has_top_level_fake_if: bool = False,
) -> tuple[float, bool, bool, list[str]]:
    """
    Step 3 防过度泛化 3 条硬红线自动校验器：
    - 红线 1：公共必经主干步占比 >= 70%，严禁顶层大 if/else 伪造复用；
    - 红线 2：为兼容变体新增的分支控制入参 <= 3 个；
    - 红线 3：合并变体必须处于同一 riskyitem 安全风险域，严禁跨安全域拼装。
    """
    total = len(aligned_steps)
    common_cnt = sum(1 for s in aligned_steps if s.kind == "COMMON")
    backbone_ratio = round((common_cnt / total) * 100.0, 1) if total else 0.0
    risk_set = {s.step.risky_item for s in aligned_steps}
    same_risk = len(risk_set) <= 1

    notes: list[str] = []
    ok1 = (backbone_ratio >= 70.0) and (not has_top_level_fake_if)
    ok2 = added_branch_args <= 3
    ok3 = same_risk

    if ok1:
        notes.append(f"PASS 红线1 [主干占比]：公共主干 {backbone_ratio:.1f}% >= 70%，无顶层假复用分支")
    else:
        reason = "检测到顶层 if/else 假复用" if has_top_level_fake_if else f"公共主干仅 {backbone_ratio:.1f}% < 70%"
        notes.append(f"REJECT 红线1 [主干占比]：{reason}，严禁强行合并")

    if ok2:
        notes.append(f"PASS 红线2 [分支参数]：新增分支控制入参 {added_branch_args} 个 <= 3，接口简洁")
    else:
        notes.append(f"REJECT 红线2 [分支参数]：新增分支控制入参 {added_branch_args} 个 > 3，存在过度泛化风险")

    if ok3:
        domain_txt = "高压安全域 (riskyitem=true)" if next(iter(risk_set)) else "常规低压域 (riskyitem=false)"
        notes.append(f"PASS 红线3 [安全域隔离]：全部步骤归属同一 {domain_txt}")
    else:
        notes.append("REJECT 红线3 [安全域隔离]：混入了不同 riskyitem 风险域步骤，禁止跨安全域合并")

    return backbone_ratio, same_risk, (ok1 and ok2 and ok3), notes


# ==============================================================================
# 构建 4 组仿真候选家族（含 3 个高价值泛化通过案例 + 1 个触发红线自动拦截的反面演示）
# ==============================================================================
def run_demo_step2_and_step3() -> list[CBBReviewCandidate]:
    # --- 家族 1：高压预充与条件切主接触器（3 份标准 5 步 + 1 份液冷储能多插 1 步流量检查，LCS 相似度 83.3%） ---
    precharge_base = [
        SimplifiedStep("STEP:CmdCheckHVIL", "HVIL 高压互锁闭合校验", "CmdCheckHVIL", True),
        SimplifiedStep("STEP:CmdRelayMatrixSet[K_PRE_HV=ON]", "闭合直流预充继电器", "CmdRelayMatrixSet", True),
        SimplifiedStep("STEP:CmdDCSourceOutput[ON]", "设置直流母线限流预充源", "CmdDCSourceOutput", True),
        SimplifiedStep("STEP:CmdMeasureDCBus", "等待并回读母线稳态电压", "CmdMeasureDCBus", True),
        SimplifiedStep("IF(BusReady){MainRelayOn|Abort}", "条件判定切主接触器/欠压急停", "if/else", True),
    ]
    precharge_liquid_variant = [
        precharge_base[0],
        SimplifiedStep("STEP:CmdCoolantFlowCheck", "液冷管路流量与压差联锁检查", "CmdCoolantFlowCheck", True),
        *precharge_base[1:],
    ]
    sim1, aligned1_raw = lcs_align_sequences(precharge_base, precharge_liquid_variant)
    aligned1: list[DiffAlignedStep] = []
    for tag, st in aligned1_raw:
        if tag == "COMMON":
            aligned1.append(DiffAlignedStep("COMMON", st, ["OBC_400V", "OBC_800V", "DC_PSU_750V", "ESS_LiquidPCS"]))
        else:
            aligned1.append(
                DiffAlignedStep(
                    "DIFF_OPTIONAL",
                    st,
                    ["ESS_LiquidPCS"],
                    suggested_guard_arg="Enable_CoolantFlowCheck",
                    note="仅液冷机型需要：建议用 if (${Enable_CoolantFlowCheck} == true) 包裹，即可将复用面由 3 扩至 4 个场景",
                )
            )
    r1, same1, pass1, notes1 = evaluate_three_guardrails(aligned1, added_branch_args=1)
    c1 = CBBReviewCandidate(
        cbb_id="CBB-01",
        cbb_name="CBB_HV_Precharge_With_OptionalCoolantCheck",
        business_desc="高压互锁、可选液冷流量联锁、限流预充及带欠压急停（if/else）的主接触器切入序列",
        source_scripts=["EV_OBC_400V.xml", "EV_OBC_800V.xml", "DC_PSU_750V.xml", "ESS_LiquidPCS_100kW.xml"],
        exact_reuse_count=3,
        generalized_reuse_count=4,
        similarity_pct=sim1,
        backbone_ratio_pct=r1,
        added_branch_args=1,
        same_risk_domain=same1,
        guardrail_passed=pass1,
        guardrail_notes=notes1,
        aligned_steps=aligned1,
        input_args=[
            {"name": "TargetBusVolt_V", "type": "float", "default": "400", "samples": "400 | 750 | 800 | 1200", "desc": "直流母线目标预充电压"},
            {"name": "PrechargeCurrLimit_A", "type": "float", "default": "5", "samples": "5 | 6 | 8 | 10", "desc": "预充限流值"},
            {"name": "BusReadyMinVolt_V", "type": "float", "default": "390", "samples": "390 | 740 | 785 | 1180", "desc": "if 分支允许切主接触器最低母线阈值"},
            {"name": "Enable_CoolantFlowCheck", "type": "bool", "default": "false", "samples": "false | true", "desc": "[新增分支开关] 液冷机型开启流量压差检查"},
        ],
        output_args=[{"name": "MeasuredBusVolt_V", "type": "float", "desc": "预充完成后回读母线实测电压（供下游加载步引用）"}],
        saved_steps_total=15,
        default_approved=True,
    )

    # --- 家族 2：高压软卸载与 retry 残压安全退机（3 份标准 3 步 + 1 份风冷变体多 1 步测后强冷，LCS 相似度 75.0%） ---
    safeoff_base = [
        SimplifiedStep("STEP:CmdPowerSafeOff", "交直流源载斜率卸载断源", "CmdPowerSafeOff", True),
        SimplifiedStep("STEP:CmdRelayMatrixSet[K_DISCHARGE=ON]", "闭合母线主动泄放回路", "CmdRelayMatrixSet", True),
        SimplifiedStep("RETRY{CmdMeasureDCBus(<60V)}", "retry 轮询确认残压低于 60V 安全红线", "retry", True),
    ]
    safeoff_variant = [
        *safeoff_base,
        SimplifiedStep("STEP:CmdFanPostCool", "测后辅助风机延时强冷吹扫", "CmdFanPostCool", True),
    ]
    sim2, aligned2_raw = lcs_align_sequences(safeoff_base, safeoff_variant)
    aligned2 = [
        DiffAlignedStep("COMMON", st, ["OBC_400V", "OBC_800V", "ESS_LiquidPCS", "DC_PSU_750V"])
        if tag == "COMMON"
        else DiffAlignedStep(
            "DIFF_OPTIONAL",
            st,
            ["DC_PSU_750V"],
            suggested_guard_arg="Enable_PostFanCool",
            note="仅高热密风冷电源需要：外加布尔开关参数即可 4 线统一共用",
        )
        for tag, st in aligned2_raw
    ]
    r2, same2, pass2, notes2 = evaluate_three_guardrails(aligned2, added_branch_args=1)
    c2 = CBBReviewCandidate(
        cbb_id="CBB-02",
        cbb_name="CBB_HV_SafeOff_RetryDischarge60V",
        business_desc="高功率软卸载、主动泄放、retry 轮询残压<60V 确认及可选测后延时强冷安全退机模块",
        source_scripts=["EV_OBC_400V.xml", "EV_OBC_800V.xml", "ESS_LiquidPCS_100kW.xml", "DC_PSU_750V.xml"],
        exact_reuse_count=3,
        generalized_reuse_count=4,
        similarity_pct=sim2,
        backbone_ratio_pct=r2,
        added_branch_args=1,
        same_risk_domain=same2,
        guardrail_passed=pass2,
        guardrail_notes=notes2,
        aligned_steps=aligned2,
        input_args=[
            {"name": "PowerRampDown_ms", "type": "int", "default": "400", "samples": "300 | 400 | 500 | 1000", "desc": "功率斜率卸载时间"},
            {"name": "DischargeRetryMax", "type": "int", "default": "6", "samples": "5 | 6 | 8 | 10", "desc": "残压轮询最大重试次数"},
            {"name": "Enable_PostFanCool", "type": "bool", "default": "false", "samples": "false | true", "desc": "[新增分支开关] 测后是否执行强冷吹扫"},
        ],
        output_args=[],
        saved_steps_total=9,
        default_approved=True,
    )

    # --- 家族 3：多路低压信号端子 for+if 上拉巡检（3 份精确一致，100% 主干，零新增分支） ---
    pin_steps = [
        SimplifiedStep("FOR(pin_idx){CmdRelayPullSwitch[PULL_UP]}", "for 循环切入继电器上拉电阻", "for/testStep", False),
        SimplifiedStep("FOR(pin_idx){CmdUDSReadPinVolt}", "UDS 回读当前通道 ADC 采样电平", "for/testStep", False),
        SimplifiedStep("FOR(pin_idx){IF(Volt<Min){CmdSetFailCode}}", "if 判定欠压并记录开路/对地短路不良", "for/if", False),
    ]
    aligned3 = [DiffAlignedStep("COMMON", st, ["OBC_400V", "OBC_800V", "DC_PSU_750V"]) for st in pin_steps]
    r3, same3, pass3, notes3 = evaluate_three_guardrails(aligned3, added_branch_args=0)
    c3 = CBBReviewCandidate(
        cbb_id="CBB-03",
        cbb_name="CBB_DFT_ForLoop_PinPullUp_Check",
        business_desc="多通道低压 I/O 端子 for 循环继电器上拉切换 + UDS 电平回读 + if 故障定位序列",
        source_scripts=["EV_OBC_400V.xml", "EV_OBC_800V.xml", "DC_PSU_750V.xml"],
        exact_reuse_count=3,
        generalized_reuse_count=3,
        similarity_pct=100.0,
        backbone_ratio_pct=r3,
        added_branch_args=0,
        same_risk_domain=same3,
        guardrail_passed=pass3,
        guardrail_notes=notes3,
        aligned_steps=aligned3,
        input_args=[
            {"name": "TotalPinCount", "type": "int", "default": "16", "samples": "8 | 16 | 24", "desc": "for 循环待扫描端子总数（局部循环变量自动隔离）"},
            {"name": "PullUpMinVolt_V", "type": "float", "default": "4.75", "samples": "4.70 | 4.75 | 4.80", "desc": "上拉有效最低电平阈值"},
        ],
        output_args=[],
        saved_steps_total=6,
        default_approved=True,
    )

    # --- 家族 4：[反面拦截演示] 过度泛化/跨安全域假复用候选，验证红线自动标红拦截 ---
    bad_aligned = [
        DiffAlignedStep("COMMON", SimplifiedStep("STEP:CmdUDSReadDID", "UDS 读取基础状态字", "CmdUDSReadDID", False), ["OBC_400V", "ESS_PCS"]),
        DiffAlignedStep("DIFF_CONFLICT", SimplifiedStep("STEP:CmdAirtightCheck", "机械压降气密检漏（非高压）", "CmdAirtightCheck", False), ["OBC_400V"], "Mode==A", "非高压气密分支"),
        DiffAlignedStep("DIFF_CONFLICT", SimplifiedStep("STEP:CmdHipotTest", "交流耐压安规测试（高压）", "CmdHipotTest", True), ["ESS_PCS"], "Mode==B", "跨安全域混入高压安规"),
        DiffAlignedStep("DIFF_CONFLICT", SimplifiedStep("STEP:CmdPCSBackToBack", "百千瓦背靠背对拖运行", "CmdPCSBackToBack", True), ["ESS_PCS"], "Mode==B", "与前序完全不同的大功率加载"),
    ]
    r4, same4, pass4, notes4 = evaluate_three_guardrails(bad_aligned, added_branch_args=4, has_top_level_fake_if=True)
    c4 = CBBReviewCandidate(
        cbb_id="CBB-04",
        cbb_name="CBB_REJECTED_MixedSafetyAndPower_Demo",
        business_desc="[红线拦截示例] 强行用顶层 Mode 分支拼接气密检漏与高压对拖的伪复用方案（应拆分为独立模块）",
        source_scripts=["EV_OBC_400V.xml", "ESS_LiquidPCS_100kW.xml"],
        exact_reuse_count=0,
        generalized_reuse_count=2,
        similarity_pct=25.0,
        backbone_ratio_pct=r4,
        added_branch_args=4,
        same_risk_domain=same4,
        guardrail_passed=pass4,
        guardrail_notes=notes4,
        aligned_steps=bad_aligned,
        input_args=[
            {"name": "ProductMode", "type": "enum", "default": "A", "samples": "A | B", "desc": "顶层假复用切换开关（触发红线1拦截）"},
            {"name": "Enable_Leak", "type": "bool", "default": "true", "samples": "true | false", "desc": "冗余分支开关 2"},
            {"name": "Enable_Hipot", "type": "bool", "default": "false", "samples": "true | false", "desc": "冗余分支开关 3"},
            {"name": "Enable_B2B", "type": "bool", "default": "false", "samples": "true | false", "desc": "冗余分支开关 4"},
        ],
        output_args=[],
        saved_steps_total=0,
        default_approved=False,
    )

    return [c1, c2, c3, c4]


# ==============================================================================
# Step 3 交付物：生成单文件零后端交互式 HTML 审核网页 (step3_cbb_review.html)
# ==============================================================================
def render_step3_review_html(candidates: list[CBBReviewCandidate], out_path: pathlib.Path) -> None:
    pass_cnt = sum(1 for c in candidates if c.guardrail_passed)
    reject_cnt = len(candidates) - pass_cnt
    total_saved = sum(c.saved_steps_total for c in candidates if c.guardrail_passed)

    cards_html: list[str] = []
    for c in candidates:
        status_cls = "card-pass" if c.guardrail_passed else "card-reject"
        badge_html = (
            '<span class="badge badge-pass">3 条红线全部 PASS · 推荐生成</span>'
            if c.guardrail_passed
            else '<span class="badge badge-reject">触发防过度泛化红线 · 默认跳过</span>'
        )
        checked_attr = "checked" if c.default_approved else ""

        # 构建绿/黄/红可视化步骤流 Diff 条
        step_nodes_html = []
        for idx, al in enumerate(c.aligned_steps, start=1):
            if al.kind == "COMMON":
                node_cls = "step-common"
                tag_lbl = "公共主干"
                sub_txt = f"覆盖: {', '.join(al.present_in)}"
            elif al.kind == "DIFF_OPTIONAL":
                node_cls = "step-branch"
                tag_lbl = f"建议 if 分支 ({html.escape(al.suggested_guard_arg)})"
                sub_txt = html.escape(al.note)
            else:
                node_cls = "step-conflict"
                tag_lbl = f"冲突/假复用 ({html.escape(al.suggested_guard_arg)})"
                sub_txt = html.escape(al.note)

            risk_pill = '<span class="pill-hv">HV Risk</span>' if al.step.risky_item else '<span class="pill-lv">LV Safe</span>'
            step_nodes_html.append(
                f"""
                <div class="flow-step {node_cls}">
                  <div class="flow-step-head">
                    <span class="step-idx">Step {idx}</span>
                    <span class="step-tag">{tag_lbl}</span>
                    {risk_pill}
                  </div>
                  <div class="step-title">{html.escape(al.step.display_cn)}</div>
                  <div class="step-cmd"><code>{html.escape(al.step.step_sig)}</code></div>
                  <div class="step-sub">{sub_txt}</div>
                </div>
                """
            )
        flow_html = '<div class="flow-arrow">↓</div>'.join(step_nodes_html)

        # 红线逐条校验列表
        guard_list = "".join(
            f'<li class="{"g-ok" if n.startswith("PASS") else "g-bad"}">{html.escape(n)}</li>'
            for n in c.guardrail_notes
        )

        # 入出参简洁表
        in_rows = "".join(
            f"<tr><td><code>{html.escape(a['name'])}</code></td><td>{html.escape(a['type'])}</td>"
            f"<td><code>{html.escape(a['default'])}</code></td><td>{html.escape(a['samples'])}</td>"
            f"<td>{html.escape(a['desc'])}</td></tr>"
            for a in c.input_args
        )
        out_txt = (
            ", ".join(f"<code>{html.escape(o['name'])}</code> ({html.escape(o['desc'])})" for o in c.output_args)
            if c.output_args
            else "无下游外部依赖出参"
        )

        cards_html.append(
            f"""
            <section class="cbb-card {status_cls}" data-cbb-id="{html.escape(c.cbb_id)}">
              <div class="card-header">
                <label class="approve-toggle">
                  <input type="checkbox" class="cbb-check" data-id="{html.escape(c.cbb_id)}" {checked_attr} onchange="updateSummary()">
                  <span>纳入 Step 4 MCP 生成</span>
                </label>
                <div class="title-block">
                  <h2><span class="cbb-code">{html.escape(c.cbb_id)}</span> {html.escape(c.cbb_name)}</h2>
                  <p class="desc">{html.escape(c.business_desc)}</p>
                </div>
                <div>{badge_html}</div>
              </div>

              <div class="metric-strip">
                <div class="metric"><span>复用场景扩展</span><strong>{c.exact_reuse_count} → {c.generalized_reuse_count} 个脚本</strong></div>
                <div class="metric"><span>LCS 家族相似度</span><strong>{c.similarity_pct:.1f}%</strong></div>
                <div class="metric"><span>公共主干占比</span><strong>{c.backbone_ratio_pct:.1f}%</strong></div>
                <div class="metric"><span>新增分支入参</span><strong>{c.added_branch_args} 个</strong></div>
                <div class="metric"><span>预计节省步骤</span><strong>{c.saved_steps_total} 步</strong></div>
              </div>

              <div class="card-body">
                <div class="col-flow">
                  <h3>可视化 Diff 步骤流（绿 = 公共主干 ｜ 黄 = 建议新增 if 分支）</h3>
                  <div class="flow-container">{flow_html}</div>
                </div>
                <div class="col-meta">
                  <h3>防过度泛化 3 条红线自动校验</h3>
                  <ul class="guard-list">{guard_list}</ul>

                  <h3>提炼接口契约（&lt;inputArgs&gt; / &lt;OutputArgs&gt;）</h3>
                  <table class="arg-table">
                    <thead><tr><th>入参名</th><th>类型</th><th>默认值</th><th>观测样本</th><th>说明</th></tr></thead>
                    <tbody>{in_rows}</tbody>
                  </table>
                  <div class="out-args"><strong>输出参数 (&lt;OutputArgs&gt;)：</strong>{out_txt}</div>

                  <h3>人工复核微调（直接写入导出 JSON 传给 Step 4 MCP）</h3>
                  <div class="edit-row">
                    <label>最终落库 CBB 名称：</label>
                    <input type="text" class="edit-name" data-id="{html.escape(c.cbb_id)}" value="{html.escape(c.cbb_name)}">
                  </div>
                  <div class="edit-row">
                    <label>审核修改意见 / 备注：</label>
                    <input type="text" class="edit-note" data-id="{html.escape(c.cbb_id)}" placeholder="例如：确认无误直接生成，或补充入参限值说明">
                  </div>
                </div>
              </div>
            </section>
            """
        )

    raw_payload_json = json.dumps([dataclasses.asdict(c) for c in candidates], ensure_ascii=False)

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Step 3 候选 CBB 泛化审核工作台（V2.2 交互范例）</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; padding: 0 0 90px 0; font-family: "Microsoft YaHei", "PingFang SC", system-ui, sans-serif; background: #F1F5F9; color: #0F172A; }}
  .topbar {{ background: linear-gradient(135deg, #0F172A, #1E3A8A); color: #FFF; padding: 22px 32px; }}
  .topbar h1 {{ margin: 0 0 6px 0; font-size: 22px; }}
  .topbar p {{ margin: 0; color: #CBD5E1; font-size: 13.5px; }}
  .kpi-bar {{ display: flex; gap: 16px; padding: 18px 32px 6px 32px; flex-wrap: wrap; }}
  .kpi {{ flex: 1; min-width: 180px; background: #FFF; border-radius: 10px; padding: 14px 18px; border: 1px solid #E2E8F0; box-shadow: 0 1px 3px rgba(0,0,0,0.04); }}
  .kpi span {{ display: block; font-size: 12px; color: #64748B; }}
  .kpi strong {{ font-size: 22px; color: #0F172A; }}
  .kpi.kpi-green strong {{ color: #059669; }}
  .kpi.kpi-red strong {{ color: #DC2626; }}
  .main {{ padding: 14px 32px; display: flex; flex-direction: column; gap: 20px; }}
  .cbb-card {{ background: #FFF; border-radius: 12px; border: 1px solid #CBD5E1; overflow: hidden; box-shadow: 0 2px 6px rgba(15,23,42,0.05); }}
  .card-pass {{ border-left: 6px solid #10B981; }}
  .card-reject {{ border-left: 6px solid #EF4444; opacity: 0.92; }}
  .card-header {{ display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 16px 20px; background: #F8FAFC; border-bottom: 1px solid #E2E8F0; flex-wrap: wrap; }}
  .approve-toggle {{ display: flex; align-items: center; gap: 8px; background: #EFF6FF; border: 1px solid #BFDBFE; padding: 8px 12px; border-radius: 8px; cursor: pointer; font-weight: 600; font-size: 13px; color: #1D4ED8; }}
  .approve-toggle input {{ width: 17px; height: 17px; cursor: pointer; }}
  .title-block {{ flex: 1; min-width: 280px; }}
  .title-block h2 {{ margin: 0 0 4px 0; font-size: 17px; }}
  .cbb-code {{ background: #1E293B; color: #FFF; padding: 2px 8px; border-radius: 5px; font-size: 12px; margin-right: 6px; vertical-align: middle; }}
  .desc {{ margin: 0; font-size: 13px; color: #475569; }}
  .badge {{ padding: 6px 12px; border-radius: 999px; font-size: 12px; font-weight: 700; white-space: nowrap; }}
  .badge-pass {{ background: #DCFCE7; color: #166534; }}
  .badge-reject {{ background: #FEE2E2; color: #991B1B; }}
  .metric-strip {{ display: flex; gap: 12px; padding: 10px 20px; background: #FFF; border-bottom: 1px dashed #E2E8F0; flex-wrap: wrap; }}
  .metric {{ background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 6px 12px; font-size: 12px; }}
  .metric span {{ color: #64748B; margin-right: 6px; }}
  .metric strong {{ color: #0F172A; }}
  .card-body {{ display: grid; grid-template-columns: 1fr 1.25fr; gap: 22px; padding: 18px 20px; }}
  @media (max-width: 960px) {{ .card-body {{ grid-template-columns: 1fr; }} }}
  h3 {{ margin: 0 0 10px 0; font-size: 14px; color: #1E293B; border-left: 3px solid #2563EB; padding-left: 8px; }}
  .flow-container {{ display: flex; flex-direction: column; align-items: stretch; }}
  .flow-step {{ border-radius: 8px; padding: 10px 12px; border: 1.5px solid; }}
  .step-common {{ background: #ECFDF5; border-color: #6EE7B7; }}
  .step-branch {{ background: #FEFCE8; border-color: #FACC15; border-style: dashed; }}
  .step-conflict {{ background: #FEF2F2; border-color: #FCA5A5; border-style: dashed; }}
  .flow-step-head {{ display: flex; align-items: center; gap: 8px; font-size: 11.5px; margin-bottom: 4px; }}
  .step-idx {{ font-weight: 700; color: #0F172A; }}
  .step-tag {{ font-weight: 600; padding: 1px 6px; border-radius: 4px; background: rgba(255,255,255,0.8); }}
  .pill-hv {{ margin-left: auto; background: #FEE2E2; color: #B91C1C; padding: 1px 6px; border-radius: 4px; font-weight: 600; }}
  .pill-lv {{ margin-left: auto; background: #E0F2FE; color: #0369A1; padding: 1px 6px; border-radius: 4px; font-weight: 600; }}
  .step-title {{ font-weight: 700; font-size: 13.5px; margin-bottom: 2px; }}
  .step-cmd code {{ font-size: 11.5px; color: #334155; }}
  .step-sub {{ font-size: 11.5px; color: #475569; margin-top: 4px; }}
  .flow-arrow {{ text-align: center; color: #94A3B8; font-weight: 700; line-height: 1.2; margin: 2px 0; }}
  .guard-list {{ list-style: none; padding: 0; margin: 0 0 16px 0; display: flex; flex-direction: column; gap: 6px; }}
  .guard-list li {{ font-size: 12.5px; padding: 7px 10px; border-radius: 6px; font-weight: 600; }}
  .g-ok {{ background: #F0FDF4; color: #166534; border: 1px solid #BBF7D0; }}
  .g-bad {{ background: #FEF2F2; color: #991B1B; border: 1px solid #FECACA; }}
  .arg-table {{ width: 100%; border-collapse: collapse; font-size: 12px; margin-bottom: 10px; }}
  .arg-table th, .arg-table td {{ border: 1px solid #E2E8F0; padding: 6px 8px; text-align: left; }}
  .arg-table th {{ background: #F1F5F9; color: #334155; }}
  .out-args {{ font-size: 12.5px; background: #F8FAFC; padding: 8px 10px; border-radius: 6px; border: 1px solid #E2E8F0; margin-bottom: 16px; }}
  .edit-row {{ display: flex; align-items: center; gap: 10px; margin-bottom: 8px; font-size: 12.5px; }}
  .edit-row label {{ width: 145px; color: #334155; font-weight: 600; flex-shrink: 0; }}
  .edit-row input {{ flex: 1; padding: 7px 10px; border: 1px solid #CBD5E1; border-radius: 6px; font-size: 12.5px; }}
  .sticky-footer {{ position: fixed; bottom: 0; left: 0; right: 0; background: #0F172A; color: #FFF; padding: 14px 32px; display: flex; align-items: center; justify-content: space-between; box-shadow: 0 -4px 12px rgba(0,0,0,0.18); z-index: 99; }}
  .btn-group {{ display: flex; gap: 12px; }}
  .btn {{ border: none; border-radius: 8px; padding: 10px 18px; font-size: 13.5px; font-weight: 700; cursor: pointer; }}
  .btn-primary {{ background: #10B981; color: #FFF; }}
  .btn-primary:hover {{ background: #059669; }}
  .btn-secondary {{ background: #334155; color: #F8FAFC; }}
  .btn-secondary:hover {{ background: #475569; }}
</style>
</head>
<body>
  <header class="topbar">
    <h1>Step 3 候选 CBB 泛化审核工作台（零后端离线交互页）</h1>
    <p>基于 Step 2 LCS 近似家族模糊聚类 + Step 3 防过度泛化 3 条红线校验 ｜ 勾选确认后一键导出 JSON 供 Step 4 ATE MCP 自动生成脚本</p>
  </header>

  <div class="kpi-bar">
    <div class="kpi"><span>挖掘候选家族总数</span><strong>{len(candidates)} 个</strong></div>
    <div class="kpi kpi-green"><span>通过 3 条红线推荐生成</span><strong>{pass_cnt} 个</strong></div>
    <div class="kpi kpi-red"><span>红线拦截假复用</span><strong>{reject_cnt} 个</strong></div>
    <div class="kpi"><span>预计跨脚本节省总步骤</span><strong>{total_saved} 步</strong></div>
  </div>

  <main class="main">
    {''.join(cards_html)}
  </main>

  <footer class="sticky-footer">
    <div id="selectionSummary">已勾选 <strong>{pass_cnt}</strong> 个候选 CBB 准备移交 Step 4 ATE MCP 生成</div>
    <div class="btn-group">
      <button class="btn btn-secondary" onclick="copyDecisionJson()">复制决策 JSON</button>
      <button class="btn btn-primary" onclick="downloadDecisionJson()">一键导出 approved_cbbs.json（对接 Step 4 MCP）</button>
    </div>
  </footer>

<script>
const RAW_CANDIDATES = {raw_payload_json};

function buildDecisionPayload() {{
  const checks = document.querySelectorAll('.cbb-check');
  const approved = [];
  const rejected = [];
  checks.forEach(cb => {{
    const id = cb.dataset.id;
    const orig = RAW_CANDIDATES.find(x => x.cbb_id === id);
    const customName = document.querySelector(`.edit-name[data-id="${{id}}"]`).value.trim();
    const reviewerNote = document.querySelector(`.edit-note[data-id="${{id}}"]`).value.trim();
    const item = {{
      cbb_id: id,
      final_cbb_name: customName || orig.cbb_name,
      reviewer_note: reviewerNote || "审核通过，按泛化分支方案生成",
      source_scripts: orig.source_scripts,
      input_args: orig.input_args,
      output_args: orig.output_args,
      aligned_steps: orig.aligned_steps
    }};
    if (cb.checked) approved.push(item);
    else rejected.push({{ cbb_id: id, orig_name: orig.cbb_name, reason: reviewerNote || "人工取消勾选跳过" }});
  }});
  return {{
    schema_version: "2.2",
    exported_at: new Date().toISOString(),
    approved_count: approved.length,
    approved_cbbs: approved,
    skipped_cbbs: rejected
  }};
}}

function updateSummary() {{
  const cnt = document.querySelectorAll('.cbb-check:checked').length;
  document.getElementById('selectionSummary').innerHTML =
    `已勾选 <strong>${{cnt}}</strong> 个候选 CBB 准备移交 Step 4 ATE MCP 生成`;
}}

function downloadDecisionJson() {{
  const payload = buildDecisionPayload();
  const blob = new Blob([JSON.stringify(payload, null, 2)], {{ type: 'application/json;charset=utf-8' }});
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = 'approved_cbbs.json';
  a.click();
  URL.revokeObjectURL(url);
}}

function copyDecisionJson() {{
  const payload = buildDecisionPayload();
  navigator.clipboard.writeText(JSON.stringify(payload, null, 2)).then(() => {{
    alert('已复制 approved_cbbs.json 到剪贴板（共 ' + payload.approved_count + ' 个已批准 CBB）');
  }});
}}
</script>
</body>
</html>
"""
    out_path.write_text(page, encoding="utf-8")


# ==============================================================================
# Step 4 交付物：模拟调用 ATE MCP 生成脚本 + 静态检查闭环 -> 输出最终 HTML 交付报告
# ==============================================================================
def simulate_step4_mcp_and_render_delivery(
    approved_json_path: pathlib.Path,
    out_html_path: pathlib.Path,
) -> dict:
    approved_data = json.loads(approved_json_path.read_text(encoding="utf-8"))
    approved_list = approved_data["approved_cbbs"]

    delivery_items = []
    for idx, item in enumerate(approved_list, start=1):
        # 模拟调用 ATE 软件 MCP 创建官方 CBB 脚本并执行静态规则质检
        mcp_receipt = {
            "mcp_tool": "ate_studio.create_cbb_test_unit",
            "status": "SUCCESS",
            "registered_unit_id": f"ATE_CBB_2026_{idx:03d}",
            "target_xml": f"{item['final_cbb_name']}.xml",
            "static_check_status": "PASS",
            "static_checks": [
                "XML Schema 与 <OutputArgs> 大小写规范校验：PASS",
                "未声明变量与 Def-Use 数据流闭环校验：PASS",
                "riskyitem / cabinetshare 安全属性完整性校验：PASS",
                "控制流 for/retry/if-else 边界闭合校验：PASS",
            ],
        }
        delivery_items.append((item, mcp_receipt))

    sections_html = []
    for item, rec in delivery_items:
        in_rows = "".join(
            f"<tr><td><code>{html.escape(a['name'])}</code></td><td>{html.escape(a['type'])}</td>"
            f"<td><code>{html.escape(a['default'])}</code></td><td>{html.escape(a['desc'])}</td></tr>"
            for a in item["input_args"]
        )
        out_rows = (
            "".join(
                f"<tr><td><code>{html.escape(o['name'])}</code></td><td>{html.escape(o['type'])}</td>"
                f"<td>{html.escape(o['desc'])}</td></tr>"
                for o in item["output_args"]
            )
            if item["output_args"]
            else '<tr><td colspan="3" style="color:#64748B;">无外部输出参数 (&lt;OutputArgs/&gt;)</td></tr>'
        )
        step_pills = " → ".join(
            f'<span class="pill {"pill-y" if s["kind"] != "COMMON" else "pill-g"}">'
            f'{"[if分支] " if s["kind"] != "COMMON" else ""}{html.escape(s["step"]["display_cn"])}</span>'
            for s in item["aligned_steps"]
        )
        checks_html = "".join(f"<li>✓ {html.escape(chk)}</li>" for chk in rec["static_checks"])
        call_params = "\n".join(
            f'    <arg name="{html.escape(a["name"])}" value="{html.escape(a["default"])}" />'
            for a in item["input_args"]
        )
        call_snippet = (
            f'&lt;callCBB unitName="{html.escape(item["final_cbb_name"])}" '
            f'refId="{html.escape(rec["registered_unit_id"])}"&gt;\n'
            f'{html.escape(call_params)}\n'
            f'&lt;/callCBB&gt;'
        )

        sections_html.append(
            f"""
            <article class="deliv-card">
              <div class="deliv-head">
                <div>
                  <span class="unit-id">{html.escape(rec['registered_unit_id'])}</span>
                  <h2>{html.escape(item['final_cbb_name'])}</h2>
                  <div class="sub-line">生成脚本：<code>{html.escape(rec['target_xml'])}</code> ｜ 覆盖原脚本：{html.escape(', '.join(item['source_scripts']))}</div>
                </div>
                <div class="pass-seal">MCP 生成成功 · 静态检查 PASS</div>
              </div>

              <div class="flow-bar">{step_pills}</div>

              <div class="grid-2">
                <div>
                  <h3>输入参数契约 (&lt;inputArgs&gt;)</h3>
                  <table><thead><tr><th>参数名</th><th>类型</th><th>默认值</th><th>用途说明</th></tr></thead><tbody>{in_rows}</tbody></table>
                  <h3>输出参数契约 (&lt;OutputArgs&gt;)</h3>
                  <table><thead><tr><th>参数名</th><th>类型</th><th>用途说明</th></tr></thead><tbody>{out_rows}</tbody></table>
                </div>
                <div>
                  <h3>静态脚本检查工具验收明细</h3>
                  <ul class="check-list">{checks_html}</ul>
                  <h3>主脚本调用接入示例</h3>
                  <pre class="code-box">{call_snippet}</pre>
                </div>
              </div>
            </article>
            """
        )

    doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Step 4 CBB 自动化交付说明书（MCP 生成 + 静态质检闭环）</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: "Microsoft YaHei", "PingFang SC", system-ui, sans-serif; background: #F8FAFC; color: #0F172A; }}
  .hero {{ background: linear-gradient(135deg, #064E3B, #0F766E); color: #FFF; padding: 24px 36px; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 16px; }}
  .hero h1 {{ margin: 0 0 6px 0; font-size: 22px; }}
  .hero p {{ margin: 0; color: #CCFBF1; font-size: 13.5px; }}
  .hero-badge {{ background: #10B981; color: #FFF; padding: 10px 18px; border-radius: 10px; font-weight: 700; font-size: 14px; box-shadow: 0 2px 8px rgba(0,0,0,0.15); }}
  .wrap {{ max-width: 1220px; margin: 24px auto; padding: 0 24px 48px 24px; display: flex; flex-direction: column; gap: 22px; }}
  .deliv-card {{ background: #FFF; border: 1px solid #CBD5E1; border-radius: 12px; padding: 20px 24px; box-shadow: 0 2px 6px rgba(15,23,42,0.04); }}
  .deliv-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 14px; border-bottom: 1px solid #E2E8F0; padding-bottom: 12px; margin-bottom: 14px; flex-wrap: wrap; }}
  .deliv-head h2 {{ margin: 4px 0; font-size: 18px; }}
  .unit-id {{ display: inline-block; background: #0F172A; color: #FFF; font-size: 11.5px; padding: 2px 8px; border-radius: 4px; font-weight: 700; }}
  .sub-line {{ font-size: 12.5px; color: #475569; }}
  .pass-seal {{ background: #DCFCE7; color: #166534; border: 1px solid #86EFAC; padding: 6px 14px; border-radius: 999px; font-size: 12.5px; font-weight: 700; }}
  .flow-bar {{ background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 12px; margin-bottom: 16px; display: flex; flex-wrap: wrap; align-items: center; gap: 8px; font-size: 12.5px; color: #64748B; }}
  .pill {{ padding: 4px 10px; border-radius: 6px; font-weight: 600; font-size: 12px; }}
  .pill-g {{ background: #ECFDF5; color: #065F46; border: 1px solid #6EE7B7; }}
  .pill-y {{ background: #FEFCE8; color: #854D0E; border: 1px dashed #FACC15; }}
  .grid-2 {{ display: grid; grid-template-columns: 1.25fr 1fr; gap: 20px; }}
  @media (max-width: 900px) {{ .grid-2 {{ grid-template-columns: 1fr; }} }}
  h3 {{ margin: 0 0 8px 0; font-size: 14px; color: #1E293B; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12px; margin-bottom: 14px; }}
  th, td {{ border: 1px solid #E2E8F0; padding: 6px 8px; text-align: left; }}
  th {{ background: #F1F5F9; }}
  .check-list {{ list-style: none; padding: 10px 14px; margin: 0 0 14px 0; background: #F0FDF4; border: 1px solid #BBF7D0; border-radius: 8px; color: #166534; font-size: 12.5px; line-height: 1.8; font-weight: 600; }}
  .code-box {{ background: #0F172A; color: #E2E8F0; padding: 12px 14px; border-radius: 8px; font-size: 12px; overflow-x: auto; line-height: 1.5; margin: 0; }}
</style>
</head>
<body>
  <header class="hero">
    <div>
      <h1>Step 4 自动化测试 CBB 交付说明书</h1>
      <p>生成时间：{html.escape(approved_data['exported_at'])} ｜ 流水线版本：V2.2（LCS 模糊聚类 → 人工 HTML 勾选 → ATE MCP 生成 → 静态质检闭环）</p>
    </div>
    <div class="hero-badge">ATE MCP 生成 {len(delivery_items)}/{len(delivery_items)} 成功 ｜ 静态检查 100% PASS</div>
  </header>
  <main class="wrap">
    {''.join(sections_html)}
  </main>
</body>
</html>
"""
    out_html_path.write_text(doc, encoding="utf-8")
    return {"delivered_count": len(delivery_items), "all_static_checks_passed": True}


def main() -> None:
    t0 = time.perf_counter()
    out_dir = pathlib.Path(__file__).parent / "outputs"
    out_dir.mkdir(exist_ok=True)

    # 1. 执行 Step 2 (LCS 近似家族模糊聚类) + Step 3 (3 条红线硬校验)
    candidates = run_demo_step2_and_step3()

    # 2. 生成 Step 3 零后端离线交互式 HTML 审核网页
    review_html_path = out_dir / "step3_cbb_review.html"
    render_step3_review_html(candidates, review_html_path)

    # 3. 模拟人工在浏览器勾选通过 3 个合规项并导出的 approved_cbbs.json
    approved_json_path = out_dir / "sample_approved_cbbs.json"
    approved_payload = {
        "schema_version": "2.2",
        "exported_at": "2026-12-23T22:20:00+08:00",
        "approved_count": sum(1 for c in candidates if c.default_approved),
        "approved_cbbs": [
            {
                "cbb_id": c.cbb_id,
                "final_cbb_name": c.cbb_name,
                "reviewer_note": "红线校验全部通过，批准调用 ATE MCP 生成",
                "source_scripts": c.source_scripts,
                "input_args": c.input_args,
                "output_args": c.output_args,
                "aligned_steps": [dataclasses.asdict(s) for s in c.aligned_steps],
            }
            for c in candidates
            if c.default_approved
        ],
        "skipped_cbbs": [
            {"cbb_id": c.cbb_id, "orig_name": c.cbb_name, "reason": "触发防过度泛化红线自动跳过"}
            for c in candidates
            if not c.default_approved
        ],
    }
    approved_json_path.write_text(json.dumps(approved_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # 4. 模拟 Step 4 读取 approved_cbbs.json -> 调用 ATE MCP -> 静态检查 -> 生成 HTML 交付报告
    delivery_html_path = out_dir / "step4_delivery_report.html"
    deliv_summary = simulate_step4_mcp_and_render_delivery(approved_json_path, delivery_html_path)

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    print(f"[V2.2 范例运行完毕] 总耗时={elapsed_ms:.2f} ms")
    print(f"  - 候选家族总数   : {len(candidates)} 个 (红线通过 {approved_payload['approved_count']} 个, 自动拦截 {len(approved_payload['skipped_cbbs'])} 个)")
    print(f"  - Step 3 审核网页: {review_html_path.name} (浏览器双击可交互勾选并一键导出 JSON)")
    print(f"  - Step 4 交付网页: {delivery_html_path.name} (MCP 生成 {deliv_summary['delivered_count']} 个, 静态质检 100% PASS)")


if __name__ == "__main__":
    main()
