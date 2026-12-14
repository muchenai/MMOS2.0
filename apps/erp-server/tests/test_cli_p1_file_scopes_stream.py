from io import BytesIO

import pytest
from django.http import FileResponse

from erp_server.cli import CliError, bound_stream_response


@pytest.mark.django_db
@pytest.mark.parametrize("declared_length", [None, "1", "6"])
def test_oversize_stream_releases_open_file_even_with_unreliable_length(declared_length):
    stream = BytesIO(b"sample")
    response = FileResponse(stream)
    if declared_length is None:
        del response["Content-Length"]
    else:
        response["Content-Length"] = declared_length
    with pytest.raises(CliError) as failure:
        bounded = bound_stream_response(response, max_bytes=5)
        next(iter(bounded.streaming_content))
    assert failure.value.code == "FILE_TOO_LARGE"
    assert stream.closed
