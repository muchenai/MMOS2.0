from io import BytesIO
from zipfile import ZipFile

import pytest
from django.core.files.base import ContentFile
from ninja.errors import HttpError

from modules.integration.use_cases.contract_attachments import _validation
from modules.integration.use_cases.file_validation import validate_upload


def linked_document(*, macro=False, invalid_main=False):
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.'
            'openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        )
        archive.writestr(
            "word/document.xml",
            "<invalid/>"
            if invalid_main
            else '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>',
        )
        archive.writestr(
            "_rels/.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
            'officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            "</Relationships>",
        )
        archive.writestr(
            "word/_rels/settings.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId2" TargetMode="External" Type="http://schemas.openxmlformats.org/'
            'officeDocument/2006/relationships/attachedTemplate" Target="file:///C:/template.dotx"/>'
            "</Relationships>",
        )
        if macro:
            archive.writestr("word/vbaProject.bin", b"macro")
    return stream.getvalue()


def test_contract_archive_accepts_external_office_relationships_download_only():
    data = linked_document()
    with pytest.raises(HttpError):
        validate_upload(ContentFile(data, name="contract.docx"))
    assert _validation("contract.docx", data) == ("application/octet-stream", False)


@pytest.mark.parametrize("options", [{"macro": True}, {"invalid_main": True}])
def test_contract_archive_keeps_office_structure_and_active_content_checks(options):
    with pytest.raises(ValueError, match="contract_attachment_invalid"):
        _validation("contract.docx", linked_document(**options))
