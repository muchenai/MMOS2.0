from ninja import Schema


class OperatingAmountPermissions(Schema):
    value: bool = False
    cost: bool = False
    profit: bool = False
