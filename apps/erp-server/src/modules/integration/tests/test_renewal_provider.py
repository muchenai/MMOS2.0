from copy import deepcopy

import pytest

from modules.integration.adapters.fadada_provider import FadadaConfigurationError
from modules.integration.adapters.fadada_renewal import FadadaRenewalProvider
from modules.integration.feishu.event_verifier import VerificationError
from modules.integration.use_cases.renewal_notifications import receive_renewal_card


def test_renewal_payload_reuses_template_and_rejects_missing_embedded_variables(settings):
    settings.FADADA_OPEN_CORP_ID = "test-corp"
    template = {
        "signTemplateId": "test-template",
        "actors": [
            {
                "actor": {
                    "actorId": "employee",
                    "actorName": "${person.name}",
                    "identNameForMatch": "${person.name}",
                },
                "fillFields": [
                    {"controlId": "salary", "controlValue": "日薪 {{salary.amount}} 元"}
                ],
            }
        ],
    }
    settings.FADADA_RENEWAL_TEMPLATE_PAYLOADS = {"实习生协议": deepcopy(template)}
    provider = FadadaRenewalProvider(client=object())
    context = {
        "person": {"name": "合成签约人", "employee_no": "MCE00000001"},
        "salary": {"amount": "182.73"},
        "renewal": {"renewal_type": "实习生协议", "reference": "test:1:1"},
    }
    result = provider.build_renewal_payload(context)
    assert result["transReferenceId"] == "test:1:1"
    assert result["actors"][0]["fillFields"][0]["controlValue"] == "日薪 182.73 元"
    assert settings.FADADA_RENEWAL_TEMPLATE_PAYLOADS["实习生协议"] == template
    context["salary"] = {}
    with pytest.raises(FadadaConfigurationError):
        provider.build_renewal_payload(context)


def test_card_without_valid_transport_signature_cannot_submit_business_decision(settings):
    settings.FEISHU_HR_EVENT_ENCRYPT_KEY = "test-key"
    settings.FEISHU_HR_EVENT_VERIFICATION_TOKEN = "test-token"
    with pytest.raises(VerificationError):
        receive_renewal_card(
            b'{"token":"test-token","header":{"event_type":"card.action.trigger"}}', {}
        )
