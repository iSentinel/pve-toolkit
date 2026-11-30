# Diagnostics support scope

The retired Core collector aggregates host configuration, VM inventory, optional module evidence, and retained performance records. Node `Sys.Syslog` alone is not sufficient evidence of authorization to disclose every item. Redaction is not a substitute for authorization. The Core bundle API and corresponding browser collection/download actions are removed from the private candidate. The CLI refuses historical collection, polling, cancellation and latest-archive commands before invoking their backends. Package status and help remain available. No historical archive is read, migrated or deleted by this change.

The legacy helper implementations remain in source for dependency review; importable functions, the defect-bundle utility, QA consumers and separate module collectors are not covered by this admission hold. They require explicit independent review before release. QA dependent on the retired Core collector is blocked until a replacement is qualified.

The next observation export must use only current already-visible data, carry exact node/source scope and distinguish unavailable from observed empty. No server-side archive discovery, automatic collection or hidden privileged command may be triggered by export. Future persistent support artifacts require per-artifact authorization, versioned state, bounded collection, explicit retention, and isolated live ACL qualification.

## log observation report

The new explicit export is a browser-local text report with schema
`pve-toolkit/log-observation/1`. It contains the selected node and source,
client-side UTC receipt timestamp, and counts of the currently filtered records
by recognized severity (including unknown). It excludes record messages,
raw records, structured context and filter search text. It makes no additional
API request, creates no server-side file and does not discover archives. A valid
empty response produces a zero-count report; pending, failed, destroyed or
mismatched observations cannot be exported. The same node/source/generation
check also gates the existing raw visible-log export. This is not a complete
history, health verdict, redacted raw-log export, or replacement for a full
support archive. Browser receipt time is not a trusted host timestamp.

### Time Sync collector hold
Time Sync archive create, last and download are refused through external HTTP (including peer forwarding), native worker admission and the three importable archive entry points. The UI no longer offers these actions or automatic download. Legacy files are not read, migrated, pruned or deleted by these entry points. Private collector helpers and dormant transport remain for dependency review. No replacement server archive has been qualified. Other module collectors and direct journal/audit access still need independent scope review.

### retired transport physically removed
Time Sync no longer ships the old collector or archive download transport. Legacy public calls still refuse. Peer and loopback proxy transport reject archive markers; peer reads at most 8 MiB plus one sentinel byte, while the Perl check is after buffering. Old files remain untouched. No replacement server archive or cross-node TLS qualification is claimed.

### SR-IOV archive hold
Legacy SR-IOV collection, list, download and persistent log APIs refuse before forwarding. Collector internals and file response transport removed; old files and protective recovery data retained. Core uses the native SR-IOV service journal. No independent server archive or live ACL qualification. Existing audit writer and legacy rotation remain pending review.

### independent SR-IOV journal lifecycle
Retired JSONL writer/readers, package-owned log rotation, dormant old log/archive creation and destructive postrm removed. Fixed structured metadata is emitted to native service logging; boot restore gets its own fixed native journal selector. Other raw messages are not claimed sanitized. Protective recovery data is not migrated or removed.
