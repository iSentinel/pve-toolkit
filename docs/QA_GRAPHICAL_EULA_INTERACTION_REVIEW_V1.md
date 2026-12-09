# Graphical installer readiness and held EULA interaction review

## Observed result

The exact Graphical Readiness Probe Plan V1 was approved for one attempt.
Gateway `job_01M9E1XHYF00W8YKE36S7PB8TD` exited 0. One default-menu Enter,
no Down, no mouse input, no EULA acceptance, and no installation were
requested. The graphical EULA at 60.11 seconds was clear and no KVM warning
was visible. Early-stop review `job_01M9E216DQ0020SZV7X4VQSG0B` exited 0;
observation ended at 80.92 seconds. Independent readback
`job_01M9E22QC200NQ3P258725C5BV` exited 0, verified five frame hashes,
exact attempt/result hashes, stopped state, config, generated argv,
observed volume inventory, ISO, other configs/storage and no runtime or
own temporary paths. Receipt bytes remain on the host. This is not disk
content integrity, complete isolation, or proof of guest nested KVM.

## Independent next gate (draft only)

The generated argv contains the USB tablet. It does not establish the
active pointer device or its coordinate mapping. The QEMU QMP reference
(https://www.qemu.org/docs/master/interop/qemu-qmp-ref.html, Input section,
reviewed 2026-12-09) describes `query-mice` and `input-send-event`, including
absolute axes in 0..32767. The upstream documentation is not a live
qualification of this host's QEMU 11.1.3 build.

The recorded 1280x800 graphical screen shows the I agree button at the
lower right. The proposed interior pixel is (1230, 773); this is a visual
estimate from the original frame, not a verified input coordinate.
A future exact runner must:

1. Bind the stopped VM, verified ISO/EULA bytes, prior receipt, device and
   configuration pins and a fresh exact reviewed graphical EULA frame.
2. Require a new explicit owner approval including acceptance of the exact
   EULA for that attempt. Require a live `query-mice` observation of one
   current absolute device and the expected QMP capability; fail closed
   on missing, ambiguous or changed pointer/console routing.
3. Permit only one proposed pointer movement, with no button events, and
   obtain a fresh independent visual review of the current frame showing
   the pointer over I agree. If the pointer cannot be reliably seen or
   the display differs, stop without accepting the EULA. Do not infer
   coordinates from QMP success. Recheck the frame and identity immediately
   before action and persist an exclusive fsynced intent.
4. Only after those gates, allow the separately approved one click and
   capture the next screen. No disk selection, Next, password, partitioning
   or installation. No repeat on uncertainty or delivery failure. One
   identity-checked stop, verify postconditions and independently review
   the resulting page before considering any further input.

The held review JSON and local validator describe and check this contract.
They emit no QMP command and grant no execution or click authority. An
integrated executable runner, its tests and a separately reviewed exact
approval plan are still required. Frame capture and input are not atomic.
No independent hard watchdog or full isolation claim. The earlier blocked
builder aggregate resource/deadline test remains blocked; no retry or
circumvention. Assistant dynamic closure and compatibility remain HOLD.

Related local Python regression: 44 tests across five modules, including
12 new held-review tests. No full Python or new JavaScript regression.
Runtime product code unchanged. Publication and native admission HOLD.
