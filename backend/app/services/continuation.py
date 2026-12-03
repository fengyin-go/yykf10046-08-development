"""复核续办联领域服务。

把“人工复核提交改类意见 → 固化提交时引用的归因证据 → 签发纠错凭据 →
异地反馈工作台领取并离线办理 → 预测端更正证据 → 重新联网回交 →
纠错详情页核对实际位置并补齐签收 → 从原单唯一确认采用”这条断线/恢复
链路做成可持久化、可重放的领域流程。

状态口径：
- 续办状态（对专员可见）只有三种：``有效`` / ``待重新核对`` / ``已办结``。
- 一次复核（同一改类决定）同时只允许存在一份 ``有效`` 纠错凭据。
- 同一凭据的确认采用只允许成功一次（ Exactly-once ）。
- 凭据与案件/决定绑定，跨案代办一律拒绝并留痕、可查待办原因。

数据与 ``app.store`` 共用同一个 sqlite 文件，单独一张 JSON 文档表，
所有变更在 ``BEGIN IMMEDIATE`` 事务内完成。
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from app.store import store

# ---------------------------------------------------------------------------
# 常量与口径
# ---------------------------------------------------------------------------

STATUS_VALID = "有效"
STATUS_RECHECK = "待重新核对"
STATUS_DONE = "已办结"

CLAIM_NONE = "未领取"
CLAIM_TAKEN = "已领取"
CLAIM_SIGNED = "已签收"

CRED_VALID = "有效"
CRED_USED = "已使用"
CRED_INVALID = "已失效"

SYNC_NONE = "无"
SYNC_QUEUED = "离线待回交"
SYNC_SUBMITTED = "已回交"

DECISION_RECEIVED = "已接收"
DECISION_EFFECTIVE = "已生效"
DECISION_WITHDRAWN = "已撤回"

CATEGORY_OPTIONS = ["物流", "商品质量", "服务态度", "配送延误", "包裹丢失", "仓储作业", "其他"]

DEFAULT_WORKSTATION = {
    "workstation_id": "WB-XD-HD02",
    "workstation_name": "异地反馈工作台·华东二组",
}

# 初始链路：专员提交后断线；异地工作台回交链路暂断（但中心服务始终可达，
# 因为“已收到的决定/回执”必须在任何恢复后可查）；预测库在线，预测端可更正。
DEFAULT_LINKS: dict[str, dict[str, Any]] = {
    "specialist": {"label": "专员提交链路", "online": False},
    "prediction": {"label": "预测库·证据服务", "online": True},
    "workstation": {"label": "异地工作台·回交链路", "online": False},
}


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _deep_copy(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False))


# ---------------------------------------------------------------------------
# 演示场景种子：严格对应需求叙述中的人、单、证据与断点
# ---------------------------------------------------------------------------

def _evidence(
    evidence_id: str,
    quote: str,
    explanation: str,
    category_hint: str,
    weight: float,
    version: int = 1,
) -> dict[str, Any]:
    return {
        "evidence_id": evidence_id,
        "quote": quote,
        "explanation": explanation,
        "category_hint": category_hint,
        "weight": weight,
        "version": version,
    }


def seed_doc() -> dict[str, Any]:
    """构造 S11 验收场景的初始文档。

    主案 XTB-2026-0001 停在“专员已归为物流并提交后断线、异地工作台已
    从队列领走、回交链路暂断”的位置；证据更正与后续回交/签收/确认由
    验收流程逐步驱动。另设从未领取且凭据失效的 XTB-2026-0002（用于区分
    办理资格）和另一案件 XTB-2026-0003（用于跨案凭据拒绝），以及一张
    尚无决定的原单 CASE-NEW-04（用于“按原单提交后断网再查”）。
    """
    cases = [
        {
            "case_no": "CASE-LOGI-01",
            "title": "洗衣液到货渗漏·运输破损争议",
            "channel": "电商工单",
            "received_at": "2026-12-01 14:20:00",
            "description": "客户投诉购买的洗衣液到货时瓶盖松动、液体渗漏并污染同箱商品；"
            "客户认为是商品包装质量问题，物流交接照片显示外箱一角有挤压凹痕。",
            "effective_category": None,
        },
        {
            "case_no": "CASE-STALE-02",
            "title": "生鲜水果到货变质·冷链争议",
            "channel": "客服热线",
            "received_at": "2026-12-02 09:10:00",
            "description": "客户收到的生鲜水果大面积变质，称配送途中冷链温控记录中断约六小时；"
            "模型最初按商品品质问题归因。",
            "effective_category": None,
        },
        {
            "case_no": "CASE-OTHER-03",
            "title": "充电数据线接口外皮开裂",
            "channel": "APP 反馈",
            "received_at": "2026-12-02 16:45:00",
            "description": "用户反馈充电线使用两周后接口处外皮开裂，要求售后更换；"
            "预测初判为物流装卸导致，复核认为属商品耐弯折质量问题。",
            "effective_category": None,
        },
        {
            "case_no": "CASE-NEW-04",
            "title": "仓储拣货错发规格商品",
            "channel": "仓内工单",
            "received_at": "2026-12-03 08:30:00",
            "description": "仓库反馈订单发出的商品规格与下单不符，拣货记录指向错误库位取货，"
            "尚无人工改类决定。",
            "effective_category": None,
        },
    ]

    predictions = [
        {
            "id": 1,
            "prediction_no": "PRED-LOGI-01",
            "case_no": "CASE-LOGI-01",
            "predicted_category": "商品质量",
            "confidence": "0.61",
            "model_version": "attr-model-v3.2",
            "evidence_version": 1,
            "evidence": [
                _evidence(
                    "EV-L01",
                    "瓶盖密封不良，洗衣液从瓶口渗出",
                    "模型原归因：瓶盖密封工艺缺陷导致渗漏，属商品质量问题",
                    "商品质量",
                    0.72,
                ),
                _evidence(
                    "EV-L02",
                    "外箱一角有明显挤压凹痕，面单标注易碎品",
                    "辅助特征：运输挤压可致瓶盖受力松动，但 v1 模型权重低于质量特征",
                    "物流",
                    0.34,
                ),
                _evidence(
                    "EV-L03",
                    "开箱时液体已污染纸箱内其他商品",
                    "渗漏后果描述，不直接区分责任环节",
                    "其他",
                    0.12,
                ),
            ],
            "evidence_versions": [
                {
                    "version": 1,
                    "changed_at": "2026-12-02 20:00:00",
                    "note": "预测模型 v3.2 初次归因解释",
                    "items": [],  # 首次版本即当前 evidence 的 v1 内容
                }
            ],
        },
        {
            "id": 2,
            "prediction_no": "PRED-STALE-02",
            "case_no": "CASE-STALE-02",
            "predicted_category": "商品质量",
            "confidence": "0.58",
            "model_version": "attr-model-v3.2",
            "evidence_version": 2,
            "evidence": [
                _evidence(
                    "EV-S2-01",
                    "冷链车温度记录在运输中段中断 6 小时，厢温升至 18℃",
                    "预测端更正（v2）：温控中断导致生鲜变质，归因应为物流冷链断链",
                    "物流",
                    0.81,
                    version=2,
                ),
                _evidence(
                    "EV-S2-02",
                    "水果到货时包装完好但果实软化出汁",
                    "v1 原解释：商品本身成熟度不足/品质缺陷；v2 复核认为是高温加速变质",
                    "商品质量",
                    0.41,
                    version=2,
                ),
            ],
            "evidence_versions": [
                {
                    "version": 1,
                    "changed_at": "2026-12-02 21:00:00",
                    "note": "预测模型 v3.2 初次归因解释",
                    "items": [
                        _evidence(
                            "EV-S2-01",
                            "冷链车温度记录存在缺口",
                            "v1 解释：温控记录缺口与变质无明确因果，按商品品质归因",
                            "商品质量",
                            0.3,
                            version=1,
                        ),
                        _evidence(
                            "EV-S2-02",
                            "水果到货时包装完好但果实软化出汁",
                            "v1 解释：商品本身成熟度不足/品质缺陷",
                            "商品质量",
                            0.66,
                            version=1,
                        ),
                    ],
                },
                {
                    "version": 2,
                    "changed_at": "2026-12-03 09:50:00",
                    "note": "预测端更正原解释：补入冷链中断因果，证据整体替换为 v2",
                    "items": [],
                },
            ],
        },
        {
            "id": 3,
            "prediction_no": "PRED-OTHER-03",
            "case_no": "CASE-OTHER-03",
            "predicted_category": "物流",
            "confidence": "0.55",
            "model_version": "attr-model-v3.2",
            "evidence_version": 1,
            "evidence": [
                _evidence(
                    "EV-O3-01",
                    "数据线接口外皮在弯折处开裂，内部线芯外露",
                    "模型归因：运输挤压导致外皮破损，倾向物流环节",
                    "物流",
                    0.57,
                ),
                _evidence(
                    "EV-O3-02",
                    "用户正常使用两周，无托运/摔碰描述",
                    "反向特征：缺乏运输破损证据，更符合耐弯折工艺质量问题",
                    "商品质量",
                    0.49,
                ),
            ],
            "evidence_versions": [
                {"version": 1, "changed_at": "2026-12-02 18:00:00", "note": "预测模型 v3.2 初次归因解释", "items": []}
            ],
        },
        {
            "id": 4,
            "prediction_no": "PRED-NEW-04",
            "case_no": "CASE-NEW-04",
            "predicted_category": "商品质量",
            "confidence": "0.63",
            "model_version": "attr-model-v3.2",
            "evidence_version": 1,
            "evidence": [
                _evidence(
                    "EV-N4-01",
                    "拣货单规格为 A，货架标签与实物标签不一致",
                    "模型归因：商品规格标注错误，属商品信息/质量问题",
                    "商品质量",
                    0.6,
                ),
                _evidence(
                    "EV-N4-02",
                    "仓内监控显示拣货员从 B 库位取货后扫描 A 单",
                    "作业证据：错误库位取货导致错发，属仓储物流作业环节",
                    "物流",
                    0.68,
                ),
            ],
            "evidence_versions": [
                {"version": 1, "changed_at": "2026-12-03 08:35:00", "note": "预测模型 v3.2 初次归因解释", "items": []}
            ],
        },
    ]

    decisions = [
        {
            "id": 1,
            "decision_no": "DEC-2026-0001",
            "slip_id": 1,
            "review_no": "REV-2026-0001",
            "case_no": "CASE-LOGI-01",
            "prediction_no": "PRED-LOGI-01",
            "specialist": "周敏",
            "specialist_id": "RV-1024",
            "category": "物流",
            "opinion": (
                "复核意见：外箱挤压凹痕与瓶盖受力松动、渗漏位置相互印证，"
                "渗漏发生在运输途中，应改归「物流」（运输破损）。"
                "提交时实际引用归因证据 EV-L02（外箱挤压）与 EV-L01（渗漏现象及 v1 解释），"
                "按提交时 v1 内容固化。"
            ),
            "submitted_at": "2026-12-03 09:05:12",
            "status": DECISION_RECEIVED,
            "effective_category": None,
            "evidence_version_at_submit": 1,
            "cited_evidence_ids": ["EV-L01", "EV-L02"],
            "cited_evidence": _deep_copy([
                _evidence(
                    "EV-L01",
                    "瓶盖密封不良，洗衣液从瓶口渗出",
                    "模型原归因：瓶盖密封工艺缺陷导致渗漏，属商品质量问题",
                    "商品质量",
                    0.72,
                ),
                _evidence(
                    "EV-L02",
                    "外箱一角有明显挤压凹痕，面单标注易碎品",
                    "辅助特征：运输挤压可致瓶盖受力松动，但 v1 模型权重低于质量特征",
                    "物流",
                    0.34,
                ),
            ]),
            "receipt_no": "RCV-2026-0001",
        },
        {
            "id": 2,
            "decision_no": "DEC-2026-0002",
            "slip_id": 2,
            "review_no": "REV-2026-0002",
            "case_no": "CASE-STALE-02",
            "prediction_no": "PRED-STALE-02",
            "specialist": "林芳",
            "specialist_id": "RV-1031",
            "category": "物流",
            "opinion": (
                "复核意见：冷链温控中断与水果变质时间吻合，改归「物流」（冷链断链）。"
                "提交时引用 v1 证据 EV-S2-01、EV-S2-02，按当时解释固化。"
            ),
            "submitted_at": "2026-12-03 09:20:44",
            "status": DECISION_RECEIVED,
            "effective_category": None,
            "evidence_version_at_submit": 1,
            "cited_evidence_ids": ["EV-S2-01", "EV-S2-02"],
            "cited_evidence": _deep_copy([
                _evidence(
                    "EV-S2-01",
                    "冷链车温度记录存在缺口",
                    "v1 解释：温控记录缺口与变质无明确因果，按商品品质归因",
                    "商品质量",
                    0.3,
                    version=1,
                ),
                _evidence(
                    "EV-S2-02",
                    "水果到货时包装完好但果实软化出汁",
                    "v1 解释：商品本身成熟度不足/品质缺陷",
                    "商品质量",
                    0.66,
                    version=1,
                ),
            ]),
            "receipt_no": "RCV-2026-0002",
        },
        {
            "id": 3,
            "decision_no": "DEC-2026-0003",
            "slip_id": 3,
            "review_no": "REV-2026-0003",
            "case_no": "CASE-OTHER-03",
            "prediction_no": "PRED-OTHER-03",
            "specialist": "陈磊",
            "specialist_id": "RV-1047",
            "category": "商品质量",
            "opinion": (
                "复核意见：无托运摔碰证据，正常使用两周后接口弯折处开裂，"
                "属耐弯折工艺缺陷，改归「商品质量」。提交时引用 EV-O3-02、EV-O3-01。"
            ),
            "submitted_at": "2026-12-03 08:40:05",
            "status": DECISION_RECEIVED,
            "effective_category": None,
            "evidence_version_at_submit": 1,
            "cited_evidence_ids": ["EV-O3-01", "EV-O3-02"],
            "cited_evidence": _deep_copy([
                _evidence(
                    "EV-O3-01",
                    "数据线接口外皮在弯折处开裂，内部线芯外露",
                    "模型归因：运输挤压导致外皮破损，倾向物流环节",
                    "物流",
                    0.57,
                ),
                _evidence(
                    "EV-O3-02",
                    "用户正常使用两周，无托运/摔碰描述",
                    "反向特征：缺乏运输破损证据，更符合耐弯折工艺质量问题",
                    "商品质量",
                    0.49,
                ),
            ]),
            "receipt_no": "RCV-2026-0003",
        },
    ]

    slips = [
        {
            "id": 1,
            "slip_no": "XTB-2026-0001",
            "decision_id": 1,
            "case_no": "CASE-LOGI-01",
            "prediction_no": "PRED-LOGI-01",
            "title": "洗衣液渗漏改类「物流」续办联",
            "recheck_required": False,
            "evidence_recheck": None,
            "claim_state": CLAIM_TAKEN,
            "claim_id": 1,
            "credential_id": 1,
            "sync_state": SYNC_NONE,
            "workstation_result": None,
            "confirmed_at": None,
            "confirm_receipt_no": None,
            "last_denial": None,
            "created_at": "2026-12-03 09:05:12",
            "updated_at": "2026-12-03 09:13:02",
        },
        {
            "id": 2,
            "slip_no": "XTB-2026-0002",
            "decision_id": 2,
            "case_no": "CASE-STALE-02",
            "prediction_no": "PRED-STALE-02",
            "title": "生鲜变质改类「物流」·证据替换未领取",
            "recheck_required": True,
            "evidence_recheck": None,
            "claim_state": CLAIM_NONE,
            "claim_id": None,
            "credential_id": 2,
            "sync_state": SYNC_NONE,
            "workstation_result": None,
            "confirmed_at": None,
            "confirm_receipt_no": None,
            "last_denial": None,
            "created_at": "2026-12-03 09:20:44",
            "updated_at": "2026-12-03 10:02:10",
        },
        {
            "id": 3,
            "slip_no": "XTB-2026-0003",
            "decision_id": 3,
            "case_no": "CASE-OTHER-03",
            "prediction_no": "PRED-OTHER-03",
            "title": "数据线开裂改类「商品质量」·另一案件",
            "recheck_required": False,
            "evidence_recheck": None,
            "claim_state": CLAIM_NONE,
            "claim_id": None,
            "credential_id": None,
            "sync_state": SYNC_NONE,
            "workstation_result": None,
            "confirmed_at": None,
            "confirm_receipt_no": None,
            "last_denial": None,
            "created_at": "2026-12-03 08:40:05",
            "updated_at": "2026-12-03 08:40:05",
        },
    ]

    credentials = [
        {
            "id": 1,
            "code": "CRED-2026-0001",
            "decision_id": 1,
            "slip_id": 1,
            "case_no": "CASE-LOGI-01",
            "status": CRED_VALID,
            "evidence_version": 1,
            "basis": "按提交时引用证据 v1 签发",
            "issued_at": "2026-12-03 09:06:03",
            "issued_by": "复核续办联",
            "used_at": None,
            "invalid_reason": None,
        },
        {
            "id": 2,
            "code": "CRED-2026-0002",
            "decision_id": 2,
            "slip_id": 2,
            "case_no": "CASE-STALE-02",
            "status": CRED_INVALID,
            "evidence_version": 1,
            "basis": "按提交时引用证据 v1 签发",
            "issued_at": "2026-12-03 09:21:10",
            "issued_by": "复核续办联",
            "used_at": None,
            "invalid_reason": "归因证据已由 v1 替换为 v2，且该事项从未被工作台领取，凭据绑定的证据版本失效",
        },
    ]

    claims = [
        {
            "id": 1,
            "claim_no": "CLAIM-2026-0001",
            "slip_id": 1,
            "decision_id": 1,
            "workstation_id": DEFAULT_WORKSTATION["workstation_id"],
            "workstation_name": DEFAULT_WORKSTATION["workstation_name"],
            "claimed_at": "2026-12-03 09:12:40",
            "state": CLAIM_TAKEN,
            "signed_at": None,
            "sign_receipt_no": None,
        }
    ]

    receipts = [
        {
            "id": 1,
            "receipt_no": "RCV-2026-0001",
            "kind": "提交回执",
            "ref_type": "decision",
            "ref_id": 1,
            "slip_id": 1,
            "decision_id": 1,
            "title": "改类决定 DEC-2026-0001 已接收（类别：物流），引用证据快照已固化",
            "issued_at": "2026-12-03 09:05:12",
            "status": "有效可查",
        },
        {
            "id": 2,
            "receipt_no": "RCV-2026-0002",
            "kind": "提交回执",
            "ref_type": "decision",
            "ref_id": 2,
            "slip_id": 2,
            "decision_id": 2,
            "title": "改类决定 DEC-2026-0002 已接收（类别：物流），引用证据快照已固化",
            "issued_at": "2026-12-03 09:20:44",
            "status": "有效可查",
        },
        {
            "id": 3,
            "receipt_no": "RCV-2026-0003",
            "kind": "提交回执",
            "ref_type": "decision",
            "ref_id": 3,
            "slip_id": 3,
            "decision_id": 3,
            "title": "改类决定 DEC-2026-0003 已接收（类别：商品质量），引用证据快照已固化",
            "issued_at": "2026-12-03 08:40:05",
            "status": "有效可查",
        },
    ]

    events = [
        {"id": 1, "at": "2026-12-03 09:05:12", "slip_id": 1, "type": "decision_submitted",
         "actor": "周敏（RV-1024）",
         "text": "专员按原单 PRED-LOGI-01 提交改类意见：预测类别「商品质量」→ 改类「物流」；实际引用 EV-L01、EV-L02 的 v1 归因解释并固化为提交时证据快照；生成提交回执 RCV-2026-0001。"},
        {"id": 2, "at": "2026-12-03 09:05:20", "slip_id": 1, "type": "specialist_disconnected",
         "actor": "系统",
         "text": "专员提交后终端断线；改类决定与回执已落库持久化，断线恢复后仍可按续办联查询。"},
        {"id": 3, "at": "2026-12-03 09:06:03", "slip_id": 1, "type": "credential_issued",
         "actor": "复核续办联",
         "text": "一次复核对同一决定 DEC-2026-0001 签发唯一一份有效纠错凭据 CRED-2026-0001，绑定案件 CASE-LOGI-01 与证据 v1。"},
        {"id": 4, "at": "2026-12-03 09:12:40", "slip_id": 1, "type": "claimed",
         "actor": DEFAULT_WORKSTATION["workstation_name"],
         "text": "异地反馈工作台从案件队列领走本次改类 XTB-2026-0001，领取单 CLAIM-2026-0001。"},
        {"id": 5, "at": "2026-12-03 09:13:02", "slip_id": 1, "type": "prediction_link_unreachable",
         "actor": DEFAULT_WORKSTATION["workstation_name"],
         "text": "工作台暂时连不上预测库，无法读取最新证据；改用续办联中提交时固化的归因证据快照离线办理。"},
        {"id": 6, "at": "2026-12-03 09:20:44", "slip_id": 2, "type": "decision_submitted",
         "actor": "林芳（RV-1031）",
         "text": "专员提交改类意见 DEC-2026-0002：CASE-STALE-02 改类「物流」，固化 v1 证据快照；回执 RCV-2026-0002。"},
        {"id": 7, "at": "2026-12-03 09:21:10", "slip_id": 2, "type": "credential_issued",
         "actor": "复核续办联",
         "text": "为 DEC-2026-0002 签发纠错凭据 CRED-2026-0002。"},
        {"id": 8, "at": "2026-12-03 09:50:00", "slip_id": 2, "type": "evidence_corrected",
         "actor": "预测端",
         "text": "预测端更正原解释：PRED-STALE-02 归因证据由 v1 整体替换为 v2（补入冷链中断因果）；DEC-2026-0002 提交时引用的 v1 快照保持不变。"},
        {"id": 9, "at": "2026-12-03 10:02:10", "slip_id": 2, "type": "reconcile_unclaimed_stale",
         "actor": "纠错详情页·核对",
         "text": "重连后核对原请求实际位置：该改类从未被领取；凭据 CRED-2026-0002 对应证据版本已失效，事项退回「待重新核对」，等待专员重新核对。"},
        {"id": 10, "at": "2026-12-03 08:40:05", "slip_id": 3, "type": "decision_submitted",
         "actor": "陈磊（RV-1047）",
         "text": "专员提交改类意见 DEC-2026-0003：CASE-OTHER-03 改类「商品质量」，固化 v1 证据快照；回执 RCV-2026-0003；尚未签发纠错凭据。"},
    ]

    return {
        "seq": {
            "slip": 3,
            "decision": 3,
            "credential": 2,
            "claim": 1,
            "receipt": 3,
            "event": 10,
            "attempt": 0,
        },
        "links": _deep_copy(DEFAULT_LINKS),
        "category_options": list(CATEGORY_OPTIONS),
        "cases": cases,
        "predictions": predictions,
        "decisions": decisions,
        "slips": slips,
        "credentials": credentials,
        "claims": claims,
        "receipts": receipts,
        "events": events,
        "access_attempts": [],
    }


# ---------------------------------------------------------------------------
# 领域服务
# ---------------------------------------------------------------------------

class ContinuationService:
    """续办联工作流：所有写操作都在一个 sqlite 事务里改完整份 JSON 文档。"""

    TABLE_SQL = """
        CREATE TABLE IF NOT EXISTS continuation_doc (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            data TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path else store.path
        with closing(sqlite3.connect(self.db_path, timeout=10)) as db:
            db.execute(self.TABLE_SQL)
            db.commit()
        self._ensure_seed()

    # ----- 持久化 ---------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path, timeout=10)

    def _read_doc(self, db: sqlite3.Connection) -> dict[str, Any] | None:
        row = db.execute("SELECT data FROM continuation_doc WHERE id = 1").fetchone()
        return json.loads(row[0]) if row else None

    def _write_doc(self, db: sqlite3.Connection, doc: dict[str, Any]) -> None:
        db.execute(
            "INSERT INTO continuation_doc (id, data, updated_at) VALUES (1, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
            (json.dumps(doc, ensure_ascii=False), now_text()),
        )

    def _ensure_seed(self) -> None:
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            doc = self._read_doc(db)
            if doc is None:
                self._write_doc(db, seed_doc())

    @contextmanager
    def _transaction(self):
        """读取-修改-写回的事务上下文；yield 文档字典，调用方原地修改。"""
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            doc = self._read_doc(db)
            if doc is None:
                doc = seed_doc()
            yield doc
            self._write_doc(db, doc)

    def load(self) -> dict[str, Any]:
        with closing(self._connect()) as db:
            doc = self._read_doc(db)
            return doc if doc is not None else seed_doc()

    def reset(self) -> dict[str, Any]:
        with self._transaction() as doc:
            fresh = seed_doc()
            doc.clear()
            doc.update(fresh)
        return self.overview()

    # ----- 查找辅助 -------------------------------------------------------

    @staticmethod
    def _ref_key(ref: Any) -> str:
        return str(ref if ref is not None else "").strip()

    def find_prediction(self, doc: dict[str, Any], ref: Any) -> dict[str, Any] | None:
        key = self._ref_key(ref)
        if not key:
            return None
        if key.isdigit():
            for row in doc["predictions"]:
                if int(row["id"]) == int(key):
                    return row
        for row in doc["predictions"]:
            if key in (row.get("prediction_no"), row.get("case_no")):
                return row
        for row in doc["cases"]:
            if key == row.get("case_no"):
                for pred in doc["predictions"]:
                    if pred.get("case_no") == key:
                        return pred
        return None

    def find_case(self, doc: dict[str, Any], case_no: str) -> dict[str, Any] | None:
        return next((c for c in doc["cases"] if c.get("case_no") == case_no), None)

    def find_slip(self, doc: dict[str, Any], ref: Any) -> dict[str, Any] | None:
        key = self._ref_key(ref)
        if not key:
            return None
        if key.isdigit():
            slip = next((s for s in doc["slips"] if int(s["id"]) == int(key)), None)
            if slip:
                return slip
        return next((s for s in doc["slips"] if s.get("slip_no") == key), None)

    def find_decision(self, doc: dict[str, Any], ref: Any) -> dict[str, Any] | None:
        key = self._ref_key(ref)
        if not key:
            return None
        if key.isdigit():
            decision = next((d for d in doc["decisions"] if int(d["id"]) == int(key)), None)
            if decision:
                return decision
        return next((d for d in doc["decisions"] if d.get("decision_no") == key), None)

    def find_credential(self, doc: dict[str, Any], code: str) -> dict[str, Any] | None:
        code = (code or "").strip()
        return next((c for c in doc["credentials"] if c.get("code") == code), None)

    def slip_for_decision(self, doc: dict[str, Any], decision: dict[str, Any]) -> dict[str, Any] | None:
        return self.find_slip(doc, decision.get("slip_id"))

    def credential_for_slip(self, doc: dict[str, Any], slip: dict[str, Any]) -> dict[str, Any] | None:
        if slip.get("credential_id") is not None:
            cred = next((c for c in doc["credentials"] if c["id"] == slip["credential_id"]), None)
            if cred:
                return cred
        return next((c for c in doc["credentials"] if c.get("slip_id") == slip["id"]), None)

    def claim_for_slip(self, doc: dict[str, Any], slip: dict[str, Any]) -> dict[str, Any] | None:
        if slip.get("claim_id") is not None:
            claim = next((c for c in doc["claims"] if c["id"] == slip["claim_id"]), None)
            if claim:
                return claim
        return next((c for c in doc["claims"] if c.get("slip_id") == slip["id"]), None)

    def receipts_for_slip(self, doc: dict[str, Any], slip_id: int) -> list[dict[str, Any]]:
        return [r for r in doc["receipts"] if r.get("slip_id") == slip_id]

    def events_for_slip(self, doc: dict[str, Any], slip_id: int) -> list[dict[str, Any]]:
        return sorted(
            (e for e in doc["events"] if e.get("slip_id") == slip_id),
            key=lambda e: e.get("id", 0),
        )

    # ----- 派生口径：续办状态 / 办理资格 / 下一步 --------------------------

    def derive_status(
        self,
        doc: dict[str, Any],
        slip: dict[str, Any],
        decision: dict[str, Any] | None = None,
        prediction: dict[str, Any] | None = None,
        credential: dict[str, Any] | None = None,
    ) -> str:
        if slip.get("confirmed_at") or (decision and decision.get("status") == DECISION_EFFECTIVE):
            return STATUS_DONE
        if slip.get("recheck_required"):
            return STATUS_RECHECK
        decision = decision or self.find_decision(doc, slip.get("decision_id"))
        prediction = prediction or self.find_prediction(doc, slip.get("prediction_no"))
        credential = credential or self.credential_for_slip(doc, slip)
        if slip.get("recheck_required"):
            return STATUS_RECHECK
        drifted = bool(
            decision
            and prediction
            and str(prediction.get("evidence_version")) != str(decision.get("evidence_version_at_submit"))
        )
        if drifted and slip.get("claim_state") == CLAIM_NONE:
            recheck = slip.get("evidence_recheck") or {}
            recheck_covers_current = bool(
                recheck and str(recheck.get("evidence_version")) == str(prediction.get("evidence_version"))
            )
            # 专员已对照现行证据重新核对的，恢复「有效」，等待签发新凭据/领取；
            # 否则只有“与现行证据版本匹配的有效凭据”才能继续，
            # 其余情况回到「待重新核对」。
            if not recheck_covers_current:
                matched_valid = (
                    credential is not None
                    and credential.get("status") == CRED_VALID
                    and str(credential.get("evidence_version")) == str(prediction.get("evidence_version"))
                )
                if not matched_valid:
                    return STATUS_RECHECK
        return STATUS_VALID

    def eligibility(self, status: str, slip: dict[str, Any], claim: dict[str, Any] | None) -> dict[str, Any]:
        if status == STATUS_DONE:
            return {"code": "closed", "label": "已办结", "can_claim": False, "can_confirm": True}
        if slip.get("claim_state") == CLAIM_SIGNED:
            return {"code": "signed", "label": "已领取·已签收", "can_claim": False, "can_confirm": True}
        if slip.get("claim_state") == CLAIM_TAKEN:
            name = (claim or {}).get("workstation_name", "异地反馈工作台")
            return {"code": "claimed", "label": f"已领取（{name}）", "can_claim": False, "can_confirm": True}
        if status == STATUS_RECHECK:
            return {"code": "recheck", "label": "待重新核对·旧凭据失效", "can_claim": False, "can_confirm": False}
        return {"code": "ready", "label": "可领取办理", "can_claim": True, "can_confirm": True}

    def next_step(
        self,
        doc: dict[str, Any],
        slip: dict[str, Any],
        decision: dict[str, Any] | None = None,
        credential: dict[str, Any] | None = None,
        claim: dict[str, Any] | None = None,
    ) -> dict[str, str]:
        status = self.derive_status(doc, slip, decision)
        if status == STATUS_DONE:
            return {
                "action": "已办结",
                "reason": "改类确认已凭唯一有效凭据采用，类别已生效，决定与回执归档可查。",
            }
        if status == STATUS_RECHECK:
            return {
                "action": "专员重新核对现行归因证据",
                "reason": "证据已在提交后替换，且该事项从未被领取、纠错凭据与现行证据版本不匹配，需重新核对后再续办。",
            }
        if slip.get("claim_state") == CLAIM_NONE:
            if credential is None or credential.get("status") != CRED_VALID:
                return {
                    "action": "签发纠错凭据",
                    "reason": "改类决定已接收并保留提交时证据快照，但同一决定尚无可用于纠错代办的有效凭据。",
                }
            return {
                "action": "异地工作台从案件队列领取该改类",
                "reason": "纠错凭据已就绪且证据口径有效，事项仍在案件队列、尚未被任何工作台领取。",
            }
        # 已领取分支
        result = slip.get("workstation_result")
        if not result:
            return {
                "action": "异地工作台离线处理已领取改类",
                "reason": "工作台已领取本次改类但暂时连不上预测库，需按续办联固化的证据快照离线保存改类结果与恢复状态。",
            }
        if slip.get("sync_state") != SYNC_SUBMITTED:
            if doc["links"].get("workstation", {}).get("online"):
                return {
                    "action": "回交迟到的纠错办理结果",
                    "reason": "离线改类结果已保存，工作台链路已恢复联网，应把办理结果回交续办台。",
                }
            return {
                "action": "恢复异地工作台联网后回交结果",
                "reason": "离线处理结果已保存在工作台侧，回交链路仍断线；重新联网后才能回交办理结果。",
            }
        if not claim or claim.get("state") != CLAIM_SIGNED:
            return {
                "action": "核对原请求实际位置并补齐签收",
                "reason": "办理结果已回交，需在纠错详情页核对原请求在流程中的实际位置，为已领取动作补齐签收与回执。",
            }
        return {
            "action": "凭有效纠错凭据从原单确认采用",
            "reason": "领取动作已签收、回交结果已就位；一次复核仅可完成一次确认采用，重复确认将被拒绝。",
        }

    # ----- DTO 组装 -------------------------------------------------------

    def _credential_dto(self, cred: dict[str, Any] | None) -> dict[str, Any] | None:
        return _deep_copy(cred) if cred else None

    def slip_detail(self, doc: dict[str, Any], slip: dict[str, Any]) -> dict[str, Any]:
        decision = self.find_decision(doc, slip.get("decision_id"))
        prediction = self.find_prediction(doc, slip.get("prediction_no"))
        credential = self.credential_for_slip(doc, slip)
        claim = self.claim_for_slip(doc, slip)
        status = self.derive_status(doc, slip, decision, prediction, credential)
        eligibility = self.eligibility(status, slip, claim)
        step = self.next_step(doc, slip, decision, credential, claim)
        receipts = self.receipts_for_slip(doc, slip["id"])
        events = self.events_for_slip(doc, slip["id"])
        drift = bool(
            decision
            and prediction
            and str(prediction.get("evidence_version")) != str(decision.get("evidence_version_at_submit"))
        )
        return {
            "id": slip["id"],
            "slip_no": slip["slip_no"],
            "title": slip.get("title"),
            "case_no": slip["case_no"],
            "prediction_no": slip["prediction_no"],
            "created_at": slip.get("created_at"),
            "updated_at": slip.get("updated_at"),
            "continuation_status": status,
            "eligibility": eligibility,
            "next_action": step["action"],
            "todo_reason": step["reason"],
            "evidence_drift": drift,
            "recheck_required": bool(slip.get("recheck_required")),
            "evidence_recheck": slip.get("evidence_recheck"),
            "claim_state": slip.get("claim_state"),
            "sync_state": slip.get("sync_state"),
            "confirmed_at": slip.get("confirmed_at"),
            "confirm_receipt_no": slip.get("confirm_receipt_no"),
            "last_denial": slip.get("last_denial"),
            "decision": self._decision_dto(doc, decision, prediction),
            "prediction": self._prediction_dto(prediction),
            "credential": self._credential_dto(credential),
            "credentials": [_deep_copy(c) for c in doc["credentials"] if c.get("slip_id") == slip["id"]],
            "claim": _deep_copy(claim) if claim else None,
            "receipts": [_deep_copy(r) for r in receipts],
            "events": [_deep_copy(e) for e in events],
            "access_attempts": [
                _deep_copy(a) for a in doc["access_attempts"] if a.get("slip_id") == slip["id"]
            ],
            "links": _deep_copy(doc["links"]),
        }

    def _decision_dto(
        self,
        doc: dict[str, Any],
        decision: dict[str, Any] | None,
        prediction: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        if decision is None:
            return None
        prediction = prediction or self.find_prediction(doc, decision.get("prediction_no"))
        effective = decision.get("status") == DECISION_EFFECTIVE or bool(decision.get("effective_category"))
        return {
            **_deep_copy(decision),
            "effective": effective,
            "effective_category": decision.get("effective_category") or decision.get("category") if effective else None,
            "current_evidence_version": (prediction or {}).get("evidence_version"),
            "snapshot_matches_current": bool(
                prediction
                and str(prediction.get("evidence_version")) == str(decision.get("evidence_version_at_submit"))
            ),
            "receipt": next(
                (r for r in doc["receipts"] if r.get("receipt_no") == decision.get("receipt_no")),
                None,
            ),
        }

    @staticmethod
    def _prediction_dto(prediction: dict[str, Any] | None) -> dict[str, Any] | None:
        return _deep_copy(prediction) if prediction else None

    def slip_list_item(self, doc: dict[str, Any], slip: dict[str, Any]) -> dict[str, Any]:
        detail = self.slip_detail(doc, slip)
        return {
            "id": detail["id"],
            "slip_no": detail["slip_no"],
            "title": detail["title"],
            "case_no": detail["case_no"],
            "prediction_no": detail["prediction_no"],
            "specialist": (detail.get("decision") or {}).get("specialist"),
            "chosen_category": (detail.get("decision") or {}).get("category"),
            "decision_no": (detail.get("decision") or {}).get("decision_no"),
            "decision_effective": (detail.get("decision") or {}).get("effective", False),
            "receipt_no": (detail.get("decision") or {}).get("receipt_no"),
            "continuation_status": detail["continuation_status"],
            "eligibility": detail["eligibility"],
            "claim_state": detail["claim_state"],
            "workstation_name": (detail.get("claim") or {}).get("workstation_name"),
            "credential_code": (detail.get("credential") or {}).get("code"),
            "credential_status": (detail.get("credential") or {}).get("status"),
            "evidence_version_at_submit": (detail.get("decision") or {}).get("evidence_version_at_submit"),
            "current_evidence_version": (detail.get("prediction") or {}).get("evidence_version"),
            "evidence_drift": detail["evidence_drift"],
            "sync_state": detail["sync_state"],
            "next_action": detail["next_action"],
            "todo_reason": detail["todo_reason"],
            "updated_at": detail["updated_at"],
        }

    def overview(self) -> dict[str, Any]:
        doc = self.load()
        items = [self.slip_list_item(doc, s) for s in doc["slips"]]
        stats = {
            "slips": len(items),
            "valid": sum(1 for i in items if i["continuation_status"] == STATUS_VALID),
            "recheck": sum(1 for i in items if i["continuation_status"] == STATUS_RECHECK),
            "done": sum(1 for i in items if i["continuation_status"] == STATUS_DONE),
            "unclaimed": sum(1 for i in items if i["claim_state"] == CLAIM_NONE),
            "claimed": sum(1 for i in items if i["claim_state"] in (CLAIM_TAKEN, CLAIM_SIGNED)),
            "credentials_valid": sum(1 for c in doc["credentials"] if c.get("status") == CRED_VALID),
            "receipts": len(doc["receipts"]),
        }
        slip_cases = {s.get("case_no") for s in doc["slips"]}
        orders = []
        for pred in doc["predictions"]:
            case = self.find_case(doc, pred["case_no"])
            orders.append({
                "case_no": pred["case_no"],
                "title": (case or {}).get("title", pred["case_no"]),
                "description": (case or {}).get("description", ""),
                "channel": (case or {}).get("channel", ""),
                "prediction_no": pred["prediction_no"],
                "predicted_category": pred.get("predicted_category"),
                "confidence": pred.get("confidence"),
                "evidence_version": pred.get("evidence_version"),
                "evidence": _deep_copy(pred.get("evidence", [])),
                "has_slip": pred["case_no"] in slip_cases,
                "effective_category": (case or {}).get("effective_category"),
            })
        return {
            "ok": True,
            "stats": stats,
            "links": _deep_copy(doc["links"]),
            "category_options": list(doc["category_options"]),
            "orders": orders,
            "slips": items,
            "todos": self.todos(doc),
        }

    def list_slips(
        self,
        *,
        view: str = "all",
        keyword: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        doc = self.load()
        items = [self.slip_list_item(doc, s) for s in doc["slips"]]
        if view == "unclaimed":
            items = [i for i in items if i["claim_state"] == CLAIM_NONE]
        elif view == "claimed":
            items = [i for i in items if i["claim_state"] in (CLAIM_TAKEN, CLAIM_SIGNED)]
        elif view == "recheck":
            items = [i for i in items if i["continuation_status"] == STATUS_RECHECK]
        elif view == "done":
            items = [i for i in items if i["continuation_status"] == STATUS_DONE]
        if status:
            items = [i for i in items if i["continuation_status"] == status or i["claim_state"] == status]
        if keyword:
            kw = keyword.strip().casefold()
            items = [
                i for i in items
                if kw in " ".join(str(i.get(k, "")) for k in
                                  ("slip_no", "case_no", "prediction_no", "title", "specialist",
                                   "chosen_category", "decision_no", "credential_code")).casefold()
            ]
        return items

    def get_slip(self, ref: Any) -> dict[str, Any] | None:
        doc = self.load()
        slip = self.find_slip(doc, ref)
        return self.slip_detail(doc, slip) if slip else None

    def get_decision(self, ref: Any) -> dict[str, Any] | None:
        doc = self.load()
        decision = self.find_decision(doc, ref)
        if decision is None:
            # 也允许用续办联号反查其决定
            slip = self.find_slip(doc, ref)
            if slip:
                decision = self.find_decision(doc, slip.get("decision_id"))
        if decision is None:
            return None
        slip = self.slip_for_decision(doc, decision)
        return {
            "decision": self._decision_dto(doc, decision),
            "slip": self.slip_detail(doc, slip) if slip else None,
            "evidence_snapshot": _deep_copy(decision.get("cited_evidence", [])),
            "current_evidence": _deep_copy(
                (self.find_prediction(doc, decision.get("prediction_no")) or {}).get("evidence", [])
            ),
        }

    def get_prediction(self, ref: Any) -> dict[str, Any] | None:
        doc = self.load()
        pred = self.find_prediction(doc, ref)
        return self._prediction_dto(pred) if pred else None

    def todos(self, doc: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        doc = doc or self.load()
        todos: list[dict[str, Any]] = []
        for slip in doc["slips"]:
            detail = self.slip_detail(doc, slip)
            if detail["continuation_status"] == STATUS_DONE:
                continue
            todos.append({
                "slip_id": slip["id"],
                "slip_no": slip["slip_no"],
                "case_no": slip["case_no"],
                "decision_no": (detail.get("decision") or {}).get("decision_no"),
                "chosen_category": (detail.get("decision") or {}).get("category"),
                "continuation_status": detail["continuation_status"],
                "action": detail["next_action"],
                "reason": detail["todo_reason"],
                "blocked": detail["continuation_status"] == STATUS_RECHECK,
            })
        # 跨案凭据拒绝留痕也构成可查的待办原因
        for attempt in doc["access_attempts"]:
            if not attempt.get("allowed"):
                todos.append({
                    "slip_id": attempt.get("target_slip_id"),
                    "slip_no": attempt.get("target_slip_no"),
                    "case_no": attempt.get("target_case_no"),
                    "decision_no": None,
                    "chosen_category": None,
                    "continuation_status": "凭据代办被拒",
                    "action": "改用本案件绑定的有效纠错凭据",
                    "reason": attempt.get("reason"),
                    "blocked": True,
                    "attempt_no": attempt.get("id"),
                })
        return todos

    def list_receipts(self) -> list[dict[str, Any]]:
        doc = self.load()
        return sorted(_deep_copy(doc["receipts"]), key=lambda r: r.get("id", 0))

    def list_attempts(self) -> list[dict[str, Any]]:
        doc = self.load()
        return sorted(_deep_copy(doc["access_attempts"]), key=lambda a: a.get("id", 0))

    def list_credentials(self) -> list[dict[str, Any]]:
        doc = self.load()
        return _deep_copy(doc["credentials"])

    # ----- 事件 / 回执 / 序号 ---------------------------------------------

    @staticmethod
    def _add_event(doc: dict[str, Any], slip_id: int | None, etype: str, text: str,
                  actor: str = "系统") -> dict[str, Any]:
        doc["seq"]["event"] = int(doc["seq"].get("event", 0)) + 1
        event = {
            "id": doc["seq"]["event"],
            "at": now_text(),
            "slip_id": slip_id,
            "type": etype,
            "actor": actor,
            "text": text,
        }
        doc["events"].append(event)
        return event

    def _add_receipt(
        self,
        doc: dict[str, Any],
        *,
        kind: str,
        title: str,
        slip_id: int,
        decision_id: int | None = None,
        ref_type: str = "slip",
        ref_id: int | None = None,
        receipt_no: str | None = None,
    ) -> dict[str, Any]:
        doc["seq"]["receipt"] = int(doc["seq"].get("receipt", 0)) + 1
        rid = doc["seq"]["receipt"]
        receipt = {
            "id": rid,
            "receipt_no": receipt_no or f"RCV-2026-{rid:04d}",
            "kind": kind,
            "ref_type": ref_type,
            "ref_id": ref_id if ref_id is not None else slip_id,
            "slip_id": slip_id,
            "decision_id": decision_id,
            "title": title,
            "issued_at": now_text(),
            "status": "有效可查",
        }
        doc["receipts"].append(receipt)
        return receipt

    # ----- 写操作 1：专员按原单提交改类意见（固化证据快照 + 回执） ----------

    def submit_decision(self, payload: dict[str, Any]) -> dict[str, Any]:
        case_ref = payload.get("case_no") or payload.get("prediction_no") or payload.get("prediction_ref")
        opinion = str(payload.get("opinion") or "").strip()
        category = str(payload.get("category") or "").strip()
        specialist = str(payload.get("specialist") or "复核专员").strip()
        if not case_ref:
            return {"ok": False, "message": "缺少原单编号（case_no 或 prediction_no）"}
        if not opinion:
            return {"ok": False, "message": "缺少复核意见：请说明改类依据"}
        if not category:
            return {"ok": False, "message": "缺少改类类别"}

        with self._transaction() as doc:
            prediction = self.find_prediction(doc, case_ref)
            if prediction is None:
                return {"ok": False, "message": f"找不到原单/预测：{case_ref}"}
            case = self.find_case(doc, prediction["case_no"])
            evidence = prediction.get("evidence", [])
            cited_ids = payload.get("cited_evidence_ids")
            if cited_ids:
                cited_ids = [str(x) for x in cited_ids]
                cited = [_deep_copy(e) for e in evidence if e.get("evidence_id") in cited_ids]
                missing = [cid for cid in cited_ids if cid not in {e.get("evidence_id") for e in evidence}]
                if missing:
                    return {"ok": False, "message": f"引用的归因证据不存在：{'、'.join(missing)}"}
            else:
                # 默认引用当前预测上的全部归因证据（界面默认全选）
                cited = _deep_copy(evidence)
                cited_ids = [e.get("evidence_id") for e in cited]

            doc["seq"]["decision"] += 1
            decision_id = doc["seq"]["decision"]
            doc["seq"]["slip"] += 1
            slip_id = doc["seq"]["slip"]
            decision_no = f"DEC-2026-{decision_id:04d}"
            slip_no = f"XTB-2026-{slip_id:04d}"
            review_no = f"REV-2026-{decision_id:04d}"
            receipt_no = f"RCV-2026-{doc['seq']['receipt'] + 1:04d}"

            decision = {
                "id": decision_id,
                "decision_no": decision_no,
                "slip_id": slip_id,
                "review_no": review_no,
                "case_no": prediction["case_no"],
                "prediction_no": prediction["prediction_no"],
                "specialist": specialist,
                "specialist_id": payload.get("specialist_id") or "RV-临时",
                "category": category,
                "opinion": opinion,
                "submitted_at": now_text(),
                "status": DECISION_RECEIVED,
                "effective_category": None,
                "evidence_version_at_submit": prediction.get("evidence_version", 1),
                "cited_evidence_ids": cited_ids,
                "cited_evidence": cited,
                "receipt_no": receipt_no,
            }
            slip = {
                "id": slip_id,
                "slip_no": slip_no,
                "decision_id": decision_id,
                "case_no": prediction["case_no"],
                "prediction_no": prediction["prediction_no"],
                "title": f"{(case or {}).get('title', prediction['case_no'])}·改类「{category}」续办联",
                "recheck_required": False,
                "evidence_recheck": None,
                "claim_state": CLAIM_NONE,
                "claim_id": None,
                "credential_id": None,
                "sync_state": SYNC_NONE,
                "workstation_result": None,
                "confirmed_at": None,
                "confirm_receipt_no": None,
                "last_denial": None,
                "created_at": decision["submitted_at"],
                "updated_at": decision["submitted_at"],
            }
            doc["decisions"].append(decision)
            doc["slips"].append(slip)
            receipt = self._add_receipt(
                doc,
                kind="提交回执",
                title=f"改类决定 {decision_no} 已接收（类别：{category}）；实际引用 {len(cited)} 条归因证据已按 v{decision['evidence_version_at_submit']} 固化",
                slip_id=slip_id,
                decision_id=decision_id,
                ref_type="decision",
                ref_id=decision_id,
                receipt_no=receipt_no,
            )
            self._add_event(
                doc, slip_id, "decision_submitted",
                f"专员 {specialist} 按原单 {prediction['prediction_no']} 提交改类意见："
                f"预测类别「{prediction.get('predicted_category')}」→ 改类「{category}」；"
                f"实际引用归因证据 {('、'.join(cited_ids)) or '（全部）'} 的提交时内容已固化；"
                f"生成提交回执 {receipt['receipt_no']}。",
                actor=specialist,
            )
            if payload.get("disconnect_after_submit"):
                doc["links"]["specialist"]["online"] = False
                self._add_event(
                    doc, slip_id, "specialist_disconnected",
                    "专员提交后模拟断线；决定与回执已持久化，恢复连接后仍可查询。",
                    actor="系统",
                )
            credential = None
            if payload.get("issue_credential"):
                credential = self._issue_credential_internal(doc, slip, decision, actor=specialist)
            detail = self.slip_detail(doc, slip)
            return {
                "ok": True,
                "message": f"改类决定 {decision_no} 已接收，选择类别「{category}」；提交时引用的 {len(cited)} 条归因证据已固化，回执 {receipt['receipt_no']} 可查。",
                "decision": self._decision_dto(doc, decision, prediction),
                "slip": detail,
                "receipt": receipt,
                "credential": credential,
            }

    # ----- 写操作 2：签发纠错凭据（同一决定仅一份有效） --------------------

    def _issue_credential_internal(
        self,
        doc: dict[str, Any],
        slip: dict[str, Any],
        decision: dict[str, Any],
        *,
        actor: str = "复核续办联",
    ) -> dict[str, Any]:
        existing = next(
            (c for c in doc["credentials"]
             if c.get("decision_id") == decision["id"] and c.get("status") == CRED_VALID),
            None,
        )
        if existing is not None:
            return existing
        doc["seq"]["credential"] += 1
        cid = doc["seq"]["credential"]
        recheck = slip.get("evidence_recheck") or {}
        bound_version = recheck.get("evidence_version") or decision.get("evidence_version_at_submit", 1)
        if recheck:
            basis = (
                f"专员已于 {recheck.get('at')} 对照现行证据 v{bound_version} 重新核对，"
                f"凭据绑定重新核对后的证据版本 v{bound_version}（原提交快照 v{decision.get('evidence_version_at_submit')} 保留）"
            )
        else:
            basis = f"按改类决定 {decision['decision_no']} 提交时引用证据 v{decision.get('evidence_version_at_submit')} 签发"
        credential = {
            "id": cid,
            "code": f"CRED-2026-{cid:04d}",
            "decision_id": decision["id"],
            "slip_id": slip["id"],
            "case_no": slip["case_no"],
            "status": CRED_VALID,
            "evidence_version": bound_version,
            "basis": basis,
            "issued_at": now_text(),
            "issued_by": actor,
            "used_at": None,
            "invalid_reason": None,
        }
        doc["credentials"].append(credential)
        slip["credential_id"] = credential["id"]
        slip["updated_at"] = now_text()
        self._add_event(
            doc, slip["id"], "credential_issued",
            f"一次复核对同一决定 {decision['decision_no']} 签发纠错凭据 {credential['code']}，"
            f"绑定案件 {slip['case_no']} 与证据 v{credential['evidence_version']}；"
            f"该决定同时只允许一份有效凭据。",
            actor=actor,
        )
        return credential

    def issue_credential(self, slip_ref: Any, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        with self._transaction() as doc:
            slip = self.find_slip(doc, slip_ref)
            if slip is None:
                return {"ok": False, "message": f"续办联 {slip_ref} 不存在"}
            decision = self.find_decision(doc, slip.get("decision_id"))
            if decision is None:
                return {"ok": False, "message": "续办联缺少对应改类决定"}
            if slip.get("confirmed_at") or decision.get("status") == DECISION_EFFECTIVE:
                return {"ok": False, "message": f"决定 {decision['decision_no']} 已办结生效，无需再签发纠错凭据"}
            existing = next(
                (c for c in doc["credentials"]
                 if c.get("decision_id") == decision["id"] and c.get("status") == CRED_VALID),
                None,
            )
            if existing is not None:
                return {
                    "ok": False,
                    "error_code": "CREDENTIAL_ALREADY_VALID",
                    "message": (
                        f"一次复核只能对同一决定发出一份有效纠错凭据：决定 {decision['decision_no']} "
                        f"已有有效凭据 {existing['code']}（{existing['issued_at']} 签发），不能重复签发。"
                    ),
                    "credential": _deep_copy(existing),
                    "slip": self.slip_detail(doc, slip),
                }
            credential = self._issue_credential_internal(
                doc, slip, decision, actor=str(payload.get("issued_by") or "复核续办联")
            )
            return {
                "ok": True,
                "message": f"已为决定 {decision['decision_no']} 签发纠错凭据 {credential['code']}，仅可用于案件 {slip['case_no']} 的续办确认。",
                "credential": _deep_copy(credential),
                "slip": self.slip_detail(doc, slip),
            }

    # ----- 写操作 3：凭据代办资格校验（跨案拒绝并留痕） --------------------

    def verify_credential(self, payload: dict[str, Any]) -> dict[str, Any]:
        code = str(payload.get("code") or payload.get("credential_code") or "").strip()
        target_ref = payload.get("case_no") or payload.get("slip_ref") or payload.get("target_case_no")
        with self._transaction() as doc:
            attempt_id = int(doc["seq"].get("attempt", 0)) + 1
            doc["seq"]["attempt"] = attempt_id
            credential = self.find_credential(doc, code) if code else None
            target_slip = self.find_slip(doc, target_ref) if target_ref else None
            target_case = target_slip["case_no"] if target_slip else (
                str(target_ref) if target_ref and not str(target_ref).isdigit() else None
            )
            if target_slip is None and target_case:
                target_case_obj = self.find_case(doc, target_case)
                if target_case_obj is None:
                    pred = self.find_prediction(doc, target_ref)
                    if pred:
                        target_case = pred["case_no"]
                # 只给案件号时，落到该案最近一张续办联上留痕
                case_slips = [s for s in doc["slips"] if s.get("case_no") == target_case]
                if case_slips:
                    target_slip = max(case_slips, key=lambda s: int(s.get("id", 0)))
            attempt: dict[str, Any] = {
                "id": attempt_id,
                "at": now_text(),
                "credential_code": code or "(空)",
                "target_case_no": target_case,
                "target_slip_id": target_slip["id"] if target_slip else None,
                "target_slip_no": target_slip["slip_no"] if target_slip else None,
                "allowed": False,
                "reason": "",
            }
            if credential is None:
                attempt["reason"] = f"纠错凭据 {code or '（未提供）'} 不存在，无法代办"
            elif credential.get("status") == CRED_USED:
                attempt["reason"] = f"凭据 {code} 已完成唯一一次确认采用（{credential.get('used_at')}），不能再用于任何案件代办"
            elif credential.get("status") == CRED_INVALID:
                attempt["reason"] = f"凭据 {code} 已失效：{credential.get('invalid_reason') or '证据版本不匹配'}"
            elif target_case and credential.get("case_no") != target_case:
                attempt["reason"] = (
                    f"凭据 {code} 绑定案件 {credential['case_no']} / 决定 "
                    f"{self.find_decision(doc, credential['decision_id']).get('decision_no') if self.find_decision(doc, credential['decision_id']) else credential['decision_id']}，"
                    f"不能代办另一案件 {target_case} 的改类；请改用 {target_case} 对应决定的有效凭据。"
                )
            elif target_slip is not None and credential.get("slip_id") != target_slip["id"]:
                attempt["reason"] = f"凭据 {code} 不属于续办联 {target_slip['slip_no']}，不能代办该事项"
            else:
                attempt["allowed"] = True
                attempt["reason"] = f"凭据 {code} 与案件 {credential['case_no']} 绑定一致且状态有效，可用于本单确认"
            doc["access_attempts"].append(attempt)
            if target_slip is not None and not attempt["allowed"]:
                target_slip["last_denial"] = {
                    "at": attempt["at"],
                    "credential_code": code,
                    "reason": attempt["reason"],
                    "attempt_id": attempt_id,
                }
                self._add_event(
                    doc, target_slip["id"], "credential_cross_case_denied",
                    f"凭据 {code} 尝试代办本案件被拒绝：{attempt['reason']}",
                    actor="凭据校验",
                )
            return {
                "ok": attempt["allowed"],
                "allowed": attempt["allowed"],
                "message": attempt["reason"],
                "reason": attempt["reason"],
                "attempt": _deep_copy(attempt),
                "credential": _deep_copy(credential) if credential else None,
                "todos": self.todos(doc),
            }

    # ----- 写操作 4：异地工作台从队列领取 ----------------------------------

    def claim_slip(self, slip_ref: Any, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        workstation_id = str(payload.get("workstation_id") or DEFAULT_WORKSTATION["workstation_id"])
        workstation_name = str(payload.get("workstation_name") or DEFAULT_WORKSTATION["workstation_name"])
        with self._transaction() as doc:
            slip = self.find_slip(doc, slip_ref)
            if slip is None:
                return {"ok": False, "message": f"续办联 {slip_ref} 不存在"}
            decision = self.find_decision(doc, slip.get("decision_id"))
            status = self.derive_status(doc, slip, decision)
            if slip.get("claim_state") != CLAIM_NONE:
                claim = self.claim_for_slip(doc, slip)
                return {
                    "ok": False,
                    "error_code": "ALREADY_CLAIMED",
                    "message": f"该改类已由 { (claim or {}).get('workstation_name', '异地工作台') } 领取"
                               f"（领取单 {(claim or {}).get('claim_no')}），不能重复领取。",
                    "slip": self.slip_detail(doc, slip),
                }
            if status == STATUS_RECHECK:
                return {
                    "ok": False,
                    "error_code": "NOT_ELIGIBLE_RECHECK",
                    "message": "该事项证据已替换且凭据失效、处于「待重新核对」，不具备领取办理资格；请专员先重新核对。",
                    "slip": self.slip_detail(doc, slip),
                }
            doc["seq"]["claim"] += 1
            claim_id = doc["seq"]["claim"]
            claim = {
                "id": claim_id,
                "claim_no": f"CLAIM-2026-{claim_id:04d}",
                "slip_id": slip["id"],
                "decision_id": slip.get("decision_id"),
                "workstation_id": workstation_id,
                "workstation_name": workstation_name,
                "claimed_at": now_text(),
                "state": CLAIM_TAKEN,
                "signed_at": None,
                "sign_receipt_no": None,
            }
            doc["claims"].append(claim)
            slip["claim_state"] = CLAIM_TAKEN
            slip["claim_id"] = claim_id
            slip["updated_at"] = claim["claimed_at"]
            self._add_event(
                doc, slip["id"], "claimed",
                f"{workstation_name} 从案件队列领走改类 {slip['slip_no']}（{claim['claim_no']}）。",
                actor=workstation_name,
            )
            return {
                "ok": True,
                "message": f"已领取 {slip['slip_no']}：{workstation_name} 获得该改类的离线办理权。",
                "claim": _deep_copy(claim),
                "slip": self.slip_detail(doc, slip),
            }

    # ----- 写操作 5：离线处理已领取改类（保存改类结果与恢复状态） -----------

    def offline_process(self, slip_ref: Any, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        with self._transaction() as doc:
            slip = self.find_slip(doc, slip_ref)
            if slip is None:
                return {"ok": False, "message": f"续办联 {slip_ref} 不存在"}
            claim = self.claim_for_slip(doc, slip)
            if slip.get("claim_state") == CLAIM_NONE or claim is None:
                return {"ok": False, "message": "该改类尚未被异地工作台领取，不能进行已领取动作的离线处理。"}
            if slip.get("sync_state") == SYNC_SUBMITTED:
                return {"ok": False, "message": "办理结果已经回交，不能重复离线处理。"}
            decision = self.find_decision(doc, slip.get("decision_id"))
            result_category = str(payload.get("result_category") or (decision or {}).get("category") or "")
            note = str(payload.get("note") or "工作台依据续办联固化的提交时证据快照完成离线改类核对。")
            link_online = bool(doc["links"].get("workstation", {}).get("online"))
            result = {
                "result_category": result_category,
                "note": note,
                "processed_at": now_text(),
                "workstation_id": claim["workstation_id"],
                "workstation_name": claim["workstation_name"],
                "evidence_basis": f"决定 {decision['decision_no']} 提交时引用的证据快照 v{decision.get('evidence_version_at_submit')}",
                "offline": not link_online,
                "recovery_state": "离线处理完成·结果保存在工作台待回交" if not link_online else "在线处理完成·可直接回交",
                "sync_state": SYNC_QUEUED if not link_online else SYNC_NONE,
            }
            slip["workstation_result"] = result
            slip["sync_state"] = SYNC_QUEUED if not link_online else slip.get("sync_state", SYNC_NONE)
            slip["updated_at"] = result["processed_at"]
            self._add_event(
                doc, slip["id"], "offline_processed",
                f"{claim['workstation_name']} 离线处理已领取改类：按续办联快照核对，保存改类结果"
                f"（采用类别「{result_category}」）与恢复状态「{result['recovery_state']}」。{note}",
                actor=claim["workstation_name"],
            )
            return {
                "ok": True,
                "message": "离线改类结果已按复核续办联保存（含恢复状态）；重新联网后可回交办理结果。",
                "workstation_result": _deep_copy(result),
                "slip": self.slip_detail(doc, slip),
            }

    # ----- 链路模拟 --------------------------------------------------------

    def set_link(self, key: str, online: bool) -> dict[str, Any]:
        if key not in DEFAULT_LINKS:
            return {"ok": False, "message": f"未知链路：{key}（可选 specialist / prediction / workstation）"}
        with self._transaction() as doc:
            doc["links"].setdefault(key, {"label": DEFAULT_LINKS[key]["label"], "online": False})
            doc["links"][key]["online"] = bool(online)
            if key == "workstation" and online:
                for slip in doc["slips"]:
                    if slip.get("sync_state") == SYNC_QUEUED:
                        self._add_event(
                            doc, slip["id"], "workstation_reconnected",
                            "异地工作台回交链路恢复联网，离线保存的办理结果可以回交。",
                            actor="系统",
                        )
        return {"ok": True, "message": f"链路「{DEFAULT_LINKS[key]['label']}」已{'恢复在线' if online else '模拟断线'}",
                "links": self.load()["links"]}

    # ----- 写操作 6：预测端更正/替换原解释证据 -----------------------------

    def correct_evidence(self, prediction_ref: Any, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        with self._transaction() as doc:
            prediction = self.find_prediction(doc, prediction_ref)
            if prediction is None:
                return {"ok": False, "message": f"找不到预测/证据：{prediction_ref}"}
            old_version = int(prediction.get("evidence_version", 1))
            # 把当前版本完整归档进版本历史（若首版归档 items 为空则补上）
            for version_entry in prediction.get("evidence_versions", []):
                if int(version_entry.get("version", 0)) == old_version and not version_entry.get("items"):
                    version_entry["items"] = _deep_copy(prediction.get("evidence", []))
            new_version = old_version + 1
            corrections = payload.get("corrections") or []
            new_items = _deep_copy(prediction.get("evidence", []))
            if corrections:
                by_id = {e.get("evidence_id"): e for e in new_items}
                for corr in corrections:
                    eid = corr.get("evidence_id")
                    target = by_id.get(eid)
                    if target is None:
                        continue
                    for field in ("quote", "explanation", "category_hint"):
                        if corr.get(field) is not None:
                            target[field] = corr[field]
                    if corr.get("weight") is not None:
                        target["weight"] = corr["weight"]
                    target["version"] = new_version
            else:
                # 默认更正主证据的原解释（对应叙述中“预测端更正原解释”）
                main = next((e for e in new_items if e.get("category_hint") == "商品质量" and e.get("weight", 0) >= 0.6),
                            new_items[0] if new_items else None)
                if main is not None:
                    main["explanation"] = (
                        f"预测端更正（v{new_version}）：复查原始图片与作业记录后，"
                        f"原「{main.get('explanation', '')}」的归因不成立，"
                        "实际责任环节以运输/仓储作业证据为准，原解释已更正。"
                    )
                    main["category_hint"] = "物流"
                    main["weight"] = max(float(main.get("weight", 0.5)), 0.78)
                    main["version"] = new_version
            note = str(payload.get("note") or f"预测端更正原解释，归因证据替换为 v{new_version}")
            prediction["evidence"] = new_items
            prediction["evidence_version"] = new_version
            prediction.setdefault("evidence_versions", []).append({
                "version": new_version,
                "changed_at": now_text(),
                "note": note,
                "items": _deep_copy(new_items),
            })
            affected = [s for s in doc["slips"] if s.get("prediction_no") == prediction["prediction_no"]]
            for slip in affected:
                self._add_event(
                    doc, slip["id"], "evidence_corrected",
                    f"预测端更正原解释：{prediction['prediction_no']} 归因证据由 v{old_version} 替换为 v{new_version}"
                    f"（{note}）；改类决定提交时实际引用的证据快照保持不变，仍可查。",
                    actor="预测端",
                )
            return {
                "ok": True,
                "message": f"预测端已更正 {prediction['prediction_no']} 原解释，证据版本 v{old_version} → v{new_version}；历史快照与原决定引用内容均保留。",
                "prediction": self._prediction_dto(prediction),
                "affected_slips": [self.slip_detail(doc, s) for s in affected],
            }

    # ----- 写操作 7：重新联网后回交办理结果（迟到的纠错结果） ---------------

    def submit_result(self, slip_ref: Any, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        with self._transaction() as doc:
            slip = self.find_slip(doc, slip_ref)
            if slip is None:
                return {"ok": False, "message": f"续办联 {slip_ref} 不存在"}
            claim = self.claim_for_slip(doc, slip)
            if slip.get("claim_state") == CLAIM_NONE or claim is None:
                return {"ok": False, "message": "该事项尚未被领取，没有已领取动作的办理结果可回交。"}
            result = slip.get("workstation_result")
            if not result:
                return {"ok": False, "error_code": "NO_OFFLINE_RESULT",
                        "message": "异地工作台尚未保存离线办理结果，请先执行「离线处理已领取改类」。"}
            if slip.get("sync_state") == SYNC_SUBMITTED:
                return {"ok": False, "error_code": "RESULT_ALREADY_SUBMITTED",
                        "message": "办理结果已经回交，迟到的结果不能重复回交。",
                        "slip": self.slip_detail(doc, slip)}
            if not doc["links"].get("workstation", {}).get("online"):
                slip["sync_state"] = SYNC_QUEUED
                return {
                    "ok": False,
                    "error_code": "LINK_OFFLINE",
                    "message": "异地工作台回交链路仍断线：离线办理结果已保存在离线队列，重新联网后才能回交。",
                    "slip": self.slip_detail(doc, slip),
                }
            result["submitted_at"] = now_text()
            result["recovery_state"] = "已恢复联网并回交办理结果"
            slip["sync_state"] = SYNC_SUBMITTED
            slip["updated_at"] = result["submitted_at"]
            receipt = self._add_receipt(
                doc,
                kind="回交回执",
                title=f"异地工作台回交改类办理结果（采用类别「{result.get('result_category')}」），迟到结果已接收",
                slip_id=slip["id"],
                decision_id=slip.get("decision_id"),
                ref_type="slip",
            )
            self._add_event(
                doc, slip["id"], "result_submitted",
                f"链路恢复联网，{claim['workstation_name']} 回交迟到的纠错办理结果："
                f"采用类别「{result.get('result_category')}」；生成回交回执 {receipt['receipt_no']}。",
                actor=claim["workstation_name"],
            )
            return {
                "ok": True,
                "message": f"办理结果已回交并生成回交回执 {receipt['receipt_no']}；下一步在纠错详情页核对位置并补齐签收。",
                "receipt": _deep_copy(receipt),
                "slip": self.slip_detail(doc, slip),
            }

    # ----- 写操作 8：纠错详情页核对实际位置 + 补齐签收 / 退回待核对 ----------

    def reconcile(self, slip_ref: Any, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        actor = str(payload.get("actor") or "纠错详情页·核对")
        with self._transaction() as doc:
            slip = self.find_slip(doc, slip_ref)
            if slip is None:
                return {"ok": False, "message": f"续办联 {slip_ref} 不存在"}
            decision = self.find_decision(doc, slip.get("decision_id"))
            prediction = self.find_prediction(doc, slip.get("prediction_no"))
            claim = self.claim_for_slip(doc, slip)
            credential = self.credential_for_slip(doc, slip)
            report: dict[str, Any] = {
                "slip_no": slip["slip_no"],
                "actual_position": "",
                "checks": [],
                "actions_taken": [],
                "branch": "",
            }
            if slip.get("confirmed_at"):
                report["branch"] = "closed"
                report["actual_position"] = "原请求已完成唯一确认采用并办结"
                report["checks"].append("确认记录、凭据核销与采用回执一致")
                self._add_event(doc, slip["id"], "reconcile_closed", "重连核对：原请求已办结，流程位置一致，无需补签。", actor=actor)
                return {"ok": True, "message": "核对完成：该原请求已办结。", "report": report,
                        "slip": self.slip_detail(doc, slip)}

            report["checks"].append(f"改类决定 {decision['decision_no'] if decision else '?'} 存在，选择类别「{decision.get('category') if decision else '?'}」，提交快照 {len(decision.get('cited_evidence', [])) if decision else 0} 条证据完好")
            report["checks"].append(f"现行证据版本 v{prediction.get('evidence_version') if prediction else '?'}，提交时版本 v{decision.get('evidence_version_at_submit') if decision else '?'}")
            report["checks"].append(f"领取状态：{slip.get('claim_state')}")

            if slip.get("claim_state") in (CLAIM_TAKEN, CLAIM_SIGNED) and claim is not None:
                report["actual_position"] = "原请求已被异地工作台领取，离线办理/回交进度以续办联记录为准"
                if claim.get("state") != CLAIM_SIGNED:
                    # 补齐已领取动作的签收
                    claim["state"] = CLAIM_SIGNED
                    claim["signed_at"] = now_text()
                    sign_receipt = self._add_receipt(
                        doc,
                        kind="签收回执",
                        title=f"补齐领取动作签收：{claim['claim_no']}（{claim['workstation_name']}）已核对实际位置并签收",
                        slip_id=slip["id"],
                        decision_id=slip.get("decision_id"),
                        ref_type="claim",
                        ref_id=claim["id"],
                        receipt_no=f"SIGN-2026-{claim['id']:04d}",
                    )
                    claim["sign_receipt_no"] = sign_receipt["receipt_no"]
                    slip["claim_state"] = CLAIM_SIGNED
                    slip["updated_at"] = claim["signed_at"]
                    report["actions_taken"].append(f"已为领取单 {claim['claim_no']} 补齐签收，签收回执 {sign_receipt['receipt_no']}")
                    self._add_event(
                        doc, slip["id"], "claim_signed",
                        f"重新连接后核对原请求实际位置：领取记录 {claim['claim_no']} 与改类决定一致，"
                        f"已补齐「已领取动作」的签收，签收回执 {sign_receipt['receipt_no']}。",
                        actor=actor,
                    )
                    message = f"核对完成：原请求确已被 {claim['workstation_name']} 领取，已补齐签收（{sign_receipt['receipt_no']}）。"
                else:
                    report["actions_taken"].append(f"领取单 {claim['claim_no']} 已于 {claim.get('signed_at')} 签收，无需重复补齐")
                    self._add_event(doc, slip["id"], "reconcile_signed",
                                    f"核对完成：领取动作已于 {claim.get('signed_at')} 签收，记录一致。", actor=actor)
                    message = f"核对完成：领取单 {claim['claim_no']} 已签收（{claim.get('signed_at')}），无需重复补齐。"
                # 若已回交但缺少回交回执之外的状态，保持
                report["branch"] = "claimed_signoff"
                return {"ok": True, "message": message, "report": report,
                        "slip": self.slip_detail(doc, slip)}

            # 未领取分支：凭据失效 → 回到待核对
            report["actual_position"] = "原请求仍在案件队列，从未被领取"
            drifted = bool(
                decision and prediction
                and str(prediction.get("evidence_version")) != str(decision.get("evidence_version_at_submit"))
            )
            stale_cred = credential is not None and credential.get("status") == CRED_VALID and (
                not prediction or str(credential.get("evidence_version")) != str(prediction.get("evidence_version"))
            )
            if stale_cred and credential is not None:
                credential["status"] = CRED_INVALID
                credential["invalid_reason"] = (
                    f"证据已替换为 v{prediction.get('evidence_version')} 且事项未领取，"
                    f"凭据绑定的证据版本 v{credential.get('evidence_version')} 失效"
                )
                report["actions_taken"].append(f"凭据 {credential['code']} 标记失效")
            if drifted or (credential is not None and credential.get("status") == CRED_INVALID):
                slip["recheck_required"] = True
                slip["updated_at"] = now_text()
                report["branch"] = "unclaimed_recheck"
                reason = (credential or {}).get("invalid_reason") or "证据已替换，需重新核对"
                report["actions_taken"].append("事项退回「待重新核对」")
                self._add_event(
                    doc, slip["id"], "reconcile_unclaimed_stale",
                    f"重新连接后核对原请求实际位置：该改类从未被领取；{reason}；"
                    "按规则回到「待重新核对」，由专员重新核对后再签发新凭据。",
                    actor=actor,
                )
                return {
                    "ok": True,
                    "message": "核对完成：该事项从未领取且凭据已失效，已退回「待重新核对」。",
                    "report": report,
                    "slip": self.slip_detail(doc, slip),
                }
            report["branch"] = "unclaimed_actionable"
            self._add_event(doc, slip["id"], "reconcile_unclaimed_ok",
                            "核对完成：事项未领取，证据口径一致且凭据有效，可继续领取办理。", actor=actor)
            return {"ok": True, "message": "核对完成：事项未领取但资格有效，可继续领取。",
                    "report": report, "slip": self.slip_detail(doc, slip)}

    # ----- 写操作 9：专员重新核对（保留原快照，附加新核对快照） -----------

    def recheck(self, slip_ref: Any, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload or {}
        with self._transaction() as doc:
            slip = self.find_slip(doc, slip_ref)
            if slip is None:
                return {"ok": False, "message": f"续办联 {slip_ref} 不存在"}
            if not slip.get("recheck_required"):
                return {"ok": False, "message": "该续办联当前不是「待重新核对」状态，无需重新核对。"}
            prediction = self.find_prediction(doc, slip.get("prediction_no"))
            specialist = str(payload.get("specialist") or "复核专员")
            recheck = {
                "at": now_text(),
                "specialist": specialist,
                "evidence_version": prediction.get("evidence_version") if prediction else None,
                "note": str(payload.get("note") or "专员对照预测端更正后的现行证据重新核对，确认改类意见仍成立。"),
                "snapshot": _deep_copy((prediction or {}).get("evidence", [])),
                # 注意：decision.cited_evidence 原始提交快照不被覆盖
            }
            slip["evidence_recheck"] = recheck
            slip["recheck_required"] = False
            slip["updated_at"] = recheck["at"]
            self._add_event(
                doc, slip["id"], "recheck_done",
                f"专员 {specialist} 完成重新核对：对照现行证据 v{recheck['evidence_version']} 留存核对快照；"
                "原改类决定提交时引用的证据快照继续保留；可就同一决定签发新的有效纠错凭据（旧凭据保持失效）。",
                actor=specialist,
            )
            return {
                "ok": True,
                "message": "重新核对完成，续办状态恢复为「有效」；原提交证据快照未改动，可签发新的纠错凭据。",
                "recheck": _deep_copy(recheck),
                "slip": self.slip_detail(doc, slip),
            }

    # ----- 写操作 10：从原单确认采用（凭据核销 + 唯一一次） -----------------

    def confirm_adoption(self, payload: dict[str, Any]) -> dict[str, Any]:
        code = str(payload.get("code") or payload.get("credential_code") or "").strip()
        slip_ref = payload.get("slip_ref") or payload.get("slip_id")
        with self._transaction() as doc:
            attempt_id = int(doc["seq"].get("attempt", 0)) + 1
            doc["seq"]["attempt"] = attempt_id
            credential = self.find_credential(doc, code) if code else None
            slip = self.find_slip(doc, slip_ref) if slip_ref is not None else None
            if slip is None and credential is not None:
                slip = self.find_slip(doc, credential.get("slip_id"))
            if slip is None:
                return {"ok": False, "message": "缺少续办联或纠错凭据，无法确认采用"}
            target_case = slip["case_no"]
            attempt = {
                "id": attempt_id,
                "at": now_text(),
                "credential_code": code or "(空)",
                "target_case_no": target_case,
                "target_slip_id": slip["id"],
                "target_slip_no": slip["slip_no"],
                "allowed": False,
                "reason": "",
                "kind": "confirm",
            }
            decision = self.find_decision(doc, slip.get("decision_id"))

            # 已办结 → 重复确认一律拒绝（只有一次可以采用的确认）
            if slip.get("confirmed_at") or (decision and decision.get("status") == DECISION_EFFECTIVE):
                attempt["reason"] = "该原请求已经完成确认采用；一次复核只有一次可以采用的确认，重复确认不予采用"
                doc["access_attempts"].append(attempt)
                self._add_event(doc, slip["id"], "confirm_duplicate_denied",
                                f"重复确认被拒绝：{attempt['reason']}（凭据 {code}）", actor="确认采用")
                return {"ok": False, "error_code": "CONFIRM_ALREADY_ADOPTED",
                        "message": attempt["reason"], "reason": attempt["reason"],
                        "slip": self.slip_detail(doc, slip)}

            if credential is None:
                attempt["reason"] = f"纠错凭据 {code or '（未提供）'} 不存在"
                doc["access_attempts"].append(attempt)
                return {"ok": False, "error_code": "CREDENTIAL_NOT_FOUND", "message": attempt["reason"],
                        "slip": self.slip_detail(doc, slip)}
            if credential.get("status") == CRED_USED:
                attempt["reason"] = f"凭据 {code} 已用于唯一一次确认采用（{credential.get('used_at')}），不能再次采用"
                doc["access_attempts"].append(attempt)
                return {"ok": False, "error_code": "CREDENTIAL_USED", "message": attempt["reason"],
                        "slip": self.slip_detail(doc, slip)}
            if credential.get("status") == CRED_INVALID:
                attempt["reason"] = f"凭据 {code} 已失效：{credential.get('invalid_reason') or '证据版本不匹配'}；请重新核对后签发新凭据"
                doc["access_attempts"].append(attempt)
                slip["last_denial"] = {"at": attempt["at"], "credential_code": code,
                                        "reason": attempt["reason"], "attempt_id": attempt_id}
                return {"ok": False, "error_code": "CREDENTIAL_INVALID", "message": attempt["reason"],
                        "slip": self.slip_detail(doc, slip)}
            if credential.get("case_no") != target_case or credential.get("slip_id") != slip["id"]:
                bound_decision = self.find_decision(doc, credential.get("decision_id"))
                attempt["reason"] = (
                    f"凭据 {code} 绑定案件 {credential.get('case_no')} / 决定 "
                    f"{bound_decision.get('decision_no') if bound_decision else credential.get('decision_id')}，"
                    f"不能代办当前案件 {target_case} 的确认；原凭据无法跨案代办。"
                )
                doc["access_attempts"].append(attempt)
                slip["last_denial"] = {"at": attempt["at"], "credential_code": code,
                                        "reason": attempt["reason"], "attempt_id": attempt_id}
                self._add_event(doc, slip["id"], "credential_cross_case_denied",
                                f"跨案确认被拒绝：{attempt['reason']}", actor="确认采用")
                return {"ok": False, "error_code": "CREDENTIAL_CASE_MISMATCH", "message": attempt["reason"],
                        "reason": attempt["reason"], "slip": self.slip_detail(doc, slip)}

            # 唯一一次采用：核销凭据、决定生效、回写类别、出确认回执
            adopt_category = str(payload.get("category") or decision.get("category") or "")
            at = now_text()
            credential["status"] = CRED_USED
            credential["used_at"] = at
            decision["status"] = DECISION_EFFECTIVE
            decision["effective_category"] = adopt_category
            slip["confirmed_at"] = at
            slip["updated_at"] = at
            prediction = self.find_prediction(doc, slip.get("prediction_no"))
            if prediction is not None:
                prediction["effective_category"] = adopt_category
                prediction["status"] = "已确认"
            case = self.find_case(doc, slip["case_no"])
            if case is not None:
                case["effective_category"] = adopt_category
            confirm_receipt = self._add_receipt(
                doc,
                kind="采用确认回执",
                title=f"从原单唯一确认采用改类：{decision['decision_no']} 类别「{adopt_category}」生效；凭据 {code} 已核销",
                slip_id=slip["id"],
                decision_id=decision["id"],
                ref_type="decision",
                ref_id=decision["id"],
                receipt_no=f"CONF-2026-{decision['id']:04d}",
            )
            slip["confirm_receipt_no"] = confirm_receipt["receipt_no"]
            attempt["allowed"] = True
            attempt["reason"] = f"凭据 {code} 校验通过，确认采用「{adopt_category}」，本凭据确认权限已核销"
            doc["access_attempts"].append(attempt)
            self._add_event(
                doc, slip["id"], "confirm_adopted",
                f"从原单重试确认：凭据 {code} 校验通过，改类决定 {decision['decision_no']} 唯一生效，"
                f"现行类别回写为「{adopt_category}」；生成采用确认回执 {confirm_receipt['receipt_no']}，"
                f"凭据状态置为已使用，后续重复确认将被拒绝。",
                actor=str(payload.get("operator") or "专员确认"),
            )
            return {
                "ok": True,
                "message": f"确认已采用：改类决定 {decision['decision_no']} 生效，案件类别现为「{adopt_category}」；"
                           f"回执 {confirm_receipt['receipt_no']}，凭据 {code} 已核销（仅此一次）。",
                "slip": self.slip_detail(doc, slip),
                "decision": self._decision_dto(doc, decision, prediction),
                "receipt": _deep_copy(confirm_receipt),
                "credential": _deep_copy(credential),
            }


continuation_service = ContinuationService()
