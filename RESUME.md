# PVE Toolkit 0.1.0 — local regression complete, 2026-12-13

Restored the V4 Git bundle at fec144153d0590c571f1d64b5a04deda24fb05a6
and applied the five subsequent review patches locally. The previous 42-module
gap in docs/QA_EXTENDED_OFFLINE_REGRESSION_REVIEW.md is now closed.

Python 3.13.5, Loguru 0.8.0, Rich 15.0.0, cryptography 43.0.0, Node 24.24.0.
The initial environment lacked dependencies, allowed group writes and blocked
test sockets. The final run used a disposable copy, umask 022, disabled bytecode
writes, local socket fixtures and disposable signing keys. All 1,371 Python
and 117 JS tests passed. Six private packages reproduced. See ROADMAP.md.

Gateway job job_01M9QAPNFT00428YAZD2CBQFQV verified seven manifests, the V1
plan, runner and transport. VM 117 was stopped and six records absent.
V4 prefix observation is complete. Do not replay V4 or retry blocked V1.

Next dependency is an admitted operational report producer and independent
retention of context and receipt pins. See docs/QA_DIAGNOSTIC_OPERATIONAL_ADOPTION_REVIEW.md.
Keep installation, operational integration, native qualification and publication on hold.
