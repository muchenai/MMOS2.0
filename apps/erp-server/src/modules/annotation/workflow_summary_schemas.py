from ninja import Schema


class ApplicationSummary(Schema):
    visible: int
    pending: int
    my_drafts: int
    my_returned: int


class TrialSummary(Schema):
    in_progress: int
    retrospective: int
    succeeded: int
    failed: int
