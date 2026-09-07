import logging
import re


class SafeRequestLog(logging.Filter):
    def filter(self, record):
        record.msg = re.sub(r"(/[^\s?]*)\?[^\s]*", r"\1?[redacted]", record.getMessage())
        record.args = ()
        return True
