"""复核续办联专用接口。

路由前缀 ``/api/continuation``，在 ``app.routers`` 中先于通用资源路由注册，
避免 ``/api/{module}/{entry_id}`` 抢占两段式路径。业务判断全部在
``app.services.continuation``，路由层只做参数装配与结果透传。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from app.services.continuation import continuation_service as svc

router = APIRouter(prefix="/api/continuation", tags=["复核续办联"])


# ---------------------------------------------------------------------------
# 请求体（全部字段可选，业务校验在领域服务中以 {ok:false,message} 返回）
# ---------------------------------------------------------------------------

class DecisionCreateBody(BaseModel):
    case_no: str | None = None
    prediction_no: str | None = None
    prediction_ref: str | None = None
    specialist: str = "复核专员"
    specialist_id: str | None = None
    opinion: str = ""
    category: str = "物流"
    cited_evidence_ids: list[str] | None = None
    issue_credential: bool = False
    disconnect_after_submit: bool = False


class CredentialBody(BaseModel):
    issued_by: str | None = None


class ClaimBody(BaseModel):
    workstation_id: str | None = None
    workstation_name: str | None = None


class ProcessBody(BaseModel):
    result_category: str | None = None
    note: str | None = None


class LinkBody(BaseModel):
    key: str
    online: bool


class CorrectEvidenceBody(BaseModel):
    explanation: str | None = None
    note: str | None = None
    corrections: list[dict[str, Any]] | None = None


class RecheckBody(BaseModel):
    specialist: str | None = None
    note: str | None = None


class VerifyBody(BaseModel):
    code: str = ""
    credential_code: str | None = None
    case_no: str | None = None
    target_case_no: str | None = None
    slip_ref: str | int | None = None


class ConfirmBody(BaseModel):
    code: str | None = None
    credential_code: str | None = None
    slip_ref: str | int | None = None
    slip_id: int | None = None
    category: str | None = None
    operator: str | None = None


class ReconcileBody(BaseModel):
    actor: str | None = None


def _result(result: dict[str, Any]) -> dict[str, Any]:
    """领域服务已返回完整 JSON 契约，直接透传。"""
    return result


# ---------------------------------------------------------------------------
# 总览 / 清单 / 待办 / 台账
# ---------------------------------------------------------------------------

@router.get("/overview")
def overview() -> dict[str, Any]:
    return svc.overview()


@router.get("/slips")
def list_slips(
    view: str = Query(default="all", pattern="^(all|unclaimed|claimed|recheck|done)$"),
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> dict[str, Any]:
    items = svc.list_slips(view=view, keyword=keyword, status=status)
    return {"items": items, "total": len(items)}


@router.get("/todos")
def todos() -> dict[str, Any]:
    return {"items": svc.todos(), "total": len(svc.todos())}


@router.get("/receipts")
def receipts() -> dict[str, Any]:
    items = svc.list_receipts()
    return {"items": items, "total": len(items)}


@router.get("/access-attempts")
def access_attempts() -> dict[str, Any]:
    items = svc.list_attempts()
    return {"items": items, "total": len(items)}


@router.get("/credentials")
def credentials() -> dict[str, Any]:
    items = svc.list_credentials()
    return {"items": items, "total": len(items)}


@router.post("/reset")
def reset_scenario() -> dict[str, Any]:
    return {"ok": True, "message": "复核续办联演示场景已重置为初始断点状态", **svc.reset()}


# ---------------------------------------------------------------------------
# 链路模拟
# ---------------------------------------------------------------------------

@router.post("/links")
def set_link(body: LinkBody) -> dict[str, Any]:
    return _result(svc.set_link(body.key, body.online))


@router.post("/reconnect-workstation")
def reconnect_workstation() -> dict[str, Any]:
    result = svc.set_link("workstation", True)
    result["message"] = "异地工作台回交链路已恢复联网"
    return result


# ---------------------------------------------------------------------------
# 原单 / 决定 / 证据查询
# ---------------------------------------------------------------------------

@router.get("/decisions/{ref}")
def get_decision(ref: str) -> dict[str, Any]:
    data = svc.get_decision(ref)
    if data is None:
        return {"ok": False, "message": f"改类决定 {ref} 不存在"}
    return {"ok": True, **data}


@router.post("/decisions")
def submit_decision(body: DecisionCreateBody) -> dict[str, Any]:
    return _result(svc.submit_decision(body.model_dump()))


@router.get("/predictions/{ref}")
def get_prediction(ref: str) -> dict[str, Any]:
    data = svc.get_prediction(ref)
    if data is None:
        return {"ok": False, "message": f"预测/证据 {ref} 不存在"}
    return {"ok": True, "prediction": data}


@router.post("/predictions/{ref}/correct-evidence")
def correct_evidence(ref: str, body: CorrectEvidenceBody) -> dict[str, Any]:
    return _result(svc.correct_evidence(ref, body.model_dump(exclude_none=True)))


# ---------------------------------------------------------------------------
# 续办联详情与流转动作
# ---------------------------------------------------------------------------

@router.get("/slips/{ref}")
def get_slip(ref: str) -> dict[str, Any]:
    slip = svc.get_slip(ref)
    if slip is None:
        return {"ok": False, "message": f"复核续办联 {ref} 不存在"}
    return {"ok": True, "slip": slip}


@router.post("/slips/{ref}/credentials")
def issue_credential(ref: str, body: CredentialBody | None = None) -> dict[str, Any]:
    return _result(svc.issue_credential(ref, (body or CredentialBody()).model_dump()))


@router.post("/slips/{ref}/claim")
def claim_slip(ref: str, body: ClaimBody | None = None) -> dict[str, Any]:
    return _result(svc.claim_slip(ref, (body or ClaimBody()).model_dump()))


@router.post("/slips/{ref}/offline-process")
def offline_process(ref: str, body: ProcessBody | None = None) -> dict[str, Any]:
    return _result(svc.offline_process(ref, (body or ProcessBody()).model_dump()))


@router.post("/slips/{ref}/submit-result")
def submit_result(ref: str, body: ProcessBody | None = None) -> dict[str, Any]:
    return _result(svc.submit_result(ref, (body or ProcessBody()).model_dump()))


@router.post("/slips/{ref}/reconcile")
def reconcile(ref: str, body: ReconcileBody | None = None) -> dict[str, Any]:
    return _result(svc.reconcile(ref, (body or ReconcileBody()).model_dump()))


@router.post("/slips/{ref}/recheck")
def recheck(ref: str, body: RecheckBody | None = None) -> dict[str, Any]:
    return _result(svc.recheck(ref, (body or RecheckBody()).model_dump()))


@router.post("/slips/{ref}/confirm")
def confirm_slip(ref: str, body: ConfirmBody) -> dict[str, Any]:
    payload = body.model_dump(exclude_none=True)
    payload.setdefault("slip_ref", ref)
    return _result(svc.confirm_adoption(payload))


# ---------------------------------------------------------------------------
# 凭据校验与唯一确认
# ---------------------------------------------------------------------------

@router.post("/credentials/verify")
def verify_credential(body: VerifyBody) -> dict[str, Any]:
    return _result(svc.verify_credential(body.model_dump(exclude_none=True)))


@router.post("/confirm")
def confirm_adoption(body: ConfirmBody) -> dict[str, Any]:
    return _result(svc.confirm_adoption(body.model_dump(exclude_none=True)))
