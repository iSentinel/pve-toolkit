# Country initial-focus V4 — pre-dispatch cleanup correction

Private Stage 96B-I3. The owner approved V3 (SHA-256 `31ca74f98075b11f31020cc0cda20be047891ff1d1139d8e4001c3e192ab66d1`), but it was not dispatched. During final review, two new initial-focus captures were found missing from the cleanup allowlist. Actual V3 cleanup AST reproduced the failure on inert files: `unexpected temp entry`. Both files would remain if encountered first; cleanup order may otherwise cause partial deletion. No live V3 input, attempt or receipt was created. Read-only Gateway job `job_01M9F15TM0005S0B75213DWKNB` exit 0 confirms stopped VM 117, exact config, absent V3 attempt/result/intents/temp, no active tasks and sole 32 GiB volume.

V4 preserves V3 observation and input limits, fixes the two missing names, validates the complete temporary inventory before unlinking, refuses unexpected names/non-regular files/hardlinks, and checks the superseded V3 receipt and temporary paths absent twice before starting. V3 is superseded, not to be used. No change to guest input behavior; AST comparison of existing functions found only the Country intent schema revision change. Cleanup still depends on the host and cannot guarantee completion under host failure or concurrent modifications. No broad deletion, retries or installation authority.

## Validation

Restored `cf56932f0a0f174d1d92270b415a7ce1032f1023`: 15/15 manifest, 813/813 archive files, Git fsck and 186 V3 synthetic tests PASS. V4 passed 203 synthetic cases (17 added: eight real inert-temp cleanup cases and nine superseded-V3 checks). Related Python unittest: 111/111. Changed helper and test function lengths and structural source audit PASS. Strict 19-component transport decoded and pinned locally, 60,017 encoded bytes, 183,516 decoded bytes. No live transport of V4 or execution performed. Product runtime unchanged. No full regression rerun.

## Next gate

New immutable plan SHA-256 `8e57cb776179f6a1102d3ce44daf311c41484b5c99634c632402a21a81331254`, runner `de5130498e77c02c756fb41bb71ba63bfbf433c2fd7e28278e1a911278087d63`, scope unchanged `ONE_PVETK_VM117_GRAPHICAL_COUNTRY_PREFIX_INITIAL_FOCUS_OBSERVATION_ONLY`. New explicit owner approval and exact EULA acceptance required. Country selection, timezone/keyboard changes, additional Next, credentials, installation, full containment, hard watchdog, native qualification and publication HOLD.
