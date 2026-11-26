import pytest

from modules.integration.use_cases.fadada_chain_check import minimal_pdf, run_chain_check


def test_minimal_pdf_is_well_formed():
    data = minimal_pdf()
    assert data.startswith(b"%PDF-1.4")
    assert data.rstrip().endswith(b"%%EOF")
    assert b"xref" in data and b"/Type /Catalog" in data
    # /Length must cover the stream data only; the EOL before ``endstream`` is a marker.
    declared = int(data.split(b"/Length ", 1)[1].split(b" >>", 1)[0])
    body = data.split(b">>\nstream\n", 1)[1].split(b"\nendstream", 1)[0]
    assert declared == len(body)
    # Every xref entry must point at the matching object header.
    entries = data.split(b"xref\n0 6\n", 1)[1].split(b"\n")[:6]
    assert entries[0].endswith(b"f ")
    for number, entry in enumerate(entries[1:], start=1):
        offset = int(entry.split()[0])
        assert data[offset:].startswith(f"{number} 0 obj".encode())


class FakeClient:
    def __init__(self, *, fail_at: str = "", template_visible: bool = True):
        self.fail_at = fail_at
        self.template_visible = template_visible
        self.uploaded: bytes | None = None
        self.payloads: list[dict] = []

    def get_access_token(self):
        if self.fail_at == "token":
            raise _error("100001")
        return "token"

    def get_template_detail(self, token, template_id, **kwargs):
        self.owner_id = kwargs.get("owner_id")
        if not self.template_visible:
            raise _error("211403")
        return {
            "signTemplateId": template_id,
            "signTemplateName": "沐晨测试",
            "signTemplateStatus": "valid",
        }

    def get_upload_url(self, token):
        if self.fail_at == "upload_url":
            raise _error("100001")
        return {
            "uploadUrl": "https://doc-test-os1.fadada.com/x?sign=t",
            "fddFileUrl": "https://doc-test-os1.fadada.com/x",
        }

    def upload_file(self, upload_url, content):
        if self.fail_at == "upload":
            raise _error("403")
        self.uploaded = content

    def process_file(self, token, payload):
        self.payloads.append(payload)
        if self.fail_at == "process":
            raise _error("100001")
        return {"fileIdList": [{"fileId": "file-1", "fileTotalPages": 1}]}

    def create_task(self, token, payload):
        self.payloads.append(payload)
        if self.fail_at == "create_task":
            raise _error("100012")
        return {"signTaskId": "task-1"}


def _error(code: str):
    from modules.integration.adapters.fadada import FadadaError

    return FadadaError("Fadada rejected the request", code=code)


def test_chain_reaches_process_and_stops_before_creating_a_task():
    client = FakeClient()
    result = run_chain_check(client=client)
    assert result["ok"] is True
    assert result["file_id"] == "file-1"
    assert result["task_id"] is None
    assert [step["name"] for step in result["steps"]] == [
        "token",
        "upload_url",
        "upload",
        "process",
    ]
    assert client.uploaded and client.uploaded.startswith(b"%PDF")


def test_chain_creates_a_draft_task_only_when_requested():
    client = FakeClient()
    result = run_chain_check(client=client, create_task=True, actor_name="链路测试")
    assert result["ok"] is True
    assert result["task_id"] == "task-1"
    created = client.payloads[-1]
    assert created["autoStart"] is False
    assert created["actors"][0]["actor"]["notification"] == {"sendNotification": False}


def test_chain_requires_an_actor_name_to_create_a_task():
    client = FakeClient()
    result = run_chain_check(client=client, create_task=True)
    assert result["ok"] is False
    assert result["steps"][-1]["name"] == "create_task"


def test_invisible_template_is_a_warning_not_a_failure():
    client = FakeClient(template_visible=False)
    result = run_chain_check(client=client, template_id="t-1")
    template = next(step for step in result["steps"] if step["name"] == "template")
    assert template["ok"] is False
    assert template["required"] is False
    assert result["ok"] is True


@pytest.mark.parametrize("fail_at", ["token", "upload_url", "upload", "process", "create_task"])
def test_chain_stops_on_the_first_failing_required_step(fail_at):
    client = FakeClient(fail_at=fail_at)
    result = run_chain_check(client=client, create_task=True, actor_name="链路测试")
    assert result["ok"] is False
    assert result["steps"][-1]["name"] == fail_at
