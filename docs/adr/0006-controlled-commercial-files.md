# 0006 — Commercial foundation controlled files

Status: Accepted, 2026-09-30

Quotation and acceptance attachments belong to `integration.FileObject`, with an additive migration preserving the historical JSON table. Domain permissions are checked by the public annotation service on every upload, download and reference. Upload checks permissions before storage and rechecks under the short DB transaction after storage. Storage network calls do not hold the organization mutation lock.

Use Pillow to decode and verify PNG/JPEG/WebP, and pypdf to parse PDF. DOCX/XLSX require bounded ZIP packages, parsed XML, expected content types and no macros or embedded objects. Ordinary hyperlinks are allowed. These validators establish a strict supported set; they do not constitute a malware scanner. Evidence must be an image. Files are downloaded as attachments with nosniff and private/no-store via a Session-protected FileResponse for both local Storage and TOS. No public local MEDIA URL or storage key is returned.

New stored objects are deleted if DB persistence or authorization fails. Cleanup failure emits a safe error code without object key or exception contents; remote storage cannot be rolled back atomically. Real TOS credential verification is a separate deployment check. The business database must receive the complete migration graph before restarting services with the additive model fields.
