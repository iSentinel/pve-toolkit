# Private archive payload audit

Run `PYTHONDONTWRITEBYTECODE=1 python3 tools/private_payload_audit.py --root .` from the checkpoint root. The disposable audit compares guarded DEB payloads with source bytes, modes, ownership and timestamps. Current source: 287 files, three conffiles, zero collisions, six matching archive hashes. This is not installation or runtime qualification. See PRIVATE_PAYLOAD_EVIDENCE.json.
