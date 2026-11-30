# Native Qemu API и custom Virtual NVMe

Матрица построена по закреплённым pve8-Qemu.pm/pve9-Qemu.pm из tests/fixtures/upstream. При обновлении fixtures требуется повторный разбор; это не заявление о совместимости со всеми будущими API. Native guards выполняются до изменения/worker; они не запрещают root менять диски сторонними средствами.

| Метод/путь | Решение и причина |
|---|---|
| migrate_vm | Guard: native migration не знает custom args/backing maps. Ограниченный root-only env используется собственным offline workflow. |
| remote_migrate_vm | Guard: перенос между кластерами требует remap, которого native flow не делает. |
| move_vm_disk | Guard: API принимает unusedN, может освободить/передать backing volume. Внутренний storage move допускает только stopped VM, точно указанные vmid/disk/storage, без delete и передачи другой ВМ; сохраняет source для rollback. |
| update_vm / update_vm_async | Одна вставка в общий $update_vm_api до extract_param. Guard только изменения managed unusedN через delete/revert/direct replacement. Обычные настройки, посторонние unusedN и исправление args разрешены при штатных ACL. |
| unlink | Использует update_vm, значит тот же общий guard покрывает idlist→delete. Дополнительная вставка не нужна. |
| snapshot / rollback / delsnapshot | Guard: native snapshot lifecycle не учитывает custom volumes в args. |
| clone_vm | Guard: copy args без remap может ссылаться на оригинальные тома. |
| template | Guard: custom volumes/args не проходят native template lifecycle; сначала detach в модуле. |
| create_vm | Нет guard: создание нового VMID без уже существующих managed mappings; восстановление сторонних args само по себе не допускает запуск без pre-start activation validation. |
| destroy_vm | Нет нового guard: явное удаление ВМ, штатный early check запрещает работающую ВМ. Не является способом незаметно освободить один backing volume работающего гостя. |
| resize_vm | Нет нового guard: disk enum — valid_drive_names(), без unusedN; штатные диски по-прежнему доступны. |
| update_snapshot_config | Нет нового guard: описание/metadata snapshot, не backing-volume rewrite. |
| vm_start | Pre-start activation проверяет привязки args→unusedN и активирует тома; неподходящее сопоставление блокирует запуск. |
| vm_stop/reset/shutdown/reboot/suspend/resume | Штатный lifecycle; не предоставляют delete/move unusedN. Guard на этих действиях мешал бы остановить ВМ для безопасного обслуживания. |
| migrate_vm_precondition/vm_config/vm_pending/snapshot_list/get_snapshot_config/rrd/monitoring | Read/eligibility checks не переписывают backing volume. |

Установка содержит девять native guards и один pre-start hook. Общий updater требует обе ссылки: async code → $update_vm_api и synchronous invocation; неподдерживаемые якоря приводят к отказу refresh. Doctor проверяет каждую вставку и её положение. Повторная установка и снятие на закреплённых fixtures проверяются побайтно. No-op после удаления Suite допускается лишь при отсутствии и Core helper, и Virtual NVMe activation; при установленном модуле повреждённый Core не оставляет тома без защиты.

Storage API, pvesm free, прямые изменения /etc/pve и файлов дисков находятся вне этой матрицы. Наличие административного доступа к ним не отменяет эксплуатационную процедуру работы с LUN. Standard vzdump не включает unusedN custom backing volumes.
