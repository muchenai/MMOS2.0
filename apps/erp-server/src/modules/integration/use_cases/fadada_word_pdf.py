"""MMOS 2.18.0 闭环 B：法大大 Word->PDF 两段式静默签、锚点坐标查询、外部认领与催签链接服务。

所有对 FadadaClient 的调用均收敛在 integration 模块内，通过 services.py 对外暴露。
严禁在任何日志或异常信息中打印身份证号、手机号或薪资明文。
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from ..adapters.fadada import FadadaClient, FadadaError
from .file_validation import validate_upload


def _validate_pdf_bytes(data: bytes) -> bool:
    if not isinstance(data, (bytes, bytearray)) or not bytes(data).startswith(b"%PDF-"):
        return False
    from django.core.files.base import ContentFile
    from ninja.errors import HttpError

    try:
        validate_upload(ContentFile(bytes(data), name="contract.pdf"))
    except HttpError:
        return False
    return True


logger = logging.getLogger("modules.integration.fadada_word_pdf")


class FadadaWordPdfError(RuntimeError):
    """Sanitized wrapper for Fadada Word->PDF operations."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        outcome_unknown: bool = False,
        vendor_code: str | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.outcome_unknown = outcome_unknown
        self.vendor_code = vendor_code


def _build_fadada_client() -> FadadaClient:
    service_url = str(getattr(settings, "FADADA_SERVICE_URL", "") or "").strip()
    app_id = str(getattr(settings, "FADADA_APP_ID", "") or "").strip()
    app_secret = str(getattr(settings, "FADADA_APP_SECRET", "") or "").strip()
    if not service_url or not app_id or not app_secret:
        raise FadadaWordPdfError("FADADA_NOT_CONFIGURED", "法大大电子签服务尚未配置")
    timeout = float(getattr(settings, "FADADA_REQUEST_TIMEOUT_SECONDS", 15.0) or 15.0)
    max_bytes = int(getattr(settings, "FADADA_DOWNLOAD_MAX_BYTES", 50 * 1024 * 1024))
    return FadadaClient(
        service_url=service_url,
        app_id=app_id,
        app_secret=app_secret,
        timeout=timeout,
        download_max_bytes=max_bytes,
    )


def _is_unknown_outcome_error(exc: FadadaError) -> bool:
    msg = str(exc).lower()
    if exc.code is not None:
        return False
    return (
        "outcome is unknown" in msg
        or "http status 5" in msg
        or "http status 429" in msg
        or "invalid json" in msg
    )


def _parse_keyword_positions(response: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Normalize Fadada /file/get-keyword-positions response into {keyword: [{pageNo, x, y}]}."""

    raw_items = (
        response.get("items") or response.get("keywordPositions") or response.get("positions") or []
    )
    grouped: dict[str, list[dict[str, Any]]] = {}
    if not isinstance(raw_items, list):
        return grouped

    for item in raw_items:
        if not isinstance(item, dict):
            continue
        keyword = str(item.get("keyword") or item.get("key") or "").strip()
        if not keyword:
            continue
        bucket = grouped.setdefault(keyword, [])
        positions = item.get("positions") or item.get("positionList")
        if isinstance(positions, list):
            for pos in positions:
                if not isinstance(pos, dict):
                    continue
                page_no = pos.get("positionPageNo") or pos.get("pageNo") or pos.get("pageNum") or 1
                extracted = False
                single_coord = pos.get("coordinate")
                if isinstance(single_coord, dict):
                    x = (
                        single_coord.get("positionX")
                        if "positionX" in single_coord
                        else single_coord.get("x")
                    )
                    y = (
                        single_coord.get("positionY")
                        if "positionY" in single_coord
                        else single_coord.get("y")
                    )
                    if x not in (None, "") and y not in (None, ""):
                        bucket.append(
                            {
                                "pageNo": int(page_no),
                                "x": float(x),
                                "y": float(y),
                            }
                        )
                        extracted = True
                if not extracted:
                    coords = pos.get("coordinates") or pos.get("coordinateList")
                    if isinstance(coords, list) and coords:
                        for coord in coords:
                            if not isinstance(coord, dict):
                                continue
                            x = coord.get("positionX") if "positionX" in coord else coord.get("x")
                            y = coord.get("positionY") if "positionY" in coord else coord.get("y")
                            if x not in (None, "") and y not in (None, ""):
                                bucket.append(
                                    {
                                        "pageNo": int(page_no),
                                        "x": float(x),
                                        "y": float(y),
                                    }
                                )
                                extracted = True
                if not extracted:
                    x = pos.get("positionX") if "positionX" in pos else pos.get("x")
                    y = pos.get("positionY") if "positionY" in pos else pos.get("y")
                    if x not in (None, "") and y not in (None, ""):
                        bucket.append(
                            {
                                "pageNo": int(page_no),
                                "x": float(x),
                                "y": float(y),
                            }
                        )
        elif "pageNo" in item or "positionPageNo" in item:
            page_no = item.get("positionPageNo") or item.get("pageNo") or 1
            x = item.get("positionX") if "positionX" in item else item.get("x")
            y = item.get("positionY") if "positionY" in item else item.get("y")
            if x is not None and y is not None:
                bucket.append({"pageNo": int(page_no), "x": float(x), "y": float(y)})
    return grouped


def fadada_upload_and_query_keywords(
    *,
    pdf_bytes: bytes,
    file_name: str,
    keywords: list[str],
    client: FadadaClient | None = None,
) -> dict[str, Any]:
    """Stage A helper: upload PDF to Fadada, process it into fileId, and query anchor positions."""

    if not _validate_pdf_bytes(pdf_bytes):
        raise FadadaWordPdfError("INVALID_PDF", "渲染生成的 PDF 校验未通过", retryable=False)

    fadada = client or _build_fadada_client()
    unique_keywords = list(dict.fromkeys(k.strip() for k in keywords if str(k).strip()))
    try:
        token = fadada.get_access_token()
        upload_meta = fadada.get_upload_url(token, file_type="doc")
        upload_url = str(upload_meta.get("uploadUrl") or "").strip()
        fdd_file_url = str(upload_meta.get("fddFileUrl") or "").strip()
        if not upload_url or not fdd_file_url:
            raise FadadaWordPdfError(
                "FADADA_UPLOAD_URL_MISSING", "法大大未返回有效文件上传地址", retryable=True
            )
        fadada.upload_file(upload_url, pdf_bytes, content_type="application/pdf")

        processed = fadada.process_file(
            token,
            {
                "fddFileUrlList": [
                    {
                        "fileType": "doc",
                        "fddFileUrl": fdd_file_url,
                        "fileName": file_name,
                    }
                ]
            },
        )
        file_list = processed.get("fileIdList") or []
        file_id = ""
        if isinstance(file_list, list) and file_list and isinstance(file_list[0], dict):
            file_id = str(file_list[0].get("fileId") or "").strip()
        if not file_id:
            file_id = str(processed.get("fileId") or "").strip()
        if not file_id:
            raise FadadaWordPdfError(
                "FADADA_FILE_PROCESS_FAILED", "法大大文档处理未返回 fileId", retryable=True
            )

        kw_resp = fadada.get_keyword_positions(
            token,
            {
                "fileId": file_id,
                "keywords": unique_keywords,
                "keywordMatchStrategy": "all",
            },
        )
        positions = _parse_keyword_positions(kw_resp)
        return {
            "file_id": file_id,
            "positions": positions,
        }
    except FadadaWordPdfError:
        raise
    except FadadaError as exc:
        retryable = _is_unknown_outcome_error(exc)
        raise FadadaWordPdfError(
            "FADADA_PREPARE_FAILED",
            "法大大文件上传或锚点坐标查询失败",
            retryable=retryable,
            outcome_unknown=retryable,
            vendor_code=exc.code,
        ) from None


@sensitive_variables()
def fadada_create_word_pdf_sign_task(
    payload: dict[str, Any],
    *,
    client: FadadaClient | None = None,
) -> dict[str, Any]:
    """Stage B single-shot call to /sign-task/create. NEVER auto-retry on unknown outcome."""

    fadada = client or _build_fadada_client()
    try:
        token = fadada.get_access_token()
        data = fadada.create_task(token, payload)
        sign_task_id = str(data.get("signTaskId") or "").strip()
        if not sign_task_id:
            raise FadadaWordPdfError(
                "FADADA_CREATE_UNKNOWN",
                "法大大创建签署任务未返回任务编号，请人工核对",
                retryable=False,
                outcome_unknown=True,
            )
        return {
            "sign_task_id": sign_task_id,
            "raw_status": str(data.get("signTaskStatus") or "launched"),
        }
    except FadadaWordPdfError:
        raise
    except FadadaError as exc:
        unknown = _is_unknown_outcome_error(exc)
        raise FadadaWordPdfError(
            "FADADA_CREATE_UNKNOWN" if unknown else "FADADA_CREATE_REJECTED",
            "法大大发起签署请求结果未知，请核实后通过外部认领或重发处理"
            if unknown
            else f"法大大拒绝创建签署任务（错误码：{exc.code or '未知'}）",
            retryable=False,
            outcome_unknown=unknown,
            vendor_code=exc.code,
        ) from None


@sensitive_variables()
def fadada_get_task_detail(
    sign_task_id: str,
    *,
    include_actors: bool = False,
    client: FadadaClient | None = None,
) -> dict[str, Any]:
    """Read authoritative sign task detail from Fadada /sign-task/get-detail."""

    fadada = client or _build_fadada_client()
    try:
        token = fadada.get_access_token()
        detail = fadada.get_task_detail(token, {"signTaskId": sign_task_id})
        if str(detail.get("signTaskId")) != sign_task_id:
            raise FadadaError("Fadada task detail does not match the requested task")
        if detail.get("signTaskStatus") == "task_finished":
            if detail.get("cancelStatus") or detail.get("faultStatus"):
                raise FadadaWordPdfError("FADADA_TASK_CONFLICT", "签署任务状态异常，请核对")
            finished = str(detail.get("finishTime") or "")
            if len(finished) != 13 or not finished.isascii() or not finished.isdigit():
                raise FadadaWordPdfError("FADADA_FINISH_TIME_INVALID", "签署完成时间异常，请核对")
            detail["finishTime"] = datetime.fromtimestamp(int(finished) / 1000, UTC).isoformat()
        # FASC v5.1 returns actors separately. Only an external claim needs signer identity.
        if include_actors and not detail.get("actors"):
            detail["actors"] = fadada.list_task_actors(token, sign_task_id)
        return detail
    except FadadaError as exc:
        raise FadadaWordPdfError(
            "FADADA_DETAIL_FAILED",
            "暂时无法从法大大查询签署任务详情，请稍后重试",
            retryable=_is_unknown_outcome_error(exc),
            vendor_code=exc.code,
        ) from None


@sensitive_variables()
def fadada_cancel_sign_task(
    *,
    sign_task_id: str,
    reason: str,
    client: FadadaClient | None = None,
) -> dict[str, Any]:
    """Cancel an in-progress Fadada sign task via POST /sign-task/cancel."""

    fadada = client or _build_fadada_client()
    clean_reason = (reason or "").strip()[:200]
    try:
        token = fadada.get_access_token()
        data = fadada.cancel_task(
            token,
            {
                "signTaskId": sign_task_id,
                "terminationNote": clean_reason,
            },
        )
        return {
            "sign_task_id": sign_task_id,
            "raw_status": str(data.get("signTaskStatus") or "revoked"),
        }
    except FadadaWordPdfError:
        raise
    except FadadaError as exc:
        unknown = _is_unknown_outcome_error(exc)
        raise FadadaWordPdfError(
            "FADADA_CANCEL_UNKNOWN" if unknown else "FADADA_CANCEL_FAILED",
            "撤销法大大签署任务请求结果未知，请稍后刷新同步核实"
            if unknown
            else f"法大大撤销签署任务失败（错误码：{exc.code or '未知'}）",
            retryable=unknown,
            outcome_unknown=unknown,
            vendor_code=exc.code,
        ) from None


@sensitive_variables()
def fadada_get_signing_url(
    *,
    sign_task_id: str,
    actor_id: str = "employee",
    client: FadadaClient | None = None,
) -> str:
    """Fetch employee H5 signing URL via /sign-task/actor/get-url."""

    fadada = client or _build_fadada_client()
    try:
        token = fadada.get_access_token()
        data = fadada.get_signing_url(
            token,
            {
                "signTaskId": sign_task_id,
                "actorId": actor_id,
            },
        )
        url = str(data.get("actorSignTaskUrl") or data.get("signTaskUrl") or "").strip()
        if not url:
            raise FadadaWordPdfError("FADADA_SIGNING_URL_EMPTY", "法大大未返回有效的员工签署链接")
        return url
    except FadadaWordPdfError:
        raise
    except FadadaError as exc:
        raise FadadaWordPdfError(
            "FADADA_SIGNING_URL_FAILED",
            f"获取法大大催签链接失败（错误码：{exc.code or '未知'}）",
            vendor_code=exc.code,
        ) from None


@sensitive_variables()
def fadada_download_signed_pdf(
    *,
    sign_task_id: str,
    owner_corp_open_id: str = "",
    client: FadadaClient | None = None,
) -> bytes:
    """Download and validate the finalized signed PDF from Fadada."""

    fadada = client or _build_fadada_client()
    owner_id = (
        owner_corp_open_id.strip()
        or str(getattr(settings, "FADADA_OWNER_OPEN_ID", "") or "").strip()
        or str(getattr(settings, "FADADA_OPEN_CORP_ID", "") or "").strip()
    )
    payload: dict[str, Any] = {
        "signTaskId": sign_task_id,
        "compression": False,
        "downloadMode": "download",
    }
    if owner_id:
        payload["ownerId"] = {"idType": "corp", "openId": owner_id}

    try:
        token = fadada.get_access_token()
        data = fadada.get_download_url(token, payload)
        download_url = str(data.get("downloadUrl") or "").strip()
        if not download_url:
            raise FadadaWordPdfError(
                "FADADA_DOWNLOAD_URL_MISSING", "法大大未返回已签署合同下载地址"
            )
        raw_bytes = fadada.download_file(download_url)
    except FadadaWordPdfError:
        raise
    except FadadaError as exc:
        raise FadadaWordPdfError(
            "FADADA_DOWNLOAD_FAILED",
            "下载法大大已签署合同失败",
            retryable=True,
            vendor_code=exc.code,
        ) from None

    if not _validate_pdf_bytes(raw_bytes):
        raise FadadaWordPdfError("INVALID_SIGNED_PDF", "下载的已签署合同不是有效的 PDF 文件")
    return raw_bytes


def notify_contract_needs_review(
    *,
    contract_id: int,
    batch_id: int | None,
    person_id: int | None,
    error_code: str,
) -> bool:
    """Emit a strictly sanitized alert for NEEDS_REVIEW contracts (zero PII / salary)."""

    logger.warning(
        "contract_dispatch_needs_review contract_id=%s batch_id=%s person_id=%s error_code=%s",
        contract_id,
        batch_id,
        person_id,
        error_code,
    )
    chat_id = str(getattr(settings, "FEISHU_CONTRACT_ALERT_CHAT_ID", "") or "").strip()
    if not chat_id:
        return False
    try:
        from ..feishu.bot_client import FeishuBotClient

        text = (
            f"【合同发单待核对】合同 #{contract_id}（批次 #{batch_id or '-'}）"
            f"在调用法大大创建签署任务时结果未知（错误码：{error_code}），系统已拦截自动重发，"
            "请在「人员合同管理」核实后执行外部认领或重发。"
        )
        FeishuBotClient("hr").send_text(
            chat_id,
            text,
            receive_id_type="chat_id",
            message_key=f"contract-needs-review:{contract_id}:{error_code}",
        )
        return True
    except Exception:
        logger.warning(
            "contract_dispatch_needs_review_notify_failed contract_id=%s",
            contract_id,
        )
        return False
