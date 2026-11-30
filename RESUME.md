# PVE Toolkit 0.1.0 — private development

The current source is prepared for a new single-root local repository and independent export. No remote repository is configured or authorized. Audit a repository worktree with `python3 tools/source_scope_audit.py --root . --working-tree`; audit an extracted source archive with `python3 tools/source_scope_audit.py --root .` (strict, no Git metadata permitted). Run offline tests with `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests` and `node --test tests/*_test.js`.

Current offline results: 537 Python / 93 JavaScript tests passed; 217 Python AST / 47 JavaScript syntax checks; six matching reproducible DEBs, 286 payload files, three conffiles, zero collisions and six refusal probes. Package trees are unchanged from the verified offline package evidence. Twelve packaged Time Sync tests and separate identity-policy regression overlay (64 Python / four JavaScript) passed on the matching package payload. No live installation or hardware qualification.

Next: inventory and scope external historical files independently from product source. Continue Virtual NVMe Perl capture and remaining native qualification work in ROADMAP.md. Installation, removal and publication HOLD; no remote or server changes authorized.
