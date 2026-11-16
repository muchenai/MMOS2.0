"""Launch a single verified template task using FASC OpenAPI v5.1."""

from .fadada import FadadaClient, FadadaError


class FadadaTemplateLauncher:
    def __init__(self, client: FadadaClient):
        self._client = client

    def launch(self, payload: dict) -> str:
        result = self._client.create_from_template(self._client.get_access_token(), payload)
        task_id = result.get("signTaskId")
        if not isinstance(task_id, str) or not task_id.strip():
            raise FadadaError("Fadada task creation returned no task ID")
        return task_id
