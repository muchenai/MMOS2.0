"""Frozen v1 archive format shared by the compatibility command and migration 0163.

Each LF-terminated Fernet token decrypts to one UTF-8 JSON [section, record].
The final encrypted manifest lists the count and SHA-256 of the canonical JSON
lines in each section, including empty sections. No plaintext spool is created.
"""

import hashlib
import json
import os
import stat
import tempfile
from datetime import date
from pathlib import Path
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken

ARCHIVE_ENV = "MMOS_ATTENDANCE_RETIREMENT_ARCHIVE"
KEY_ENV = "MMOS_ATTENDANCE_RETIREMENT_KEY_FILE"
FORMAT = "pm-attendance-retirement-v1"


class RetirementError(RuntimeError):
    """Only static reason codes or safe counts belong in these messages."""


def _serialize(value):
    if isinstance(value, date):
        # DjangoJSONEncoder truncates datetimes to milliseconds.
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    raise TypeError("unsupported_retirement_field")


def canonical(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=_serialize
    ).encode("utf-8")


def _transcribe(sections, emit):
    inventory = {}
    for section, records in sections:
        digest = hashlib.sha256()
        count = 0
        for record in records:
            line = canonical([section, record]) + b"\n"
            emit(line)
            digest.update(line)
            count += 1
        inventory[section] = {"count": count, "sha256": digest.hexdigest()}
    emit(canonical(["manifest", {"format": FORMAT, "sections": inventory}]) + b"\n")
    return {section: entry["count"] for section, entry in inventory.items()}


def _verify(path, box, sections):
    with path.open("rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise RetirementError("retirement_archive_regular_file_required")

        def compare(expected):
            # Bound the read by the padded Fernet frame size for this exact row.
            ciphertext_size = 16 * (len(expected) // 16 + 1)
            token_size = 4 * ((57 + ciphertext_size + 2) // 3)
            line = stream.readline(token_size + 2)
            if len(line) != token_size + 1 or not line.endswith(b"\n"):
                raise RetirementError("retirement_archive_mismatch")
            if box.decrypt(line[:-1]) != expected:
                raise RetirementError("retirement_archive_mismatch")

        counts = _transcribe(sections, compare)
        if stream.read(1):
            raise RetirementError("retirement_archive_mismatch")
        return counts


def _publish(path, box, sections):
    # Hard-linking a complete sibling file is atomic and cannot replace an
    # existing archive. Reruns verify any already published file byte for byte.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        staged = Path(temporary.name)
    try:
        with staged.open("wb") as stream:
            _transcribe(sections(), lambda line: stream.write(box.encrypt(line) + b"\n"))
            stream.flush()
            os.fsync(stream.fileno())
        counts = _verify(staged, box, sections())
        try:
            os.link(staged, path)
        except FileExistsError:
            return _verify(path, box, sections())
        if os.name == "posix":
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        return counts
    finally:
        staged.unlink(missing_ok=True)


def checked_archive(archive_path, key_path, sections, *, create=False):
    if not archive_path or not key_path:
        raise RetirementError("retirement_archive_and_key_file_required")
    path, key = Path(archive_path), Path(key_path)
    if not path.is_absolute() or not key.is_absolute() or path == key:
        raise RetirementError("retirement_archive_requires_separate_absolute_paths")
    try:
        if not key.is_file():
            raise RetirementError("retirement_archive_key_unavailable")
        with key.open("rb") as secret:
            material = secret.read(48)
        if len(material) >= 48:
            raise RetirementError("retirement_archive_key_invalid")
        box = Fernet(material.strip())
        if path.is_file():
            return _verify(path, box, sections())
        if create and not os.path.lexists(path):
            return _publish(path, box, sections)
    except InvalidToken:
        raise RetirementError("retirement_archive_authentication_failed") from None
    except (OSError, ValueError):
        # Neither a filesystem path nor record contents should reach a migration log.
        raise RetirementError("retirement_archive_or_key_unreadable") from None
    raise RetirementError("retirement_archive_file_required")
