"""Versioned data schemas for the employee CLI authorization pages."""

from ninja import Schema


class DeviceInfo(Schema):
    id: str
    device_name: str
    verification_code: str
    scopes: list[str]
    status: str
    expires_at: str
    object_scope: str


class DeviceCreated(DeviceInfo):
    instance_id: str
    device_secret: str
    interval: int
    verification_uri: str


class TokenPair(Schema):
    grant_id: str
    grant_expires_at: str
    instance_id: str
    access_token: str
    refresh_token: str
    access_expires_at: str
    refresh_expires_at: str


class GrantInfo(Schema):
    id: str
    device_name: str
    scopes: list[str]
    expires_at: str
    revoked_at: str | None


class GrantPage(Schema):
    items: list[GrantInfo]


class ActorInfo(Schema):
    id: int
    display_name: str


class CliSession(Schema):
    instance_id: str
    actor: ActorInfo
    grant: GrantInfo


class Revoked(Schema):
    revoked: bool


class Cancelled(Schema):
    cancelled: bool
