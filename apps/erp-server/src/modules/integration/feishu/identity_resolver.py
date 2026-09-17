from modules.integration.feishu.contact_client import FeishuContactClient


def default_fetch_contact(user_id: str) -> dict:
    return FeishuContactClient().fetch_contact(user_id)


def resolve_employee_no(user_id: str, fetch_contact=default_fetch_contact) -> str:
    if not user_id:
        raise ValueError("identity_missing")
    try:
        contact = fetch_contact(user_id)
    except Exception as exc:
        raise ValueError("identity_lookup_failed") from exc
    employee_no = contact.get("employee_no") if isinstance(contact, dict) else None
    if not isinstance(employee_no, str) or not employee_no.strip():
        raise ValueError("employee_no_missing")
    return employee_no.strip()
