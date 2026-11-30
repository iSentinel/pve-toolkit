# Native task identity — Stage 96B-B1

## Installed source observation

Read-only Gateway inspection: PVE manager 9.3.1, libpve-access-control 9.2.3,
libpve-common-perl 9.2.15, libpve-cluster-perl 9.1.17. Inspected
PVE::RESTEnvironment::fork_worker, PVE::UPID::decode,
PVE::ProcFSTools::read_proc_starttime, PVE::RPCEnvironment::init_request/check,
PVE::Cluster::cfs_update/get_vmlist, PVE::AccessControl token validation and
PVE::API2::Tasks status response. No API task or hardware mutation executed.

- Native callback receives the UPID generated from the actual child PID,
  process starttime, task type, VM ID, node and original user/token.
- ACL initialization reloads the user configuration and clears the ACL cache.
  The native access check treats a token as a distinct principal; token expiry
  and account enablement are checked separately.
- Task status splits the owner into user and tokenid; the response schema
  lists user and UPID but does not explicitly list tokenid. The full UPID
  preserves the original principal.

## Implemented offline checks

Virtual NVMe worker compares exact decoded UPID owner/type/node/VM ID,
PID and native process starttime against the executing process. It refreshes
cluster and ACL state, checks the account and existing token expiry, verifies
QEMU VM placement on the executing node and repeats action-specific ACL.
Create repeats storage authorization; attach/detach repeat backing access
and compare the selected volume; activation repeats the inventory and ACL.
These checks precede the callback. Unknown actions refuse. Transfer,
migration and diagnostic bundle admission remain held. The UI task observer
now verifies the normalized user as well as exact full UPID, and requires
matching tokenid when present. Maintained and generated Core UI assets match.

Fixture tests exercise exact token identity, malformed UPID, wrong PID or
starttime, node/type/VM/owner mismatch, ACL refresh failure, disabled account,
revoked/expired token, denied privileges, missing/moved/non-QEMU VM, and
status user/token mismatch. This is not a live authorization proof: ACL and
placement checks are point-in-time, not an atomic distributed transaction.
Native API response serialization, worker cancellation/journal attribution
and authorization changes during the operation still require isolated PVE
acceptance. No recovery record is released by these checks.

## Next slice — Core SSH and observation

Core directed SSH probe and repair/verify already check the submission ACL,
but do not rebind worker UPID or refresh both nodes' ACL in the callback.
Revalidate exact executing source and peer/verifier node, current principal
(including token), and Sys.Modify on both node paths; repair additionally
requires Sys.Modify at /. Preserve the existing preview digest and explicit
confirmation. Review worker type naming together with deferred refresh's
active-task filters so no running task is silently ignored.

Activation::operation_report remains observation-only and its retained
marker schema does not establish owner or actual task identity. A missing
marker cannot authorize release, retry or transfer. Native task identity
for retained markers, durable unknown-outcome barrier, cgroup containment
and cross-node transaction semantics remain open.

## Stage 96B-B2 offline follow-up

Core directed SSH worker now binds native UPID, PID, process start time,
source node, action and original principal. Fresh cluster/ACL and account/token
checks precede execution, including both node paths and root-path Sys.Modify
for repair. Deferred refresh recognizes both current and historical task types
and checks native task identity and status rather than assuming completion
from endtime. Native log delivery, non-root/token acceptance and concurrent
changes remain unqualified.
