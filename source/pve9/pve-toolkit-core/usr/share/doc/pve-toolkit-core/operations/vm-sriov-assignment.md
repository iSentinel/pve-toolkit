# VM SR-IOV assignment

Scope is one VM on one selected node. Reload obtains an uncached PF/VF/VM snapshot and action-specific rights. Apply needs stopped state, Sys.Modify and VM.Config.HWType; zero-valued native propagation grants remain valid. The page expires its observation after 15 seconds from GET start. Unknown/unverified data never implies stopped or permitted.

The native confirmation names node, VM, PF, added/removed VFs. Selection, scope and current assignments must match the reviewed plan. One-time actor-bound token remains required. A plan/application can be rejected after permission revocation, another writer, or manual recovery; refresh and review rather than replaying the POST.

Queued worker rechecks authority/recovery before acquiring the Suite assignment lock, inside it and before native config write. Fresh ownership/current assignments are compared with the confirmed change set inside that lock. Native PVE config digest is retained. Suite locking is not a migration or global VF ownership lock; native/root/external writers still require independent fencing.

Known success refreshes automatically. Lost response/interrupted/malformed job/deadline failure invalidates the observation; inspect Jobs and Reload before deciding what to do next. Closing the panel prevents late UI callbacks and does not cancel a server task already accepted. No automatic mutation retry is performed.

Job polling имеет независимый monotonic watchdog: зависший GET не отменяет deadline. Закрытие VM панели останавливает дальнейшее наблюдение и timers, но не отменяет принятый сервером job. Поздний ответ после deadline/cancel игнорируется; повторного POST нет.
