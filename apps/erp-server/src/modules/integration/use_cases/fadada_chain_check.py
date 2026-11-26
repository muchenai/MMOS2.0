"""One-shot connectivity check for the FASC v5.1 transport.

The check walks the same path the onboarding contract provider needs:

    access token -> upload URL -> upload bytes -> file/process -> (optional) sign-task/create

It never starts a sign task: the created task is a draft (``autoStart=false``) that
notifies nobody. The template probe is diagnostic only, because a template that exists
in the Fadada console can still be invisible to the application API.
"""

from __future__ import annotations

import time
from typing import Any

from django.conf import settings

from ..adapters.fadada import FadadaClient, FadadaError


def minimal_pdf(text: str = "MMOS FASC connectivity check") -> bytes:
    """Build a single page PDF without external libraries.

    The Fadada file processor rejects empty or malformed uploads, so the check needs a
    structurally valid PDF rather than random bytes.
    """

    stream = f"BT /F1 16 Tf 60 780 Td ({text}) Tj ET".encode("latin-1", "replace")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>"
        ),
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    output = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_offset = len(output)
    output += f"xref\n0 {len(objects) + 1}\n".encode()
    output += b"0000000000 65535 f \n"
    for offset in offsets:
        output += f"{offset:010d} 00000 n \n".encode()
    output += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n"
    ).encode()
    return bytes(output)


def _client() -> FadadaClient:
    return FadadaClient(
        service_url=getattr(settings, "FADADA_SERVICE_URL", "https://uat-api.fadada.com/api/v5"),
        app_id=getattr(settings, "FADADA_APP_ID", ""),
        app_secret=getattr(settings, "FADADA_APP_SECRET", ""),
        timeout=float(getattr(settings, "FADADA_REQUEST_TIMEOUT_SECONDS", 15)),
    )


def _step(name: str, ok: bool, detail: str, *, required: bool = True) -> dict[str, Any]:
    return {"name": name, "ok": ok, "detail": detail, "required": required}


def run_chain_check(
    *,
    create_task: bool = False,
    template_id: str = "",
    actor_name: str = "",
    actor_phone: str = "",
    client: FadadaClient | None = None,
) -> dict[str, Any]:
    """Execute the transport chain and return ordered step results."""

    client = client or _client()
    steps: list[dict[str, Any]] = []
    result: dict[str, Any] = {"steps": steps, "file_id": None, "task_id": None, "ok": False}

    try:
        token = client.get_access_token()
    except (FadadaError, ValueError) as exc:
        code = getattr(exc, "code", None)
        steps.append(_step("token", False, f"code={code or '-'} {exc}".strip()))
        return result
    steps.append(_step("token", True, "access token cached"))

    # Diagnostic only: the owner filter must be explicit, otherwise a published
    # template is reported as missing (211403) or the list comes back empty.
    if template_id:
        open_corp_id = getattr(settings, "FADADA_OPEN_CORP_ID", "")
        owner_id = {"idType": "corp", "openId": open_corp_id} if open_corp_id else None
        try:
            detail = client.get_template_detail(token, template_id, owner_id=owner_id)
            name = detail.get("signTemplateName") or detail.get("templateName") or "-"
            status = detail.get("signTemplateStatus") or "-"
            steps.append(
                _step(
                    "template",
                    True,
                    f"id={template_id} name={name} status={status}",
                    required=False,
                )
            )
        except FadadaError as exc:
            steps.append(
                _step(
                    "template",
                    False,
                    f"id={template_id} code={exc.code or '-'} (not visible to this owner)",
                    required=False,
                )
            )

    try:
        upload = client.get_upload_url(token)
    except FadadaError as exc:
        steps.append(_step("upload_url", False, f"code={exc.code or '-'} {exc}".strip()))
        return result
    upload_url = upload.get("uploadUrl")
    file_url = upload.get("fddFileUrl")
    if not isinstance(upload_url, str) or not upload_url.strip():
        steps.append(_step("upload_url", False, "response is missing uploadUrl"))
        return result
    steps.append(_step("upload_url", True, "signed URL received"))

    content = minimal_pdf()
    try:
        client.upload_file(upload_url, content)
    except FadadaError as exc:
        steps.append(_step("upload", False, str(exc)))
        return result
    steps.append(_step("upload", True, f"{len(content)} bytes"))

    try:
        processed = client.process_file(
            token,
            {
                "fddFileUrlList": [
                    {
                        "fileType": "doc",
                        "fddFileUrl": file_url,
                        "fileName": f"MMOS-FASC-Check-{int(time.time())}.pdf",
                        "fileFormat": "pdf",
                    }
                ]
            },
        )
    except FadadaError as exc:
        steps.append(_step("process", False, f"code={exc.code or '-'} {exc}".strip()))
        return result
    file_ids = processed.get("fileIdList") or []
    file_id = file_ids[0].get("fileId") if file_ids and isinstance(file_ids[0], dict) else None
    if not file_id:
        steps.append(_step("process", False, "response is missing fileId"))
        return result
    result["file_id"] = str(file_id)
    pages = file_ids[0].get("fileTotalPages")
    steps.append(_step("process", True, f"fileId={file_id} pages={pages}"))

    if create_task:
        if not actor_name.strip():
            steps.append(_step("create_task", False, "--actor-name is required with --create-task"))
            return result
        notification: dict[str, Any] = {"sendNotification": False}
        payload = {
            "initiator": {
                "idType": "corp",
                "openId": getattr(settings, "FADADA_OPEN_CORP_ID", ""),
            },
            "signTaskSubject": f"MMOS FASC 链路自检-{int(time.time())}",
            # A draft task proves creation without sending anything to a real signer.
            "autoStart": False,
            "autoFinish": True,
            "docs": [
                {
                    "docId": "doc1",
                    "docName": "MMOS-FASC-Check.pdf",
                    "docFileId": str(file_id),
                }
            ],
            "actors": [
                {
                    "actor": {
                        "actorId": "actor1",
                        "actorType": "person",
                        "actorName": actor_name.strip(),
                        "permissions": ["sign"],
                        "notification": notification,
                    }
                }
            ],
        }
        if actor_phone.strip():
            notification["notifyWay"] = "mobile"
            notification["notifyAddress"] = actor_phone.strip()
        try:
            created = client.create_task(token, payload)
        except FadadaError as exc:
            steps.append(_step("create_task", False, f"code={exc.code or '-'} {exc}".strip()))
            return result
        task_id = created.get("signTaskId")
        if not task_id:
            steps.append(_step("create_task", False, "response is missing signTaskId"))
            return result
        result["task_id"] = str(task_id)
        steps.append(_step("create_task", True, f"signTaskId={task_id} state=draft"))

    result["ok"] = all(step["ok"] for step in steps if step["required"])
    return result
