"""Keep PostgreSQL timestamp precision in finance conversion keys and previews."""

from datetime import datetime

from django.core.serializers.json import DjangoJSONEncoder


class FinanceConversionJSONEncoder(DjangoJSONEncoder):
    def default(self, value):
        if isinstance(value, datetime):
            return value.isoformat(timespec="microseconds").replace("+00:00", "Z")
        return super().default(value)
