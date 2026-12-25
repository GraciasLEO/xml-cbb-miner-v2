"""
XML 脚本 CBB 综合质量与复用价值自动评分引擎 + 分级交互审核页 2.3 范例
(xml_cbb_miner_v23_scoring_html.py)

纯 Python 3.12 标准库零依赖实现，完整落地：
- Gate 0 [4 条一票否决硬门禁]：静态合规 / 控制流与数据流闭环 / 安全域隔离 / 防假复用（主干 >= 70%）
- 70 分确定性代码计算（4 大维度，100% 可复现）：
    1) D1 复用广度与净收益（30 分）：覆盖脚本数 (15) + 净节省步骤数 (15)
    2) D2 长度与粒度甜点度（15 分）：倒 U 型计分，黄金区 [4, 15] 步满分，惩罚碎片与巨无霸
    3) D3 接口简洁度与分支克制（15 分）：入参总数 (8) + 主干纯度与新增分支数 (7)
    4) D4 静态工程健壮性（10 分）：超时保护 (3) + 容错/异常分支 (4) + 泛化命名规范 (3)
- 30 分大模型语义 Rubric 评分（3 子项 + 逐项理由）：
    5A) 物理/业务语义内聚性 (12) + 5B) 泛化抽象与设计巧思 (10) + 5C) 逻辑顺滑与可读性 (8)
- 自动分级与流转：
    S 级 (90~100 置顶默认勾选) / A 级 (75~89 默认勾选) / B 级 (60~74 黄标短板提示默认不勾) / C 级 (<60 或 REJECT 自动折叠置底)
- 输出：
    1) `outputs/step3_cbb_review_v23_scored.html`（按总分自动降序排卡 + 5 维进度条 + 折叠区 + 一键导出 JSON）
    2) `outputs/cbb_scoring_summary.json`（完整结构化评分明细，亦支持同平台多代脚本“标杆择优”横向 PK）
"""

from __future__ import annotations
import dataclasses
import html
import json
import pathlib
import time
from dataclasses import dataclass, field


# ==============================================================================
# 1. 评分数据结构与确定性算分核心引擎 (Gate 0 + 70 分确定性 + 30 分语义 Rubric)
# ==============================================================================
@dataclass
class CandidateFeatures:
    cbb_id: str
    cbb_name: str
    business_desc: str
    source_scripts: list[str]
    # Gate 0 硬门禁检查结果
    schema_and_static_ok: bool
    control_and_dataflow_ok: bool
    same_risk_domain: bool
    no_top_level_fake_if: bool
    # D1 复用广度与净收益特征
    covered_scripts_count: int
    total_occurrences: int
    effective_steps: int
    # D2 粒度特征
    has_loop_or_retry_closure: bool
    # D3 接口与分支特征
    input_arg_count: int
    backbone_ratio_pct: float
    added_branch_args: int
    # D4 静态工程健壮性特征
    timeout_ok: bool
    has_fault_tolerance_branch: bool
    naming_clean_with_units: bool
    # D5 大模型 30 分语义 Rubric 评分输入（实际落地时由内部模型按标准 JSON 返回）
    llm_cohesion_12: int
    llm_cohesion_reason: str
    llm_abstraction_10: int
    llm_abstraction_reason: str
    llm_readability_8: int
    llm_readability_reason: str
    # 展示用流程步骤摘要
    step_preview: list[tuple[str, str]]  # [("COMMON"|"BRANCH"|"CONFLICT", label), ...]
    input_args_brief: list[str]
    output_args_brief: list[str]


@dataclass
class ScoreBreakdown:
    gate0_passed: bool
    gate0_failures: list[str]
    d1_reuse_30: int
    d1_detail: str
    d2_granularity_15: int
    d2_detail: str
    d3_interface_15: int
    d3_detail: str
    d4_robustness_10: int
    d4_detail: str
    d5_llm_30: int
    d5_detail: str
    deterministic_70: int
    total_100: int
    benchmark_quality_55: int  # D3(15) + D4(10) + D5(30) = 55 分，可直接用于多代脚本“标杆择优”横向对比
    grade: str                 # "S" | "A" | "B" | "C" | "REJECT"
    grade_label: str
    default_approved: bool
    weakness_hints: list[str]


def score_cbb_candidate(f: CandidateFeatures) -> ScoreBreakdown:
    # --- Gate 0: 4 条一票否决硬门禁 ---
    g0_fails: list[str] = []
    if not f.schema_and_static_ok:
        g0_fails.append("门禁1失败：XML Schema 或静态检查存在报错/未声明变量")
    if not f.control_and_dataflow_ok:
        g0_fails.append("门禁2失败：控制流块被切碎、局部循环变量误抽或 Def-Use 出参缺失")
    if not f.same_risk_domain:
        g0_fails.append("门禁3失败：跨 riskyitem 安全域硬拼或割裂成对安全操作")
    if f.backbone_ratio_pct < 70.0 or not f.no_top_level_fake_if:
        g0_fails.append(f"门禁4失败：主干占比 {f.backbone_ratio_pct:.1f}% < 70% 或存在顶层 if/else 假复用")

    gate0_ok = len(g0_fails) == 0

    # --- D1: 复用广度与净收益 (30 分) ---
    if f.covered_scripts_count >= 4:
        s1a = 15
    elif f.covered_scripts_count == 3:
        s1a = 13
    elif f.covered_scripts_count == 2:
        s1a = 10
    else:
        s1a = 7  # 仅单脚本内部重复

    saved_steps = max(0, (f.total_occurrences - 1) * f.effective_steps)
    if saved_steps >= 30:
        s1b = 15
    elif saved_steps >= 15:
        s1b = 12
    elif saved_steps >= 6:
        s1b = 8
    else:
        s1b = 4
    d1 = s1a + s1b
    d1_detail = f"覆盖 {f.covered_scripts_count} 份脚本({s1a}/15) + 净省 {saved_steps} 步({s1b}/15)"

    # --- D2: 段落长度与粒度甜点度 (15 分｜倒 U 型曲线) ---
    L = f.effective_steps
    if L <= 2:
        d2 = 7 if f.has_loop_or_retry_closure else 3
        d2_tag = "偏短(含控制流补偿)" if f.has_loop_or_retry_closure else "过度碎片化"
    elif L == 3:
        d2 = 11
        d2_tag = "紧凑原子块"
    elif 4 <= L <= 15:
        d2 = 15
        d2_tag = "黄金甜点区间[4~15]"
    elif 16 <= L <= 22:
        d2 = 11
        d2_tag = "略偏长建议关注拆分"
    else:
        over_blocks = (L - 22 + 4) // 5
        d2 = max(3, 11 - 3 * over_blocks)
        d2_tag = "巨无霸模块(长度倒扣)"
    d2_detail = f"有效步数 L={L} ({d2_tag})"

    # --- D3: 接口简洁度与分支克制度 (15 分) ---
    P = f.input_arg_count
    if P <= 6:
        s3a = 8
    elif P <= 10:
        s3a = 5
    else:
        s3a = 2

    if f.backbone_ratio_pct >= 90.0 and f.added_branch_args <= 1:
        s3b = 7
    elif f.backbone_ratio_pct >= 80.0 and f.added_branch_args <= 2:
        s3b = 5
    elif f.backbone_ratio_pct >= 70.0 and f.added_branch_args <= 3:
        s3b = 3
    else:
        s3b = 0
    d3 = s3a + s3b
    d3_detail = f"入参 {P} 个({s3a}/8) + 主干 {f.backbone_ratio_pct:.0f}%/分支参 {f.added_branch_args} 个({s3b}/7)"

    # --- D4: 静态工程健壮性 (10 分) ---
    s4a = 3 if f.timeout_ok else 0
    s4b = 4 if f.has_fault_tolerance_branch else 0
    s4c = 3 if f.naming_clean_with_units else 0
    d4 = s4a + s4b + s4c
    d4_detail = f"超时({s4a}/3) + 容错/异常分支({s4b}/4) + 命名规范({s4c}/3)"

    # --- D5: 大模型语义 Rubric 评分 (30 分) ---
    c12 = max(0, min(12, f.llm_cohesion_12))
    a10 = max(0, min(10, f.llm_abstraction_10))
    r8 = max(0, min(8, f.llm_readability_8))
    d5 = c12 + a10 + r8
    d5_detail = f"内聚({c12}/12) + 泛化巧思({a10}/10) + 可读性({r8}/8)"

    det_70 = d1 + d2 + d3 + d4
    bench_55 = d3 + d4 + d5

    # 识别具体短板提示（供 B/C 级卡片给出人工整改方向）
    weaknesses: list[str] = []
    if d2 <= 11 and L > 15:
        weaknesses.append(f"粒度偏重（{L} 步），建议按子功能拆分为 2 个独立 CBB")
    if d2 <= 7 and L <= 2:
        weaknesses.append("步数过短，需确认是否比原生底层命令有额外封装价值")
    if P > 6:
        weaknesses.append(f"入参偏多（{P} 个），建议合并默认值或收紧泛化范围")
    if not f.has_fault_tolerance_branch:
        weaknesses.append("缺少 retry 容错或异常安全判定分支，建议补充防护")
    if not f.naming_clean_with_units:
        weaknesses.append("步骤名或入参含硬编码字样/缺物理单位后缀，建议清洗命名")

    if not gate0_ok:
        return ScoreBreakdown(
            gate0_passed=False,
            gate0_failures=g0_fails,
            d1_reuse_30=0, d1_detail="一票否决（未计分）",
            d2_granularity_15=0, d2_detail="一票否决（未计分）",
            d3_interface_15=0, d3_detail="一票否决（未计分）",
            d4_robustness_10=0, d4_detail="一票否决（未计分）",
            d5_llm_30=0, d5_detail="一票否决（未计分）",
            deterministic_70=0,
            total_100=0,
            benchmark_quality_55=0,
            grade="REJECT",
            grade_label="REJECT · 触发硬门禁拦截",
            default_approved=False,
            weakness_hints=g0_fails,
        )

    total = det_70 + d5
    if total >= 90:
        grade, glbl, approve = "S", "S 级 · 金牌标杆 CBB（推荐强制入库）", True
    elif total >= 75:
        grade, glbl, approve = "A", "A 级 · 优质标准 CBB（推荐生成）", True
    elif total >= 60:
        grade, glbl, approve = "B", "B 级 · 待微调候选（默认不勾）", False
    else:
        grade, glbl, approve = "C", "C 级 · 价值偏低（自动折叠）", False

    return ScoreBreakdown(
        gate0_passed=True,
        gate0_failures=[],
        d1_reuse_30=d1, d1_detail=d1_detail,
        d2_granularity_15=d2, d2_detail=d2_detail,
        d3_interface_15=d3, d3_detail=d3_detail,
        d4_robustness_10=d4, d4_detail=d4_detail,
        d5_llm_30=d5, d5_detail=d5_detail,
        deterministic_70=det_70,
        total_100=total,
        benchmark_quality_55=bench_55,
        grade=grade,
        grade_label=glbl,
        default_approved=approve,
        weakness_hints=weaknesses,
    )


# ==============================================================================
# 2. 构建 5 个覆盖 S / A / B / C / REJECT 全分级的典型演示案例
# ==============================================================================
def build_demo_candidates() -> list[tuple[CandidateFeatures, ScoreBreakdown]]:
    raw_items = [
        # --- 案例 1: S 级 (预计 94 分) ---
        CandidateFeatures(
            cbb_id="CBB-01",
            cbb_name="CBB_HV_Precharge_With_OptionalCoolantCheck",
            business_desc="高压互锁、可选液冷流量联锁、限流预充及带欠压急停（if/else）的主接触器切入序列",
            source_scripts=["EV_OBC_400V.xml", "EV_OBC_800V.xml", "DC_PSU_750V.xml", "ESS_LiquidPCS_100kW.xml"],
            schema_and_static_ok=True, control_and_dataflow_ok=True, same_risk_domain=True, no_top_level_fake_if=True,
            covered_scripts_count=4, total_occurrences=7, effective_steps=6, has_loop_or_retry_closure=True,
            input_arg_count=4, backbone_ratio_pct=83.3, added_branch_args=1,
            timeout_ok=True, has_fault_tolerance_branch=True, naming_clean_with_units=True,
            llm_cohesion_12=12, llm_cohesion_reason="构成完整高压预充上电能力单元，前置 HVIL 与终态主接触器清晰闭合",
            llm_abstraction_10=10, llm_abstraction_reason="仅增 1 个布尔开关即打通风冷与液冷 400V/800V/1200V 全系列，抽象思路极佳",
            llm_readability_8=8, llm_readability_reason="线性递进 + 单层 if/else 欠压保护，逻辑直觉且易维护",
            step_preview=[
                ("COMMON", "HVIL 高压互锁校验"),
                ("BRANCH", "if(Enable_CoolantFlowCheck): 液冷流量压差联锁"),
                ("COMMON", "闭合直流预充继电器"),
                ("COMMON", "限流直流预充源输出"),
                ("COMMON", "稳态母线电压回读"),
                ("COMMON", "if/else 切主接触器或欠压急停"),
            ],
            input_args_brief=["TargetBusVolt_V", "PrechargeCurrLimit_A", "BusReadyMinVolt_V", "Enable_CoolantFlowCheck"],
            output_args_brief=["MeasuredBusVolt_V"],
        ),
        # --- 案例 2: A 级 (预计 83 分) ---
        CandidateFeatures(
            cbb_id="CBB-02",
            cbb_name="CBB_HV_SafeOff_RetryDischarge60V",
            business_desc="高功率软卸载、主动泄放闭合及带 retry 轮询确认残压<60V 的安全退机序列",
            source_scripts=["EV_OBC_400V.xml", "EV_OBC_800V.xml", "ESS_LiquidPCS_100kW.xml", "DC_PSU_750V.xml"],
            schema_and_static_ok=True, control_and_dataflow_ok=True, same_risk_domain=True, no_top_level_fake_if=True,
            covered_scripts_count=4, total_occurrences=4, effective_steps=4, has_loop_or_retry_closure=True,
            input_arg_count=3, backbone_ratio_pct=75.0, added_branch_args=1,
            timeout_ok=True, has_fault_tolerance_branch=True, naming_clean_with_units=True,
            llm_cohesion_12=11, llm_cohesion_reason="安全退机职责明确，顺序符合先卸负载再断源泄放的安全铁律",
            llm_abstraction_10=8, llm_abstraction_reason="将 60V 安全红线锁死常量，重试次数与强冷开关参数化合理",
            llm_readability_8=7, llm_readability_reason="4 步紧凑直观，retry 退机意图清晰",
            step_preview=[
                ("COMMON", "交直流源载斜率卸载断源"),
                ("COMMON", "闭合母线主动泄放回路"),
                ("COMMON", "retry 轮询确认残压 < 60V"),
                ("BRANCH", "if(Enable_PostFanCool): 测后延时强冷吹扫"),
            ],
            input_args_brief=["PowerRampDown_ms", "DischargeRetryMax", "Enable_PostFanCool"],
            output_args_brief=[],
        ),
        # --- 案例 3: B 级 (预计 65 分，典型“略偏重 + 入参多 + 缺容错分支”，触发黄标微调建议) ---
        CandidateFeatures(
            cbb_id="CBB-03",
            cbb_name="CBB_OBC_MultiPoint_EffAndHarmonic_Heavy",
            business_desc="多负载点效率、功率因数与谐波连续扫描测试段（步数偏长且入参偏多，建议拆分为单点 CBB + 外部循环）",
            source_scripts=["EV_OBC_400V.xml", "EV_OBC_800V.xml"],
            schema_and_static_ok=True, control_and_dataflow_ok=True, same_risk_domain=True, no_top_level_fake_if=True,
            covered_scripts_count=2, total_occurrences=2, effective_steps=19, has_loop_or_retry_closure=False,
            input_arg_count=9, backbone_ratio_pct=84.2, added_branch_args=2,
            timeout_ok=True, has_fault_tolerance_branch=False, naming_clean_with_units=False,
            llm_cohesion_12=9, llm_cohesion_reason="虽同属功率性能测试，但把 4 个固定负载点平铺写死，略显臃肿",
            llm_abstraction_10=6, llm_abstraction_reason="常规参数抽取，未抽象为单工况点循环，复用弹性一般",
            llm_readability_8=5, llm_readability_reason="19 步顺序较长，部分步骤仍残留 400V 历史命名",
            step_preview=[
                ("COMMON", "25% 负载效率与 PF 采集 (5 步)"),
                ("COMMON", "50% 负载效率与 THD 采集 (5 步)"),
                ("BRANCH", "if(Enable_75Pct): 75% 中间点扫描 (4 步)"),
                ("COMMON", "100% 满载效率与校准校验 (5 步)"),
            ],
            input_args_brief=["V_In", "P1..P4", "EffMin1..EffMin4", "Enable_75Pct", "HarmonicMode (共9个)"],
            output_args_brief=["Eff_FullLoad_Pct"],
        ),
        # --- 案例 4: C 级 (预计 46 分，过度碎片化 2 步且仅单脚本内重复，自动折叠) ---
        CandidateFeatures(
            cbb_id="CBB-04",
            cbb_name="CBB_SingleScript_TinyDelayRead",
            business_desc="仅 2 步的简单延时与单次温度读取片段（过度碎片化，单脚本内重复，封装收益极低）",
            source_scripts=["EV_OBC_400V.xml"],
            schema_and_static_ok=True, control_and_dataflow_ok=True, same_risk_domain=True, no_top_level_fake_if=True,
            covered_scripts_count=1, total_occurrences=2, effective_steps=2, has_loop_or_retry_closure=False,
            input_arg_count=2, backbone_ratio_pct=100.0, added_branch_args=0,
            timeout_ok=True, has_fault_tolerance_branch=False, naming_clean_with_units=False,
            llm_cohesion_12=4, llm_cohesion_reason="仅为通用延时与单次传感器读取，未形成独立业务能力",
            llm_abstraction_10=2, llm_abstraction_reason="无明显抽象增量，直接调用底层指令更简洁",
            llm_readability_8=6, llm_readability_reason="结构简单可读，但封装徒增调用层级",
            step_preview=[
                ("COMMON", "固定延时等待"),
                ("COMMON", "读取单路 NTC 温度值"),
            ],
            input_args_brief=["DelayMs", "TempCh"],
            output_args_brief=["TempVal"],
        ),
        # --- 案例 5: REJECT (Gate 0 硬门禁一票否决，0 分自动折叠) ---
        CandidateFeatures(
            cbb_id="CBB-05",
            cbb_name="CBB_REJECTED_MixedSafetyAndPower",
            business_desc="[硬门禁拦截示例] 跨 riskyitem 安全域且用顶层 Mode 分支伪造复用的低质合并方案",
            source_scripts=["EV_OBC_400V.xml", "ESS_LiquidPCS_100kW.xml"],
            schema_and_static_ok=True, control_and_dataflow_ok=True, same_risk_domain=False, no_top_level_fake_if=False,
            covered_scripts_count=2, total_occurrences=2, effective_steps=4, has_loop_or_retry_closure=False,
            input_arg_count=4, backbone_ratio_pct=25.0, added_branch_args=4,
            timeout_ok=True, has_fault_tolerance_branch=False, naming_clean_with_units=True,
            llm_cohesion_12=0, llm_cohesion_reason="已触发 Gate 0 一票否决",
            llm_abstraction_10=0, llm_abstraction_reason="已触发 Gate 0 一票否决",
            llm_readability_8=0, llm_readability_reason="已触发 Gate 0 一票否决",
            step_preview=[
                ("COMMON", "UDS 读取基础状态"),
                ("CONFLICT", "Mode==A: 非高压机械气密 (riskyitem=false)"),
                ("CONFLICT", "Mode==B: 高压交流耐压与对拖 (riskyitem=true)"),
            ],
            input_args_brief=["ProductMode", "Enable_Leak", "Enable_Hipot", "Enable_B2B"],
            output_args_brief=[],
        ),
    ]

    scored = [(feat, score_cbb_candidate(feat)) for feat in raw_items]
    # 核心亮点：按总分降序自动排卡（同分按标杆质量 55 分降序）
    scored.sort(key=lambda pair: (-pair[1].total_100, -pair[1].benchmark_quality_55))
    return scored


# ==============================================================================
# 3. 渲染 V2.3 带 S/A/B/C 分级徽章、5 维进度条与低分自动折叠的离线交互 HTML
# ==============================================================================
def _bar_html(label: str, val: int, max_val: int, detail: str, color: str) -> str:
    pct = round((val / max_val) * 100.0, 1) if max_val > 0 else 0.0
    return f"""
    <div class="bar-row">
      <div class="bar-head"><span>{html.escape(label)}</span><strong>{val} / {max_val}</strong></div>
      <div class="bar-track"><div class="bar-fill" style="width:{pct}%;background:{color};"></div></div>
      <div class="bar-detail">{html.escape(detail)}</div>
    </div>
    """


def render_v23_scored_html(
    scored_items: list[tuple[CandidateFeatures, ScoreBreakdown]],
    out_path: pathlib.Path,
) -> None:
    cnt_s = sum(1 for _, s in scored_items if s.grade == "S")
    cnt_a = sum(1 for _, s in scored_items if s.grade == "A")
    cnt_b = sum(1 for _, s in scored_items if s.grade == "B")
    cnt_low = sum(1 for _, s in scored_items if s.grade in {"C", "REJECT"})
    default_checked = sum(1 for _, s in scored_items if s.default_approved)

    active_cards: list[str] = []
    collapsed_cards: list[str] = []

    for feat, sc in scored_items:
        grade_cls = f"grade-{sc.grade.lower()}"
        checked_attr = "checked" if sc.default_approved else ""

        steps_html = " → ".join(
            f'<span class="step-pill pill-{kind.lower()}">{html.escape(lbl)}</span>'
            for kind, lbl in feat.step_preview
        )

        bars = "".join(
            [
                _bar_html("D1 复用广度与净收益（纯代码）", sc.d1_reuse_30, 30, sc.d1_detail, "#2563EB"),
                _bar_html("D2 长度粒度甜点度（倒U型）", sc.d2_granularity_15, 15, sc.d2_detail, "#0EA5E9"),
                _bar_html("D3 接口简洁与分支克制（纯代码）", sc.d3_interface_15, 15, sc.d3_detail, "#10B981"),
                _bar_html("D4 静态工程健壮性（纯代码）", sc.d4_robustness_10, 10, sc.d4_detail, "#14B8A6"),
                _bar_html("D5 业务逻辑与抽象巧思（大模型）", sc.d5_llm_30, 30, sc.d5_detail, "#8B5CF6"),
            ]
        )

        llm_rubric_html = (
            f"""
            <ul class="rubric-list">
              <li><strong>内聚性 ({feat.llm_cohesion_12}/12)：</strong>{html.escape(feat.llm_cohesion_reason)}</li>
              <li><strong>泛化巧思 ({feat.llm_abstraction_10}/10)：</strong>{html.escape(feat.llm_abstraction_reason)}</li>
              <li><strong>逻辑可读 ({feat.llm_readability_8}/8)：</strong>{html.escape(feat.llm_readability_reason)}</li>
            </ul>
            """
            if sc.gate0_passed
            else f'<div class="reject-box"><strong>Gate 0 硬门禁拦截明细：</strong><br>'
            + "<br>".join(f"✗ {html.escape(x)}" for x in sc.gate0_failures)
            + "</div>"
        )

        weak_html = (
            '<div class="weak-box"><strong>整改与拆分建议：</strong>'
            + "；".join(html.escape(w) for w in sc.weakness_hints)
            + "</div>"
            if (sc.gate0_passed and sc.weakness_hints)
            else ""
        )

        card = f"""
        <section class="cbb-card {grade_cls}" data-id="{html.escape(feat.cbb_id)}">
          <div class="card-top">
            <label class="chk-wrap">
              <input type="checkbox" class="cbb-check" data-id="{html.escape(feat.cbb_id)}" {checked_attr} onchange="updateCount()">
              <span>批准送入 MCP</span>
            </label>
            <div class="title-wrap">
              <div class="grade-line">
                <span class="grade-badge badge-{sc.grade.lower()}">{html.escape(sc.grade_label)}</span>
                <span class="bench-pill">标杆择优分(D3+D4+D5): {sc.benchmark_quality_55} / 55</span>
              </div>
              <h2>{html.escape(feat.cbb_id)} · {html.escape(feat.cbb_name)}</h2>
              <p>{html.escape(feat.business_desc)}</p>
            </div>
            <div class="score-dial dial-{sc.grade.lower()}">
              <strong>{sc.total_100}</strong>
              <span>总分 / 100</span>
            </div>
          </div>

          <div class="flow-strip">{steps_html}</div>

          <div class="card-grid">
            <div class="bars-col">
              <h3>5 大维度得分拆解（确定性 {sc.deterministic_70}/70 + 语义 {sc.d5_llm_30}/30）</h3>
              {bars}
            </div>
            <div class="meta-col">
              <h3>大模型 3 项 Rubric 评语 / 门禁判定</h3>
              {llm_rubric_html}
              {weak_html}
              <div class="io-line">
                <div><strong>入参 ({len(feat.input_args_brief)})：</strong><code>{html.escape(', '.join(feat.input_args_brief))}</code></div>
                <div><strong>出参 ({len(feat.output_args_brief)})：</strong><code>{html.escape(', '.join(feat.output_args_brief) if feat.output_args_brief else '无')}</code></div>
              </div>
              <div class="edit-line">
                <input type="text" class="edit-name" data-id="{html.escape(feat.cbb_id)}" value="{html.escape(feat.cbb_name)}" title="最终 CBB 名称">
                <input type="text" class="edit-note" data-id="{html.escape(feat.cbb_id)}" placeholder="人工审核意见（可选）">
              </div>
            </div>
          </div>
        </section>
        """
        if sc.grade in {"S", "A", "B"}:
            active_cards.append(card)
        else:
            collapsed_cards.append(card)

    payload_for_js = [
        {"feature": dataclasses.asdict(f), "score": dataclasses.asdict(s)} for f, s in scored_items
    ]

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Step 3 CBB 智能打分与分级审核工作台（V2.3 范例）</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; padding-bottom: 92px; font-family: "Microsoft YaHei", "PingFang SC", system-ui, sans-serif; background: #F1F5F9; color: #0F172A; }}
  .header {{ background: linear-gradient(135deg, #0F172A, #1E3A8A); color: #FFF; padding: 22px 32px; }}
  .header h1 {{ margin: 0 0 6px 0; font-size: 21px; }}
  .header p {{ margin: 0; color: #CBD5E1; font-size: 13px; }}
  .kpi-row {{ display: flex; gap: 14px; padding: 16px 32px 6px 32px; flex-wrap: wrap; }}
  .kpi {{ flex: 1; min-width: 150px; background: #FFF; border: 1px solid #E2E8F0; border-radius: 10px; padding: 12px 16px; }}
  .kpi span {{ display: block; font-size: 12px; color: #64748B; }}
  .kpi strong {{ font-size: 22px; }}
  .k-s strong {{ color: #059669; }} .k-a strong {{ color: #2563EB; }} .k-b strong {{ color: #D97706; }} .k-c strong {{ color: #DC2626; }}
  .wrap {{ padding: 14px 32px; display: flex; flex-direction: column; gap: 18px; }}
  .cbb-card {{ background: #FFF; border-radius: 12px; border: 1px solid #CBD5E1; overflow: hidden; box-shadow: 0 2px 6px rgba(15,23,42,0.05); }}
  .grade-s {{ border-left: 7px solid #10B981; }}
  .grade-a {{ border-left: 7px solid #3B82F6; }}
  .grade-b {{ border-left: 7px solid #F59E0B; }}
  .grade-c, .grade-reject {{ border-left: 7px solid #EF4444; opacity: 0.9; }}
  .card-top {{ display: flex; align-items: center; gap: 16px; padding: 16px 20px; background: #F8FAFC; border-bottom: 1px solid #E2E8F0; flex-wrap: wrap; }}
  .chk-wrap {{ display: flex; align-items: center; gap: 8px; background: #EFF6FF; border: 1px solid #BFDBFE; padding: 8px 12px; border-radius: 8px; font-weight: 700; font-size: 13px; color: #1D4ED8; cursor: pointer; }}
  .chk-wrap input {{ width: 17px; height: 17px; cursor: pointer; }}
  .title-wrap {{ flex: 1; min-width: 280px; }}
  .title-wrap h2 {{ margin: 6px 0 4px 0; font-size: 17px; }}
  .title-wrap p {{ margin: 0; font-size: 12.5px; color: #475569; }}
  .grade-line {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
  .grade-badge {{ padding: 3px 10px; border-radius: 999px; font-size: 12px; font-weight: 700; }}
  .badge-s {{ background: #DCFCE7; color: #166534; }}
  .badge-a {{ background: #DBEAFE; color: #1E40AF; }}
  .badge-b {{ background: #FEF3C7; color: #92400E; }}
  .badge-c, .badge-reject {{ background: #FEE2E2; color: #991B1B; }}
  .bench-pill {{ background: #F1F5F9; color: #334155; border: 1px solid #CBD5E1; padding: 2px 8px; border-radius: 6px; font-size: 11.5px; font-weight: 600; }}
  .score-dial {{ min-width: 82px; text-align: center; padding: 8px 12px; border-radius: 10px; }}
  .score-dial strong {{ display: block; font-size: 26px; line-height: 1.1; }}
  .score-dial span {{ font-size: 11px; }}
  .dial-s {{ background: #ECFDF5; color: #047857; border: 1.5px solid #6EE7B7; }}
  .dial-a {{ background: #EFF6FF; color: #1D4ED8; border: 1.5px solid #93C5FD; }}
  .dial-b {{ background: #FFFBEB; color: #B45309; border: 1.5px solid #FCD34D; }}
  .dial-c, .dial-reject {{ background: #FEF2F2; color: #B91C1C; border: 1.5px solid #FCA5A5; }}
  .flow-strip {{ padding: 10px 20px; border-bottom: 1px dashed #E2E8F0; display: flex; flex-wrap: wrap; gap: 8px; align-items: center; font-size: 12px; color: #94A3B8; }}
  .step-pill {{ padding: 4px 9px; border-radius: 6px; font-weight: 600; font-size: 12px; }}
  .pill-common {{ background: #ECFDF5; color: #065F46; border: 1px solid #6EE7B7; }}
  .pill-branch {{ background: #FEFCE8; color: #854D0E; border: 1px dashed #FACC15; }}
  .pill-conflict {{ background: #FEF2F2; color: #991B1B; border: 1px dashed #FCA5A5; }}
  .card-grid {{ display: grid; grid-template-columns: 1fr 1.1fr; gap: 20px; padding: 16px 20px; }}
  @media (max-width: 920px) {{ .card-grid {{ grid-template-columns: 1fr; }} }}
  h3 {{ margin: 0 0 10px 0; font-size: 13.5px; color: #1E293B; border-left: 3px solid #2563EB; padding-left: 8px; }}
  .bar-row {{ margin-bottom: 10px; }}
  .bar-head {{ display: flex; justify-content: space-between; font-size: 12px; margin-bottom: 3px; }}
  .bar-track {{ height: 8px; background: #E2E8F0; border-radius: 999px; overflow: hidden; }}
  .bar-fill {{ height: 100%; border-radius: 999px; }}
  .bar-detail {{ font-size: 11px; color: #64748B; margin-top: 2px; }}
  .rubric-list {{ margin: 0 0 12px 0; padding-left: 18px; font-size: 12.5px; color: #334155; line-height: 1.65; }}
  .reject-box {{ background: #FEF2F2; border: 1px solid #FECACA; color: #991B1B; padding: 10px 12px; border-radius: 8px; font-size: 12.5px; margin-bottom: 12px; line-height: 1.6; }}
  .weak-box {{ background: #FFFBEB; border: 1px solid #FDE68A; color: #92400E; padding: 8px 12px; border-radius: 8px; font-size: 12px; margin-bottom: 12px; }}
  .io-line {{ background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 8px 10px; font-size: 12px; line-height: 1.7; margin-bottom: 10px; }}
  .edit-line {{ display: flex; gap: 8px; flex-wrap: wrap; }}
  .edit-line input {{ flex: 1; min-width: 180px; padding: 7px 10px; border: 1px solid #CBD5E1; border-radius: 6px; font-size: 12px; }}
  .low-drawer {{ background: #FFF; border: 1px dashed #CBD5E1; border-radius: 10px; padding: 12px 18px; }}
  .low-drawer summary {{ cursor: pointer; font-weight: 700; color: #64748B; font-size: 13.5px; }}
  .low-inner {{ margin-top: 14px; display: flex; flex-direction: column; gap: 14px; }}
  .footer {{ position: fixed; bottom: 0; left: 0; right: 0; background: #0F172A; color: #FFF; padding: 14px 32px; display: flex; justify-content: space-between; align-items: center; box-shadow: 0 -4px 12px rgba(0,0,0,0.18); }}
  .btn {{ border: none; border-radius: 8px; padding: 10px 18px; font-size: 13.5px; font-weight: 700; cursor: pointer; margin-left: 10px; }}
  .btn-ok {{ background: #10B981; color: #FFF; }} .btn-sub {{ background: #334155; color: #FFF; }}
</style>
</head>
<body>
  <header class="header">
    <h1>Step 3 CBB 智能打分与 S/A/B/C 分级审核工作台（V2.3 范例）</h1>
    <p>评分体系：Gate 0 四条一票否决硬门禁 + 70 分确定性代码计算 + 30 分大模型三项 Rubric 评审 ｜ 卡片已按总分自动降序排列</p>
  </header>

  <div class="kpi-row">
    <div class="kpi k-s"><span>S 级金牌标杆 (90~100)</span><strong>{cnt_s} 个</strong></div>
    <div class="kpi k-a"><span>A 级优质标准 (75~89)</span><strong>{cnt_a} 个</strong></div>
    <div class="kpi k-b"><span>B 级待微调 (60~74)</span><strong>{cnt_b} 个</strong></div>
    <div class="kpi k-c"><span>C 级 / 门禁拦截 (已折叠)</span><strong>{cnt_low} 个</strong></div>
  </div>

  <main class="wrap">
    {''.join(active_cards)}
    <details class="low-drawer">
      <summary>展开查看已自动折叠的低分 C 级与 Gate 0 拦截项（共 {len(collapsed_cards)} 个）</summary>
      <div class="low-inner">{''.join(collapsed_cards)}</div>
    </details>
  </main>

  <footer class="footer">
    <div id="selTxt">当前已勾选 <strong>{default_checked}</strong> 个高分 CBB 准备送入 Step 4 ATE MCP</div>
    <div>
      <button class="btn btn-sub" onclick="copyJson()">复制决策 JSON</button>
      <button class="btn btn-ok" onclick="exportJson()">一键导出 approved_cbbs.json</button>
    </div>
  </footer>

<script>
const ITEMS = {json.dumps(payload_for_js, ensure_ascii=False)};
function updateCount() {{
  const n = document.querySelectorAll('.cbb-check:checked').length;
  document.getElementById('selTxt').innerHTML = `当前已勾选 <strong>${{n}}</strong> 个高分 CBB 准备送入 Step 4 ATE MCP`;
}}
function collectPayload() {{
  const approved = [];
  document.querySelectorAll('.cbb-check:checked').forEach(cb => {{
    const id = cb.dataset.id;
    const obj = ITEMS.find(x => x.feature.cbb_id === id);
    approved.push({{
      cbb_id: id,
      final_cbb_name: document.querySelector(`.edit-name[data-id="${{id}}"]`).value.trim(),
      reviewer_note: document.querySelector(`.edit-note[data-id="${{id}}"]`).value.trim(),
      total_score: obj.score.total_100,
      grade: obj.score.grade,
      benchmark_quality_55: obj.score.benchmark_quality_55,
      source_scripts: obj.feature.source_scripts,
      input_args: obj.feature.input_args_brief,
      output_args: obj.feature.output_args_brief
    }});
  }});
  return {{ schema_version: "2.3-scored", exported_at: new Date().toISOString(), approved_count: approved.length, approved_cbbs: approved }};
}}
function exportJson() {{
  const blob = new Blob([JSON.stringify(collectPayload(), null, 2)], {{ type: 'application/json;charset=utf-8' }});
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = 'approved_cbbs.json'; a.click();
}}
function copyJson() {{
  navigator.clipboard.writeText(JSON.stringify(collectPayload(), null, 2)).then(() => alert('已复制审核决策 JSON'));
}}
</script>
</body>
</html>
"""
    out_path.write_text(page, encoding="utf-8")


def main() -> None:
    t0 = time.perf_counter()
    out_dir = pathlib.Path(__file__).parent / "outputs"
    out_dir.mkdir(exist_ok=True)

    scored = build_demo_candidates()
    html_path = out_dir / "step3_cbb_review_v23_scored.html"
    render_v23_scored_html(scored, html_path)

    summary_path = out_dir / "cbb_scoring_summary.json"
    summary_payload = [
        {
            "cbb_id": f.cbb_id,
            "cbb_name": f.cbb_name,
            "grade": s.grade,
            "total_100": s.total_100,
            "deterministic_70": s.deterministic_70,
            "llm_semantic_30": s.d5_llm_30,
            "benchmark_quality_55": s.benchmark_quality_55,
            "default_approved": s.default_approved,
            "breakdown": {
                "D1_reuse_30": s.d1_reuse_30,
                "D2_granularity_15": s.d2_granularity_15,
                "D3_interface_15": s.d3_interface_15,
                "D4_robustness_10": s.d4_robustness_10,
                "D5_llm_30": s.d5_llm_30,
            },
            "weakness_hints": s.weakness_hints,
        }
        for f, s in scored
    ]
    summary_path.write_text(json.dumps(summary_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    elapsed = (time.perf_counter() - t0) * 1000.0
    print(f"[V2.3 评分引擎运行完毕] 耗时={elapsed:.2f} ms")
    for f, s in scored:
        print(f"  - [{s.grade:<6}] {s.total_100:>3}/100 (确定性 {s.deterministic_70}/70 + 语义 {s.d5_llm_30}/30 | 标杆质量 {s.benchmark_quality_55}/55) | {f.cbb_name}")
    print(f"  - 生成分页排序 HTML : {html_path.name}")


if __name__ == "__main__":
    main()
