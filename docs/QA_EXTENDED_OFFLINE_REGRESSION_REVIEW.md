# Extended offline product regression — private review

Baseline: `47cca82d40e2224d86c55e073d9452b6bc0720d8`. No product source or runtime changes. Python 3.13.5; Node.js v22.16.0.

## Executed coverage

| Group | Modules | Tests | Result |
|---|---:|---:|---|
| QA Python | 43 | 446 | PASS |
| Other product Python | 71 | 574 | PASS |
| JavaScript offline UI | 13 | 117 | PASS |
| Total | 127 | 1,137 | PASS |

Python selection used the explicit inventories in the evidence package. Tests with direct subprocess/system/kill calls and several additional process, package and networking fixtures were conservatively deferred; selected suites include mocks and disposable local files. No claim of complete Python regression: 114/156 modules ran, 42 remain. All 13 discovered JavaScript test files ran. Counts are executed unittest methods and Node tests, not subtest counts. The autonomous prototype suite was not rerun in this iteration.

## Remaining Python modules

- `test_core_integration_admission`
- `test_core_ssh_worker`
- `test_core_vendor_boundary`
- `test_installer_admission`
- `test_integration_package_provenance`
- `test_listener_external_conflict`
- `test_listener_owned_child`
- `test_listener_supervision`
- `test_native_capture`
- `test_performance_listener_contract`
- `test_performance_process_runner`
- `test_private_build_check`
- `test_private_proxy_namespace`
- `test_qa_aggregate_acceptance`
- `test_qa_bounded_probe`
- `test_qa_builder_input`
- `test_qa_dispatcher_hold`
- `test_qa_fragment_boundary`
- `test_qa_gate_cleanup`
- `test_qa_gate_phase`
- `test_qa_gate_sequence`
- `test_qa_lifecycle_hold`
- `test_qa_module_evidence`
- `test_qa_native_fixture_watchdog`
- `test_qa_ready_provenance`
- `test_qa_retired_acceptance`
- `test_qa_standalone_hold`
- `test_qa_synthetic_runner`
- `test_qa_workspace_fault_boundary`
- `test_retired_product_roles`
- `test_runtime_scope`
- `test_sriov_interprocess_publication`
- `test_sriov_root_local_admission`
- `test_storage_entry_hold`
- `test_storage_provisioning_cli`
- `test_timesync_peer_transport`
- `test_vnvme_command_capture`
- `test_vnvme_mutation_admission`
- `test_vnvme_native_events`
- `test_vnvme_perl_capture`
- `test_vnvme_recovery_authority`
- `test_vnvme_worker_authority`

## Evidence digests

- `pvetk-qa-offline-module-inventory.txt`: `d2a3b16b33d1a720c1ab5ec4f3aca89395f00bf5160a7bd785e8055e7d52f41e`
- `pvetk-nonqa-offline-module-inventory.txt`: `f7b8c222ae0a96a5a92ad2c646a7f9708495e285b6e8848aac378cd6ea9137ac`
- `pvetk-offline-regression-unrun.txt`: `a71831dbad44a73eb7de0b07a31bf946503ede963c061678fa5126f46025c162`
- `pvetk-qa-offline-regression-extended.log`: `e516304ec0d6f3e9331f81a683a2cb02ebaad48610a31753085c9c34f40e5c78`
- `pvetk-nonqa-offline-regression-extended.log`: `72531eff94461005660b82a8b7aa582a8548798bd07a9996a488ac92a9b0b14e`
- `pvetk-ui-offline-regression-extended.log`: `859d93e7eb07b49a40478d35199517f3be2a6d4ea1e0f4475897e972107a864f`

## Server readback and next stage

Gateway read-only job `job_01M9F84Z6600PBJSBH4K28W3XM` exit 0: seven manifests, exact approved plan and runner, VM117 stopped, six V1 receipt paths absent, no active tasks. No live dispatch. Approval remains unused.

Next: assess and qualify the remaining 42 modules in a disposable local environment, with explicit dependencies and fixture-only boundaries. Operational producer, independently retained pins, runtime integration, native qualification and publication remain HOLD; the platform execution block is unchanged. Do not repeat the blocked operation.
