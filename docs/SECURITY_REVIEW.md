# Security and privacy review

Scope: v4.0.0, local single-user deployment. Each control below was reviewed against the code and has a test where noted.

| Risk | Control | Evidence |
|---|---|---|
| Uploaded holdings files stolen from disk | Fernet (AES-128-CBC + HMAC) encryption at rest; key from env or a 0600 key file; hashed file names; per-user directories | `security/filestore.py`; `test_uploads_encrypted_scoped_and_deletable` |
| Files kept indefinitely | TTL purge (default 24 h) on every store operation; delete per file, per session, or all | `test_uploads_expire`; `DELETE /api/uploads` |
| Malicious file types | Extension allow-list, magic-byte check, 25 MB limit, user id path-traversal guard | `test_upload_validation_rejects_bad_files` |
| Prompt injection in screenshots, PDFs or sheets | Extracted text is data only; it never reaches an LLM prompt as instructions. The vision prompt says image text is untrusted. Output is schema-constrained and validated. UI escapes all extracted text (`esc()`) | `test_embedded_instructions_are_data_and_pii_is_redacted` |
| PII leakage | PAN, email, phone, demat and client IDs redacted from stored text; account IDs replaced by a truncated SHA-256 fingerprint; raw file names not returned | same test; API scoping test |
| Cross-user access | Uploads and journal scoped by `X-PIA-User` | scoping test |
| Broker credential exposure | No broker integration; the upload screen states that broker passwords are never requested; no password fields exist | code review |
| Accidental trading | No order code; journal rejects any "executed" state | `test_journal_accountability_and_monitoring` |
| Network exposure | Binds to 127.0.0.1; no auth by design | `api/app.py:main` |
| Cloud data egress | Claude vision is off unless enabled per upload or by env; the UI states images will be sent to Anthropic | `ocr.available_backends` |

## Residual risks and recommendations

- **No authentication.** `X-PIA-User` is a label, not identity. Do not run on a shared host or bind to 0.0.0.0 without adding real auth and TLS.
- **Key on the same disk.** The default `.key` file sits in the upload directory; set `PIA_SECRET_KEY` from a keychain for stronger separation.
- **The SQLite journal and in-memory sessions are not encrypted.** The journal holds symbols and actions, not account ids. Use full-disk encryption (FileVault).
- **Dependency risk.** Pin and audit `requirements.txt` (`pip-audit`) before wider use.
- Rate limiting and CSRF are not implemented; they only matter if the app is exposed beyond localhost.
