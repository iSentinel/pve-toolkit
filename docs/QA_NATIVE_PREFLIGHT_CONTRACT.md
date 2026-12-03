# Native preflight claim contract — HOLD

`tools/qa_native_preflight.py` validates canonical supplied bytes against
an independently supplied plan digest, preflight digest, shared pins and
boot/scope/namespace/owner identity pins. Preflight binds the shared plan
pins rather than the complete plan hash, avoiding a circular digest.
Two ordered samples with a strictly positive interval no greater than
five seconds must claim identical identity, exact proposed controller
caps, an empty domain leaf, no child cgroups, no subtree controllers,
no swap, and available kill control. The no-swap and five-second bounds
are provisional conservative design choices, not measurements.

All claims and identity hashes are untrusted inputs unless independently
acquired and authenticated. Monotonic timestamps cannot establish freshness
by themselves. A matching record still returns all authority flags false.
No native acquisition, executable authentication, cgroup changes or
installation occur here. No real lab or owner approval is asserted.

## Next: acquisition and reconciliation review (started)

The existing `cgroup_containment_observation.py` observes only the visible
root, membership class and control presence. It does not authenticate
an exact delegated leaf, owner or boot identity, or collect the controller
values. A future acquisition contract must use a separately approved
scope, bounded descriptor-relative read-only acquisition, corroborate
mount and cgroup namespace plus inode/owner before and after reads, bind
runner and fixture byte identity independently, and reject ambiguous or
changed state. It must not rely on claimed timestamps or implicitly select
an available production scope. No native acquisition has been qualified.
