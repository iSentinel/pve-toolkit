# PVE Toolkit 0.1.0 — private Stage 96B-I2V follow-up / I2W

Base `916934a94a636ee4eaa22d513c858a083a4b9415`; archive and bundle
SHA-256 and Git fsck PASS. Retained QA UI now displays narrow historical
claims only, does not restore selected campaign/action inputs, does not
poll automatically or query legacy archive metadata, and expires a manual
observation. Diagnostic context validates the held envelope and bounded
unique reference catalogs, fixes the API timeout argument and rejects late
callbacks. No native ACL, policy trust, freshness or lifecycle authority.

Grouped regression: 972 Python tests / 1102 subtests across 120 files;
107 JavaScript tests (8 focused, 6 new). Six reproducible DEBs, 288 payload
files, zero collisions and six disposable refusal probes; three reports
agree on hashes, only QA changed. Structural audit PASS, external rights
unverified. See `docs/STAGE96BI2V_I2W_EVIDENCE.json`.

Next I2X: prerequisite preview bounded projection, exact response schema,
observation timestamps and expiry. Initial source review completed; no
I2X runtime changes yet. Current UI tests use isolated mocks, not real
ExtJS/PVE. Browser timers are cooperative, not hard transport deadlines;
request callbacks can outlive expiry but must not update the current view.
No proof of complete cluster membership, authenticated policy or native
state. Replacement runner, pmxcfs, ACL, containment, installation/removal
and publication remain HOLD. No production or remote changes.
