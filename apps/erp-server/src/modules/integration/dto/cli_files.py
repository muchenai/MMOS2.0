"""通用 CLI 文件委托允许的项目用途，同时用于参数契约及实际文件读取。"""

from typing import Annotated, Literal, get_args

from pydantic import Field

from erp_server.business import PositiveId

CliProjectFilePurpose = Literal["EVIDENCE", "ACCEPTANCE", "PROFIT", "SIGNING", "INVOICE"]
CLI_PROJECT_FILE_PURPOSES = get_args(CliProjectFilePurpose)
CliProjectFileId = Annotated[
    PositiveId,
    Field(json_schema_extra={"x-allowed-file-purposes": list(CLI_PROJECT_FILE_PURPOSES)}),
]
