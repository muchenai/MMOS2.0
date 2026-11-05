from typing import Literal

from ninja import Schema


class FilePreviewInfo(Schema):
    name: str
    content_type: str
    size: int
    preview_kind: Literal["image", "pdf", "unsupported"]
