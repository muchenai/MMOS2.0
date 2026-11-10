"""仅供HR公开准备服务使用；没有开放可绕过审批的HTTP写接口。"""

from datetime import date

from pydantic import Field, StrictInt

from erp_server.business import StrictSchema


class WorkLocationPreparationInput(StrictSchema):
    work_location_id: StrictInt = Field(gt=0)
    business_day: date
    expected_assignment_version: StrictInt = Field(ge=0)
