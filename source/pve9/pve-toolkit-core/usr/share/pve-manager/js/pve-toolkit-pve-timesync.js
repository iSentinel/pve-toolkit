/* PVE Toolkit lazy Time Sync UI; generated from canonical sources. */
/* PVE_TOOLKIT I18N GENERATED BEGIN */
(function () {
    'use strict';
    var revision = 1000151;
    if (window.PVEToolkitI18n && window.PVEToolkitI18n.apiVersion === 2 && window.PVEToolkitI18n.revision >= revision) { return; }
    var nativeGettext = typeof gettext === 'function' ? gettext : function (message) { return message; };
    var russian = {"1 day": "1 день", "1 hour": "1 час", "1 month": "1 месяц", "1 week": "1 неделя", "1 year": "1 год", "A different UPS answered": "Ответил другой ИБП", "A node must use either one default binding or explicit paths.": "Для узла используйте одну привязку по умолчанию либо явные пути.", "A power cut between two readings, up to a minute long, is not recorded.": "Отключение между двумя опросами, длиной до минуты, в журнал не попадает.", "A unique usable route was not found": "Однозначный доступный маршрут не найден", "ANA / path": "ANA / путь", "Absent": "Отсутствует", "Acknowledge": "Подтвердить уведомление", "Acknowledge verified recovery": "Подтвердить проверенное восстановление", "Acknowledged": "Подтверждено", "Action": "Действие", "Action / unit": "Действие / служба", "Action required": "Требуется действие", "Activate backing": "Активировать базовый том", "Active": "Активно", "Active VFs": "Активные VF", "Active storage I/O can be interrupted. Autoconnect paths may reconnect. No stored data is erased.": "Ввод-вывод хранилища может прерваться. Пути с автоподключением могут подключиться снова. Сохранённые данные не стираются.", "Active swap": "Активный swap", "Active/runtime VFs": "Активные VF во время работы", "Active/runtime VFs require enabled firmware and sufficient firmware VF capacity.": "Для активных VF включите SR-IOV в прошивке и задайте достаточное число VF.", "Actor": "Пользователь", "Adapter observation is stale. Reload before changing configuration.": "Данные адаптера устарели. Обновите перед изменением настройки.", "Adapter state changed. Reload and review a new plan.": "Состояние адаптера изменилось. Обновите данные и проверьте новый план.", "Adapter state checked. Execution rechecks node privileges.": "Состояние адаптера проверено. При выполнении права на узел проверяются повторно.", "Adapters": "Адаптеры", "Adapters & VFs": "Адаптеры и VF", "Adaptive coverage: N/A cases are not PASS and do not satisfy strict release acceptance.": "Адаптивное покрытие: неприменимые сценарии не считаются пройденными и не подтверждают строгую приёмку выпуска.", "Add": "Добавить", "Add NVMe-oF autoconnect path": "Добавить путь автоподключения NVMe-oF", "Add a MONITOR line with a power value of 1 or more to /etc/nut/upsmon.conf": "Добавьте в /etc/nut/upsmon.conf строку MONITOR с числом питаемых вводов не меньше 1", "Address": "Адрес", "Adopt a working connection to save cluster-wide defaults for future targets.": "Примите рабочее подключение для сохранения общих настроек будущих таргетов кластера.", "Adopt existing connection": "Принять существующее подключение", "Adopt local NVMe-oF": "Принять локальное подключение NVMe-oF", "Adopt local iSCSI": "Принять локальное подключение iSCSI", "Advanced controller options": "Дополнительные параметры контроллера", "Advanced options": "Дополнительные параметры", "After preparing the requested cluster state:": "После подготовки требуемого состояния кластера:", "Age of the driver data": "Возраст данных драйвера", "Alert lifecycle status": "Состояние уведомлений", "Alert severity": "Важность уведомлений", "Alerts": "Предупреждения", "All cluster nodes must be online to verify that the LUN is unused": "Все ноды кластера должны быть доступны для проверки, что LUN не используется", "All configured cluster nodes must be online before QA admission.": "Для допуска QA все узлы кластера должны быть доступны.", "All current/future nodes": "Все текущие и будущие узлы", "All levels": "Все уровни", "All nodes": "Все узлы", "All online nodes": "Все доступные узлы", "All severity": "Все уровни важности", "All status": "Все состояния", "Allowed": "Разрешено", "Allowed after confirmation": "Доступна после подтверждения", "Allowed operations": "Разрешённые операции", "Also move all standard VM disks (SCSI/VirtIO/SATA/IDE/EFI/TPM)": "Также перенести все стандартные диски ВМ (SCSI/VirtIO/SATA/IDE/EFI/TPM)", "An interrupted SR-IOV restore must be checked by hand": "Восстановление SR-IOV было прервано, нужна ручная проверка", "An interrupted change of virtual functions must be checked by hand": "Изменение VF было прервано, нужна ручная проверка", "Analyze disk": "Анализировать диск", "Applicable steps:": "Применимые шаги:", "Applied": "Применено", "Apply": "Применить", "Apply SR-IOV changes?": "Применить изменения SR-IOV?", "Apply VF selection": "Применить выбор VF", "Apply VM SR-IOV assignment?": "Применить назначения SR-IOV для ВМ?", "Apply and restart chrony": "Применить и перезапустить chrony", "Apply cleanup": "Выполнить очистку", "Apply desired connections to these nodes? This may reconnect storage paths.": "Применить подключения на этих узлах? Пути хранилища могут переподключиться.", "Apply host time sources": "Применить источники времени хоста", "Apply is unavailable because the VM must be powered off before VMClock is attached.": "Выключите ВМ перед подключением VMClock.", "Apply is unavailable because the VM must be running for this guest time source.": "Для этого источника времени гостевой системы ВМ должна быть запущена.", "Apply outcome is unknown. Use Refresh to review the profile and every node before another write.": "Результат применения неизвестен. Нажмите «Обновить», чтобы проверить профиль и каждый узел перед новой записью.", "Apply result is unverified. Refresh and review the host before applying again.": "Результат применения не подтверждён. Обновите и проверьте хост перед повторным применением.", "Apply safe fixes": "Применить безопасные исправления", "Applying VM time source...": "Применение источника времени VM...", "Applying cluster desired-state...": "Применение конфигурации кластера…", "Applying host time sources...": "Применение источников времени хоста…", "Applying sources requires Sys.Modify on this node.": "Для применения источников требуется Sys.Modify на этой ноде.", "Archive": "Архив", "Archive contents are not verified. No files are changed.": "Содержимое архивов не проверялось. Файлы не изменяются.", "Archive inactive campaign {0} on nodes {1}? Job evidence is retained.": "Архивировать неактивную кампанию {0} на узлах {1}? Свидетельства заданий сохраняются.", "Archive limit reached": "Лимит архива достигнут", "Archive usage": "Размер архивов", "Archived": "Архивировано", "Archives": "Архивы", "Assigned to this VM ({0})": "Назначена этой ВМ ({0})", "Assignment": "Назначение", "Assignment(s)": "Назначения", "Attach": "Подключить", "Attach existing": "Подключить существующий", "Attach existing volume as NVMe": "Подключить существующий том как NVMe", "Attach immediately": "Подключить сразу", "Authenticate using native PVE peer identity and run /bin/true. No configuration is changed.": "Проверить вход по штатному SSH-доверию PVE и выполнить /bin/true. Настройки не изменяются.", "Authentication key": "Ключ аутентификации", "Authentication secrets are never inferred from active sessions. For CHAP, edit the draft and enter the secret before Apply.": "Секреты аутентификации не извлекаются из активных сессий. Для CHAP отредактируйте черновик и введите секрет перед применением.", "Authority": "Полномочия", "Auto": "Автоматически", "Auto discovery: loading portals...": "Автообнаружение: загрузка порталов…", "Auto reconnect": "Автоматическое переподключение", "Auto reconnect changes are saved immediately.": "Изменения автопереподключения сохраняются сразу.", "Auto uses attached VMClock, otherwise KVM PTP, otherwise NTP.": "Auto использует подключённый VMClock, затем KVM PTP, затем NTP.", "Autoconnect": "Автоподключение", "Automatic source selection": "Автоматический выбор исходного пути", "Automation campaign does not match retained evidence.": "ID кампании автоматизации не совпадает с сохранённым evidence.", "Available": "Доступно", "Back on mains power": "Возврат к сети", "Backing path": "Путь базового тома", "Backup ID": "Идентификатор резервной копии", "Backups / Rollback": "Резервные копии / откат", "Baseline LUNs incompatible with case:": "Базовые LUN, несовместимые со сценарием:", "Battery calibration": "Калибровка батареи", "Battery charge": "Заряд батареи", "Battery charge not reported": "Заряд батареи не сообщается", "Battery charging": "Батарея заряжается", "Battery discharging": "Батарея разряжается", "Battery low": "Батарея почти разряжена", "Battery needs replacing": "Батарею пора заменить", "Battery time left": "Батареи хватит на", "Battery time left not reported": "Время работы от батареи не сообщается", "Benchmark failed or timed out": "Тест завершился ошибкой или превысил время ожидания", "Bidirectional": "В обоих направлениях", "Block / Format": "Блок / формат", "Block device disappeared during inventory": "Блочное устройство исчезло во время опроса", "Block geometry is unavailable": "Геометрия блочного устройства недоступна", "Blocked": "Заблокировано", "Blocker": "Причина блокировки", "Boot / IOMMU": "Загрузка / IOMMU", "Boot / IOMMU parameters": "Параметры загрузки / IOMMU", "Boot configuration will be backed up and changed. Reboot required.": "Будет создана резервная копия и изменена загрузочная конфигурация. Нужна перезагрузка.", "Boot parameters": "Параметры загрузки", "Boot restore": "Восстановление при загрузке", "Bootloader": "Загрузчик", "Building consolidated cluster support archive: {0}% ({1})": "Создание общего архива поддержки кластера: {0}% ({1})", "Bypass: the load is not protected": "Байпас: нагрузка не защищена", "Bytes": "Байты", "CHAP secret": "Секрет CHAP", "CHAP username": "Имя пользователя CHAP", "CPU": "CPU", "CPU vendor": "Производитель CPU", "Campaign ID": "ID кампании", "Campaign cleanup partially completed. Evidence is retained. Retry failed nodes after resolving their errors.": "Очистка кампании выполнена частично. Свидетельства сохранены. После устранения ошибок повторите запрос для проблемных узлов.", "Campaign workspace archived. Job evidence is retained.": "Рабочая область кампании архивирована. Свидетельства заданий сохранены.", "Cancel": "Отмена", "Cancel qualification": "Отменить проверку", "Cancel test": "Отменить тест", "Cancellation request failed": "Не удалось запросить отмену", "Cancellation requires Sys.Modify on the selected node": "Для отмены требуется Sys.Modify на выбранной ноде", "Cancelled": "Отменено", "Cancelling": "Отмена", "Cancelling benchmark...": "Отмена теста…", "Cannot load the matching UPS interface. Check the web node and selected node packages, then reload this page.": "Не удалось загрузить подходящий интерфейс ИБП. Сравните версии пакетов на узле с веб-интерфейсом и на выбранном узле, затем обновите страницу.", "Cannot read adoption candidates. Reload to try again.": "Не удалось прочитать соединения. Обновите список для повторной проверки.", "Cannot start task": "Не удалось запустить задачу", "Capabilities": "Возможности", "Capacity": "Ёмкость", "Capture evidence": "Собрать свидетельства", "Capture prepared state": "Зафиксировать подготовленное состояние", "Capture the next evidence step after preparing the requested lab state?": "Собрать следующий этап свидетельств после подготовки требуемого состояния стенда?", "Card": "Карта", "Cases covered:": "Покрытые сценарии:", "Category": "Категория", "Change primary to secondary in the MONITOR line and in upsd.users": "Замените primary на secondary в строке MONITOR и в upsd.users", "Change secondary to primary in the MONITOR line and in upsd.users": "Замените secondary на primary в строке MONITOR и в upsd.users", "Changing": "Изменение", "Changing VMClock attachment requires node Sys.Modify. Auto preserves the current attachment.": "Изменение подключения VMClock требует Sys.Modify на узле. Auto сохраняет текущее подключение.", "Charge, %": "Заряд, %", "Chart period": "Период графиков", "Check": "Проверить", "Check Jobs and reload before another action": "Проверьте задания и обновите проверки перед следующим действием", "Check SSH trust": "Проверить SSH-доверие", "Check in progress": "Идёт проверка", "Check permissions": "Проверить права", "Check plugin update": "Проверить обновление плагина", "Check prerequisites": "Проверить требования", "Check that PVE Toolkit is installed on the node and that pvedaemon and pveproxy run": "Проверьте, что на узле установлен PVE Toolkit и работают службы pvedaemon и pveproxy", "Check that the service of the module runs and that all nodes have the same PVE Toolkit packages": "Проверьте, что служба модуля работает и что на всех узлах одинаковые пакеты PVE Toolkit", "Check the cluster network and the service pvestatd on the node": "Проверьте сеть кластера и службу pvestatd на узле", "Check the disk or the connection of this storage on the node": "Проверьте диск или подключение этого хранилища на узле", "Check the driver and the NUT server of this UPS": "Проверьте драйвер и сервер NUT этого ИБП", "Check the mains power. If it does not return soon, shut down the guests": "Проверьте электросеть. Если питание скоро не вернётся, выключите гостей", "Check the packages in the node shell: dpkg --audit": "Проверьте пакеты в консоли узла: dpkg --audit", "Check the power and the network of the node": "Проверьте питание и сеть узла", "Check the time sources of the node and the network to them": "Проверьте источники времени узла и сеть до них", "Checked at": "Проверено", "Checking VM state and permissions...": "Проверка состояния VM и прав...", "Checking host clock and permissions...": "Проверка часов хоста и прав…", "Checking permissions on selected nodes...": "Проверка прав на выбранных нодах…", "Checking source interfaces and routes...": "Проверка исходных интерфейсов и маршрутов…", "Checking state and permissions...": "Проверка состояния и прав...", "Choose an explicit node and reload devices.": "Выберите узел и обновите список устройств.", "Choose an explicit node.": "Выберите конкретную ноду.", "Chrony active": "Chrony работает", "Chrony confdir is unavailable. Enable it before applying managed sources.": "chrony confdir недоступен. Включите его перед применением источников.", "Chrony selected source": "Выбранный источник Chrony", "Chrony service": "Служба Chrony", "Cleanup requires Sys.Modify on the selected node": "Для очистки требуется Sys.Modify на выбранной ноде", "Cleanup result is unknown. Analyze the disk before another cleanup preview.": "Результат очистки неизвестен. Перед новым просмотром очистки выполните анализ диска.", "Clear filter": "Сбросить фильтр", "Clear filters": "Сбросить фильтры", "Clear verified recovery barrier": "Снять проверенный барьер восстановления", "Client did not return a job identifier": "Клиент не вернул идентификатор задания", "Client interface": "Интерфейс клиента", "Close": "Закрыть", "Cluster": "Кластер", "Cluster API inventory unavailable": "Данные узлов из API кластера недоступны", "Cluster Connections": "Подключения кластера", "Cluster Health / Version Skew": "Состояние кластера / различие версий", "Cluster archive deferred until all cluster nodes are online.": "Создание архива отложено до доступности всех узлов кластера.", "Cluster archive job failed.": "Ошибка задания создания архива кластера.", "Cluster archive job was not queued.": "Задание создания архива кластера не поставлено в очередь.", "Cluster archive:": "Архив кластера:", "Cluster campaign {0}; coordinator {1}; node {2}": "Кампания кластера {0}; координатор {1}; узел {2}", "Cluster configuration": "Конфигурация кластера", "Cluster configuration references this LUN: {0}": "Конфигурация кластера ссылается на этот LUN: {0}", "Cluster configuration references this VG: {0}": "Конфигурация кластера ссылается на эту VG: {0}", "Cluster connection preview": "Предпросмотр подключения кластера", "Cluster connection profile": "Профиль подключения кластера", "Cluster connection profiles": "Профили подключения кластера", "Cluster node inventory is unavailable. Refresh before selecting storage scope.": "Список узлов кластера недоступен. Обновите его перед выбором области хранилища.", "Cluster node inventory is unavailable. Reload nodes before saving.": "Список узлов кластера недоступен. Обновите узлы перед сохранением.", "Cluster profile name": "Имя профиля кластера", "Cluster resources unavailable": "Ресурсы кластера недоступны", "Cluster scope changed during result verification": "Состав кластера изменился во время проверки результата", "Cluster snapshot is unavailable or refreshing.": "Состояние кластера недоступно или обновляется.", "Cluster status unavailable.": "Состояние кластера недоступно.", "Cluster via node {0}: checking current node results. Previous results were cleared.": "Кластер через ноду {0}: проверяются текущие результаты нод. Предыдущие результаты очищены.", "Cluster via node {0}: no nodes returned; state is unknown.": "Кластер через ноду {0}: список нод пуст; состояние неизвестно.", "Cluster via node {0}: package configuration, services and API availability are checked separately.": "Кластер через ноду {0}: настройка пакетов, службы и доступность API проверяются отдельно.", "Cluster via node {0}: {1} node(s), {2} healthy, {3} require attention.": "Кластер через ноду {0}: нод — {1}, исправны — {2}, требуют внимания — {3}.", "Cluster-wide template created for {0} current node(s); future nodes are included automatically. Review Preview, then Apply.": "Общий шаблон создан для текущих узлов: {0}; будущие узлы добавляются автоматически. Сначала проверьте Preview, затем примените настройки.", "Collect bundle": "Собрать диагностический архив", "Collect cluster bundles": "Собрать архивы кластера", "Collect support bundle": "Собрать архив для поддержки", "Collection has stopped": "Сбор показаний остановлен", "Collection has stopped, only the history is shown": "Сбор данных остановлен, показана только история", "Compare the adapter with its saved settings on the page SR-IOV of the node": "Сравните адаптер с сохранёнными настройками на странице SR-IOV этого узла", "Compare the user and the password in /etc/nut/upsmon.conf with upsd.users on the NUT server": "Сверьте имя и пароль в /etc/nut/upsmon.conf с файлом upsd.users на сервере NUT", "Compare the user and the password in /etc/nut/upsmon.conf with upsd.users on the NUT server. With address translation (NAT) look for \"Login on UPS\" in the journal of nut-monitor": "Сверьте имя и пароль в /etc/nut/upsmon.conf с файлом upsd.users на сервере NUT. Если между узлом и сервером есть NAT, найдите «Login on UPS» в журнале nut-monitor", "Compare this storage on all nodes and restore the connection where it is missing": "Сравните это хранилище на всех узлах и восстановите подключение там, где его нет", "Complete PV set (1 to 64 remote PVs) is required": "Требуется полный набор из 1–64 удалённых PV", "Completed": "Завершено", "Completed. Review reboot requirements in readiness.": "Выполнено. Проверьте необходимость перезагрузки в разделе готовности.", "Component": "Компонент", "Concerns": "Относится к", "Configuration": "Конфигурация", "Configuration applied.": "Настройка применена.", "Configuration file": "Файл конфигурации", "Configure": "Настроить", "Configure VM Time Sync": "Настроить синхронизацию времени VM", "Configure firmware / VFs": "Настроить прошивку / VF", "Configured": "Настроено", "Configured / PHC false ticker": "Настроено / PHC выдаёт неверное время", "Configured / PHC not usable yet": "Настроено / PHC ещё недоступен", "Configured / PHC too variable": "Настроено / PHC нестабилен", "Configured / not synchronized": "Настроено / не синхронизировано", "Configured / synchronized": "Настроено / синхронизировано", "Configured / usable": "Настроено / источник доступен", "Configured / valid, not selected": "Настроено / допустим, не выбран", "Configured / verify source": "Настроено / требуется проверка источника", "Configured baseline": "Проверенная конфигурация", "Configured node inventory unavailable": "Список настроенных узлов недоступен", "Configured package and runtime are ready": "Пакет настроен, компоненты готовы к работе", "Configured packages": "Настроенные пакеты", "Configured paths": "Настроенные пути", "Confirm": "Подтвердить", "Confirm recovery": "Подтвердить восстановление", "Confirmation": "Подтверждение", "Confirmed by serial number": "Подтверждён по серийному номеру", "Conflict": "Конфликт", "Conflicting retained campaign IDs. Resolve each node campaign before starting new qualification.": "ID сохранённых кампаний различаются. Проверьте кампанию каждого узла перед новой проверкой.", "Connect": "Подключить", "Connect NVMe-oF paths": "Подключить пути NVMe-oF", "Connect selected": "Подключить выбранные", "Connect uses the target I/O port. TCP 8009 is a legacy Suite default; enter the actual target port. Discovery port is configured separately.": "Для подключения используется порт ввода-вывода таргета. TCP 8009 — прежнее значение Suite по умолчанию; укажите фактический порт таргета. Порт обнаружения настраивается отдельно.", "Connected": "Подключено", "Connected Paths": "Подключённые пути", "Connected iSCSI sessions and dm-multipath devices.": "Подключённые сессии iSCSI и устройства dm-multipath.", "Connected to": "Подключён к", "Connecting": "Подключение", "Connection health": "Состояние подключения", "Connection nodes: ": "Узлы подключения: ", "Connection snapshot is invalid. Reload before creating a draft.": "Ответ о соединениях некорректен. Обновите список перед созданием черновика.", "Connection warning": "Предупреждение о подключении", "Content": "Содержимое", "Context": "Контекст", "Context changed. Previous results cleared.": "Контекст изменён. Предыдущие результаты очищены.", "Context changed. Reload the read-only preview.": "Контекст изменён. Обновите предварительный просмотр.", "Context preview unavailable. No authority or evidence was accepted.": "Просмотр контекста недоступен. Полномочия и свидетельства не подтверждены.", "Continue qualification": "Продолжить проверку", "Controller": "Контроллер", "Controller / Session": "Контроллер / сессия", "Controller loss timeout": "Тайм-аут потери контроллера", "Coordinator": "Координатор", "Coordinator node": "Узел координатора", "Coordinator workspace is already archived; finish cleanup on remaining nodes.": "Область координатора уже архивирована; завершите очистку остальных узлов.", "Core": "Core", "Core package configuration has not been verified": "Конфигурация пакета Core не подтверждена", "Core version differs from this UI": "Версия Core отличается от версии этого интерфейса", "Correct the path of the program in SHUTDOWNCMD in /etc/nut/upsmon.conf": "Исправьте путь к программе в SHUTDOWNCMD в /etc/nut/upsmon.conf", "Create": "Создать", "Create VG": "Создать VG", "Create Virtual NVMe disk": "Создать диск Virtual NVMe", "Create disk": "Создать диск", "Create draft": "Создать черновик", "Create support bundle": "Создать архив для поддержки", "Create unusedN and attach it as Virtual NVMe": "Создать unusedN и подключить его как Virtual NVMe", "Create volume group": "Создать группу томов", "Created": "Создано", "Creating cluster draft...": "Создание черновика кластера…", "Critical": "Критические ошибки", "Critical / Error": "Критические / ошибки", "Ctrl ID": "ID контроллера", "Current": "Текущее", "Current FW NUM_OF_VFS": "Текущее NUM_OF_VFS в прошивке", "Current VFs": "Текущие VF", "Current connection": "Текущее подключение", "Current critical": "Текущие критические", "Current firmware SR-IOV": "Текущая настройка SR-IOV в прошивке", "Current node": "Текущий узел", "Current runtime capacity": "Текущая доступная ёмкость", "Current values are hidden": "Текущие значения скрыты", "Current warning": "Текущие предупреждения", "Data Digest": "Контрольная сумма данных", "Data source": "Источник данных", "Datacenter": "Датацентр", "Datacenter draft only. Removing a source binding restores the profile source policy for that node. Explicit paths must cover every target portal. Save does not connect or disconnect paths; preview and apply separately.": "Только черновик Datacenter. Удаление привязки возвращает политику профиля для узла. Явные пути должны охватывать все порталы. Сохранение не подключает и не отключает пути; используйте отдельные предпросмотр и применение.", "Datacenter draft only. Review selected nodes, then save. Preview and Apply are separate actions.": "Это только черновик Datacenter. Проверьте выбранные узлы и сохраните. Проверка и применение выполняются отдельно.", "Datacenter profile; source bindings apply only to the named node. Blank target uses the profile source policy for all portals.": "Профиль Datacenter: привязки действуют только на указанном узле. Пустой адрес использует политику профиля для всех порталов.", "Dead": "Недоступен", "Debug": "Отладка", "Default route": "Маршрут по умолчанию", "Default rr_min_io": "rr_min_io по умолчанию", "Defaults loaded from the last adopted {0} connection. Enter the new NQN/IQN; portals, transport, recovery and source-network policy are reused on all current/future nodes.": "Загружены настройки последнего принятого подключения {0}. Введите новый NQN/IQN; порталы, транспорт, восстановление и политика сети источника будут использованы для всех текущих и будущих узлов.", "Degraded": "Нарушена готовность", "Delete data that is not needed or extend the storage": "Удалите ненужные данные или расширьте хранилище", "Deleting": "Удаление", "Deletion is irreversible; only previewed package-owned data is eligible": "Удаление необратимо; доступны только показанные данные, принадлежащие пакету", "Deployment / recovery status": "Состояние установки / восстановления", "Depth": "Глубина", "Derived from the selected storage nodes": "Определяется выбранными узлами хранилища", "Description": "Описание", "Desired VFs": "Сохранённые VF", "Desired configuration synchronized; live connectivity is not verified by this operation. Refresh path health.": "Настройки синхронизированы; эта операция не проверяет доступность подключения. Обновите состояние путей.", "Desired state": "Желаемое состояние", "Detach": "Отсоединить", "Detach Virtual NVMe": "Отсоединить Virtual NVMe", "Details": "Подробности", "Details available": "Доступны подробности", "Device": "Устройство", "Device / LUN": "Устройство / LUN", "Device belongs to a PV/VG or registered storage. Wipe cannot remove an existing VG.": "Устройство принадлежит PV/VG или зарегистрированному хранилищу. Очистка не удаляет существующую VG.", "Device dependent": "Зависит от устройства", "Device identity is incomplete. Reload devices.": "Идентификатор устройства неполный. Обновите устройства.", "Device info": "Информация об устройстве", "Device information": "Информация об устройстве", "Device information — {0}": "Информация об устройстве — {0}", "Device inventory changed during refresh. Reload devices.": "Список устройств изменился во время обновления. Обновите устройства.", "Device rr_min_io": "rr_min_io устройства", "Device selection or identity changed. Reload devices and confirm the current target.": "Выбор или идентификатор устройства изменился. Обновите список и подтвердите текущее устройство.", "Diagnose path": "Диагностика пути", "Diagnostics": "Диагностика", "Diagnostics / Self-Test": "Диагностика / самопроверка", "Directed check passed; reverse direction is not verified.": "Проверка направления пройдена; обратное направление не проверено.", "Directed check; reverse trust requires a separate check. No keys are edited.": "Проверка одного направления. Обратное доверие проверяется отдельно. Ключи не изменяются.", "Disable": "Отключить", "Disable + Stop": "Отключить и остановить", "Disable managed source": "Отключить управляемый источник", "Disable managed time source": "Отключить управляемый источник времени", "Disable reconnect + logout": "Отключить переподключение и завершить сессию", "Disabled": "Отключено", "Disconnect": "Отключение", "Disconnect & remove": "Отключить и удалить", "Disconnect request completed; verify current sessions before retrying.": "Запрос отключения выполнен; проверьте текущее состояние сессий перед повтором.", "Disconnect selected paths": "Отключить выбранные пути", "Disconnect storage paths and remove this profile? Active I/O can be interrupted.": "Отключить пути хранилища и удалить профиль? Ввод-вывод может прерваться.", "Disconnected": "Отключено", "Disconnecting": "Отключение", "Discover": "Обнаружить", "Discover saved portals": "Обнаружить сохранённые порталы", "Discovery": "Обнаружение", "Discovery CHAP password": "Пароль CHAP для обнаружения", "Discovery CHAP user": "Пользователь CHAP для обнаружения", "Discovery Portals": "Порталы обнаружения", "Discovery auth": "Аутентификация обнаружения", "Discovery host": "Хост обнаружения", "Discovery port": "Порт обнаружения", "Discovery portal": "Портал обнаружения", "Discovery portals": "Порталы обнаружения", "Discovery secret": "Секрет обнаружения", "Discovery username": "Имя пользователя обнаружения", "Disk usage": "Использование диска", "Do not reboot before verifying boot files, bootloader and initramfs.": "Не перезагружайте хост до проверки файлов загрузки, загрузчика и initramfs.", "Do not restart the node. Look at the page SR-IOV of the node": "Не перезагружайте узел. Откройте страницу SR-IOV этого узла", "Doctor": "Doctor", "Doctor API unavailable": "API Doctor недоступен", "Doctor failure": "Ошибка Doctor", "Download JSON": "Скачать JSON", "Download JSON preserves original diagnostic evidence.": "В скачиваемом JSON сохраняются исходные диагностические данные.", "Download and install the NVIDIA mlxup utility on this node.": "Загрузить и установить утилиту NVIDIA mlxup на этом узле.", "Download bundle": "Скачать диагностический архив", "Download last bundle": "Скачать последний архив", "Download last cluster archive": "Скачать последний архив кластера", "Download log": "Скачать журнал", "Download node bundle": "Скачать архив узла", "Download record": "Скачать запись", "Download selected": "Скачать выбранное", "Download visible log": "Скачать видимый журнал", "Downloads and flashes NVIDIA firmware. Reboot or power cycle may be required. Firmware rollback is manual.": "Загружает и записывает прошивку NVIDIA. Может потребоваться перезагрузка или выключение питания. Откат прошивки выполняется вручную.", "Draft creation outcome is unknown. Close this window and refresh cluster profiles before retrying.": "Результат создания черновика неизвестен. Закройте окно и обновите профили кластера перед повторной попыткой.", "Draft only: paths will not be connected. Review Preview and Apply separately.": "Создаётся только черновик без подключения путей. Проверку и применение выполните отдельно.", "Draft save outcome is unknown. Close and refresh profiles and authentication before retrying.": "Результат сохранения черновика неизвестен. Закройте окно и обновите профили и настройки аутентификации перед повторной попыткой.", "Driver": "Драйвер", "Duration ms": "Длительность, мс", "Each node has its own check timestamp. Unknown checks require further verification; this is not qualification PASS.": "Время проверки указано отдельно для каждого узла. Неизвестные состояния требуют проверки; это не результат PASS.", "Edit": "Изменить", "Edit boot / IOMMU": "Изменить загрузку / IOMMU", "Edit draft": "Изменить черновик", "Effective configured": "Итоговая конфигурация", "Enable": "Включить", "Enable + Start": "Включить и запустить", "Enabled": "Включено", "Enabled at boot": "Включено при загрузке", "Enabled controls Proxmox availability. Disabling does not stop VMs or delete volumes. Shared changes Proxmox migration and HA semantics; it does not make a local VG physically shared.": "Enabled управляет доступностью storage в Proxmox. Отключение не останавливает ВМ и не удаляет тома. Shared меняет правила миграции и HA; локальная VG от этого не становится физически общей.", "Ended": "Закончилось", "Enter a valid node name for every source path.": "Укажите корректное имя узла для каждого исходного пути.", "Error": "Ошибка", "Error / drift": "Ошибка / отклонение", "Errors": "Ошибки", "Evaluating cluster health...": "Проверка состояния кластера...", "Event": "Событие", "Events": "События", "Every UPS is on mains power, and upsmon runs on every node": "Все ИБП работают от сети, служба upsmon работает на каждом узле", "Every current node must agree on the same unused orphan PV/LUN": "Все текущие ноды должны видеть один и тот же неиспользуемый PV/LUN без VG", "Every node must agree on VG/PV/LUN identity and sequence, with no usage": "Все ноды должны видеть одинаковые VG/PV/LUN и номер изменения без признаков использования", "Evidence required": "Ожидает свидетельств", "Exactly one verified orphan PV UUID is required": "Требуется ровно один проверенный UUID PV без VG", "Existing LVM PV/VG": "Существующий LVM PV/VG", "Existing iSCSI iface (advanced)": "Существующий iface iSCSI (дополнительно)", "Existing signature: {0}": "Существующая сигнатура: {0}", "Existing unused volume": "Существующий неиспользуемый том", "Expires": "Срок действия", "Explicit node override": "Явная привязка узла", "Explicitly refresh local block/LVM caches for pending wipes; does not delete a PV or VG.": "Явно обновить локальный кэш устройств/LVM для ожидающих очисток; PV и VG не удаляются.", "FW NUM_OF_VFS": "NUM_OF_VFS в прошивке", "FW PCI": "PCI прошивки", "FW SR-IOV": "SR-IOV в прошивке", "FW version": "Версия прошивки", "Failed": "Ошибка", "Failures": "Сбои", "Fast I/O fail timeout": "Тайм-аут быстрого отказа ввода-вывода", "Fast fail": "Быстрый отказ", "Field": "Поле", "Filter": "Фильтр", "Filter text": "Текст фильтра", "Find multipaths": "Обнаружение multipath", "Find the guest that uses the CPU, limit it or move it to another node": "Найдите ВМ или контейнер с высокой загрузкой, ограничьте или перенесите на другой узел", "Finish the package setup in the node shell: dpkg --configure -a": "Завершите настройку пакетов в консоли узла: dpkg --configure -a", "Firmware": "Прошивка", "Firmware / Rev": "Прошивка / ревизия", "Firmware NUM_OF_VFS (next boot)": "NUM_OF_VFS в прошивке (следующая загрузка)", "Firmware PCI": "PCI прошивки", "Firmware SR-IOV (next boot)": "SR-IOV в прошивке (следующая загрузка)", "Firmware command": "Команда управления прошивкой", "Firmware device": "Устройство прошивки", "Firmware management PCI": "PCI управления прошивкой", "Firmware query": "Проверка прошивки", "Fix selected": "Исправить выбранное", "Forced shutdown announced": "Объявлено принудительное выключение", "Format": "Формат", "Free": "Свободно", "Fresh readiness": "Проверки актуальны", "Fresh snapshot of readiness, resources and module states.": "Снимок актуален: готовность компонентов, ресурсы и состояния модулей.", "Fresh snapshot, but some data is missing.": "Снимок актуален, но часть данных недоступна.", "Full Qualification": "Полная проверка", "GID": "GID", "Generic": "Общий", "Go to": "Перейти", "Guest Hardware PHC": "Аппаратные часы PHC гостя", "Guest PHCs": "PHC гостевой системы", "Guest access denied": "Доступ к гостю запрещён", "Guest-only changes use VM permissions. Changing VMClock attachment also requires node Sys.Modify.": "Изменения внутри гостя требуют прав на ВМ. Изменение подключения VMClock дополнительно требует Sys.Modify на узле.", "Guest-owned": "Принадлежит гостю", "Guests": "Гости", "HA is disarmed with \"freeze\", so nothing shuts its guests down": "HA отключена в режиме «freeze», поэтому её гостей никто не выключит", "HA moves its guests to other nodes first. If none can take them, the shutdown waits": "HA сначала перенесёт гостей на другие узлы. Если принять их некому, выключение будет ждать", "HA stops its guests and no other node starts them again": "HA остановит своих гостей, и другие узлы не будут запускать их снова", "HW timestamping": "Аппаратные метки времени", "Hardware PHC": "Аппаратные часы PHC", "Hardware PHC in a VM is detected through QGA; no Time Sync plugin dependency.": "Аппаратные часы PHC в ВМ определяются через QGA; плагин Time Sync не требуется.", "Hardware PHC is unavailable because no hardware PHC is visible in the guest.": "Аппаратный PHC недоступен: гостевая система не видит аппаратных PHC.", "Hardware PHC must already be exposed to the guest through PCI or SR-IOV passthrough.": "Аппаратный PHC должен уже быть доступен гостю через PCI или SR-IOV passthrough.", "Header Digest": "Контрольная сумма заголовка", "Health": "Состояние", "Health & Firmware": "Состояние и прошивка", "Health Check": "Проверка состояния", "Health sample is stale.": "Диагностические данные устарели.", "Health task failed": "Ошибка задачи диагностики", "Healthy": "Готово", "Healthy baseline unavailable": "Нет подтверждённого исправного базового состояния", "Healthy paths": "Исправные пути", "Histories that cannot be read": "Не удаётся прочитать истории", "History": "История", "Host": "Хост", "Host Clock": "Часы хоста", "Host clock and node permissions checked.": "Часы хоста и права на ноду проверены.", "Host clock observation is stale. Refresh before applying changes.": "Данные часов устарели. Обновите перед применением изменений.", "Host clock or node permissions unavailable. Refresh to retry.": "Часы хоста или права недоступны. Обновите для повторной проверки.", "Host key": "Ключ хоста", "Host operation": "Операция на узле", "Host operation failed": "Ошибка операции на узле", "Host readiness": "Готовность узла", "Host reboot required": "Требуется перезагрузка хоста", "I authorize this node-local CPU and storage benchmark": "Разрешаю нагрузочный тест процессора и хранилища этого узла", "I authorize writing LVM metadata to this unused device.": "Я разрешаю запись метаданных LVM на это неиспользуемое устройство.", "I checked the retained boot files, bootloader and initramfs.": "Я проверил сохранённые файлы загрузки, загрузчик и initramfs.", "I confirm changing this storage configuration for its entire node scope.": "Подтверждаю изменение конфигурации storage для всех узлов его scope.", "I confirm irreversible removal of signatures from the device shown above.": "Подтверждаю необратимое удаление сигнатур с указанного выше устройства.", "I confirm publishing the verified local keys for this node.": "Подтверждаю публикацию проверенных локальных ключей этого узла.", "I confirm removing this empty VG. PV labels and LUN data remain.": "Подтверждаю удаление пустой VG. Метки PV и данные LUN сохраняются.", "I confirm removing this unused LVM PV label. This metadata change is irreversible.": "Подтверждаю удаление метки неиспользуемого LVM PV. Изменение метаданных необратимо.", "I confirm the exact stopped task and verified backing configuration.": "Я подтверждаю указанную завершённую задачу и проверенную конфигурацию базовых томов.", "I verified boot files and regenerated the bootloader and initramfs": "Я проверил файлы загрузки и пересоздал конфигурацию загрузчика и initramfs", "I/O port": "Порт ввода-вывода", "I/O queues": "Очереди ввода-вывода", "Identity": "Идентификация", "If the whole cluster depends on the UPS, set the HA shutdown policy to freeze under Datacenter, Options": "Если от ИБП зависит весь кластер, выберите для HA политику выключения freeze: «Датацентр», «Параметры»", "If this UPS powers the node, add a MONITOR line for it to /etc/nut/upsmon.conf": "Если узел питается от этого ИБП, добавьте для него строку MONITOR в /etc/nut/upsmon.conf", "Iface": "Интерфейс", "In use": "Используется", "Inaccessible": "Недоступен", "Inactive": "Неактивно", "Include VM timing configuration": "Включить настройки времени ВМ", "Include default-route or unknown-route interfaces": "Включить интерфейсы с маршрутом по умолчанию или непроверенным маршрутом", "Include default-route, unknown-route or possible management interfaces": "Включить интерфейсы с default/неизвестным маршрутом или признаками управляющей сети", "Incomplete": "Неполные данные", "Incomplete block inventory: {0}": "Неполные сведения о блочном устройстве: {0}", "Incomplete scan: counts are lower bounds. Unknown records are preserved.": "Проверка неполная: показаны минимальные количества. Неизвестные записи сохраняются.", "Index": "Индекс", "Info": "Информация", "Initial login retry max": "Максимум первоначальных попыток входа", "Input voltage": "Напряжение на входе", "Input, V": "Вход, В", "Inspect": "Проверить", "Inspect all / Refresh": "Проверить все / обновить", "Inspect module and node observations": "Проверьте сведения о модулях и узле", "Inspect the task log before retrying.": "Перед повтором проверьте журнал задачи.", "Inspected": "Проверено", "Inspecting VM...": "Проверка VM...", "Inspecting devices on selected nodes...": "Проверка устройств на выбранных узлах…", "Install chrony": "Установить chrony", "Install mlxup": "Установить mlxup", "Install nut-client and set up /etc/nut/upsmon.conf": "Установите nut-client и настройте /etc/nut/upsmon.conf", "Install the current UPS package on the node that serves this page, then reload the page": "Установите текущий пакет ИБП на узел, с которого открыта эта страница, затем обновите её", "Install the same PVE Toolkit version on all nodes, then reload this page": "Установите на всех узлах одну версию PVE Toolkit и перезагрузите страницу", "Install the same compatible pve-toolkit-addon-qa payload on every online cluster node first.<br><br>": "Сначала установите одинаковую совместимую сборку pve-toolkit-addon-qa на каждом доступном узле кластера.<br><br>", "Insufficient topology": "Недостаточная топология", "Interface": "Интерфейс", "Interface inventory loaded. Routes are checked separately before Apply.": "Список интерфейсов загружен. Маршруты проверяются отдельно перед применением.", "Interface inventory unavailable. Reload before saving.": "Список интерфейсов недоступен. Повторите загрузку перед сохранением.", "Interfaces": "Интерфейсы", "Interrupted restore: original VF ownership remains protected. Review restores the desired count and reapplies MACs; no automatic rollback.": "Восстановление прервано: исходные назначения VF остаются защищены. После проверки восстанавливаются заданное число VF и MAC; автоматического отката нет.", "Invalid PVE task identifier": "Неверный идентификатор задачи PVE", "Invalid SR-IOV settings": "Недопустимая настройка SR-IOV", "Invalid cluster resource response": "Некорректный ответ ресурсов кластера", "Invalid host clock response.": "Некорректный ответ о часах хоста.", "Invalid job identifier": "Некорректный идентификатор задания", "Invalid job status for this node or campaign. Retained evidence was kept; refresh campaign status.": "Некорректный статус задания для этого узла или кампании. Сохранённые свидетельства не изменены; обновите статус кампании.", "Invalid local device path": "Недопустимый локальный путь устройства", "Invalid network inventory": "Некорректный сетевой инвентарь", "Invalid node permission observation.": "Некорректные данные проверки прав на ноду.", "Invalid permission observation": "Некорректный ответ проверки прав", "Invalid readiness response": "Некорректный ответ проверки готовности", "Invalid server response": "Некорректный ответ сервера", "Invalid storage configuration response": "Некорректный ответ конфигурации storage", "Invalid task response": "Некорректный ответ задания", "Inventory age: {0} s": "Возраст списка узлов: {0} с", "Inventory does not execute guest commands. Inspect guests separately in VM Time Sync.": "Инвентаризация не выполняет команды в гостях. Проверяйте гостей отдельно в Time Sync для ВМ.", "Inventory is loading, stale or unavailable. Reload devices before changing metadata.": "Список устройств загружается, устарел или недоступен. Обновите его перед изменением метаданных.", "Issues": "Проблемы", "Job": "Задание", "Jobs / Audit": "Задачи / аудит", "Keep alive": "Поддержание соединения", "Keep alive timeout": "Тайм-аут поддержания соединения", "Keep native PVE storage mapping": "Сохранить штатную привязку хранилища PVE", "Kernel": "Ядро", "LUN belongs to an existing PV/VG or registered storage": "LUN принадлежит существующему PV/VG или зарегистрированному хранилищу", "LUN →": "LUN →", "LVM PV in {0}": "LVM PV в {0}", "Lab": "Стенд", "Lab policy ID": "ID политики тестового стенда", "Last 30 days": "За 30 дней", "Last 365 days": "За 365 дней", "Last attempt": "Последняя попытка", "Last check": "Последняя проверка", "Last collected:": "Последний сбор:", "Last directed check is older than 60 s; run a new check. Reverse direction is not verified.": "Последняя направленная проверка старше 60 с; выполните новую. Обратное направление не проверено.", "Last directed check: {0} → {1}, {2}": "Последняя направленная проверка: {0} → {1}, {2}", "Last error": "Последняя ошибка", "Last offset": "Последнее смещение", "Last seen": "Последнее наблюдение", "Last success": "Последний успех", "Last sync": "Последняя синхронизация", "Leap status": "Состояние коррекции секунд", "Legacy or unavailable": "Устаревший формат или недоступно", "Level": "Уровень", "Lifecycle": "Жизненный цикл", "Limited": "Ограничено", "Lines": "Строки", "Link": "Линк", "Listener cleanup failed": "Не удалось остановить слушатель", "Listener did not return a job identifier": "Слушатель не вернул идентификатор задания", "Live": "Активен", "Live alerts shown; persistent sync requires Sys.Modify.": "Показаны текущие уведомления; для сохранения требуется Sys.Modify.", "Load": "Нагрузка", "Load above 100 %": "Нагрузка выше 100 %", "Load not reported": "Нагрузка не сообщается", "Load, %": "Нагрузка, %", "Loading": "Загрузка", "Loading SR-IOV status...": "Загрузка состояния SR-IOV…", "Loading alerts...": "Загрузка уведомлений...", "Loading authority and evidence preview...": "Загрузка полномочий и свидетельств…", "Loading cluster status...": "Загрузка состояния кластера…", "Loading interfaces for the selected node...": "Загрузка интерфейсов выбранного узла…", "Loading logs...": "Загрузка журнала...", "Loading read-only prerequisites for configured cluster nodes...": "Проверка требований на настроенных узлах кластера…", "Loading...": "Загрузка…", "Local NVMe": "Локальный NVMe", "Local VG": "Локальная VG", "Local device": "Локальное устройство", "Local health": "Локальное состояние", "Local identity or cluster membership is inconsistent": "Локальная идентичность или состав кластера несогласованы", "Local source IP": "Локальный IP источника", "Locked guests are not shut down": "Заблокированные гости не будут выключены", "Locks": "Блокировки", "Log level": "Уровень логов", "Log record": "Запись журнала", "Log source": "Источник логов", "Logical block size": "Размер логического блока", "Login + Auto reconnect": "Вход и автопереподключение", "Login once": "Однократный вход", "Login retries": "Повторные попытки входа", "Logout temporarily": "Временно завершить сессию", "Logs": "Журналы", "Logs & Bundles": "Логи и архивы", "Logs & Support": "Журналы и поддержка", "Logs unavailable": "Журнал недоступен", "Longest": "Самое долгое", "Longest time to shut down the node with its running guests": "Наибольшее время выключения узла вместе с работающими гостями", "Look at the page Power Management of the node": "Откройте страницу «Питание» этого узла", "Look at the page SR-IOV of the node": "Откройте страницу SR-IOV этого узла", "Look at the page SR-IOV of the node before you change the adapter": "Откройте страницу SR-IOV этого узла, прежде чем менять адаптер", "Loss timeout": "Тайм-аут потери соединения", "Lower MINSUPPLIES in /etc/nut/upsmon.conf, or correct the power values of the MONITOR lines": "Уменьшите MINSUPPLIES в /etc/nut/upsmon.conf или исправьте значения питания в строках MONITOR", "Lowest charge on battery": "Наименьший заряд при работе от батареи", "Lowest charge, %": "Наименьший заряд, %", "MAC addresses of virtual functions differ from the saved settings": "MAC-адреса VF отличаются от сохранённых настроек", "MAC prefix": "Префикс MAC", "MINSUPPLIES is 0, so upsmon never shuts this node down": "MINSUPPLIES равно 0, поэтому upsmon никогда не выключит узел", "MINSUPPLIES is higher than the sum of all power values, so upsmon ends with an error": "MINSUPPLIES больше суммы всех значений питания, поэтому upsmon завершается с ошибкой", "MTU": "MTU", "Maintenance UI is unavailable. No changes were made.": "Интерфейс обслуживания недоступен. Изменения не внесены.", "Managed NTP sources": "Управляемые источники NTP", "Managed PHC details": "Подробности управляемого PHC", "Managed PHC device": "Устройство управляемого PHC", "Managed PHC state": "Состояние управляемого PHC", "Managed sources are written to the Suite chrony configuration. Existing Proxmox sources are retained.": "Управляемые источники сохраняются в конфигурации chrony Suite. Источники Proxmox сохраняются.", "Manual recovery is required. Review retained original files and recovery status before restoring. Restoration does not reboot the node.": "Требуется ручное восстановление. Проверьте сохранённые исходные файлы и состояние восстановления. Эта операция не перезагружает узел.", "Manual recovery required — do not reboot": "Требуется ручное восстановление — не перезагружайте хост", "Manual recovery required; mutations blocked. Do not reboot.": "Требуется ручное восстановление; изменения заблокированы. Не перезагружайте узел.", "Mapped": "Сопоставлено", "Match target subnet automatically": "Автоматически по подсети таргета", "Matching QA prerequisite API is unavailable": "API требований соответствующей версии QA недоступен", "Measured time on battery": "Измеренное время работы от батареи", "Measurements": "Измерения", "Mellanox cards": "Карты Mellanox", "Memory": "Память", "Message": "Сообщение", "Message / failed checks": "Сообщение / неуспешные проверки", "Message / journal line": "Сообщение / строка журнала", "Metric": "Показатель", "Migrate": "Мигрировать", "Migrate VM": "Мигрировать ВМ", "Migrate VM with Virtual NVMe": "Мигрировать ВМ с Virtual NVMe", "Migration": "Миграция", "Migration mode": "Режим миграции", "Missing": "Отсутствует", "Missing IOMMU parameters": "Отсутствующие параметры IOMMU", "Missing compatibility field: {0}": "Отсутствует поле совместимости: {0}", "Missing from configuration": "Отсутствует в конфигурации", "Missing from running kernel": "Отсутствует в работающем ядре", "Missing packages": "Отсутствующие пакеты", "Missing persistent modules": "Модули без автозагрузки", "Mixed module versions detected": "На узлах разные версии модуля", "Model": "Модель", "Module": "Модуль", "Module observation is missing": "Нет сведений о модуле", "Modules": "Модули", "Mounted filesystem": "Файловая система смонтирована", "Move": "Перенести", "Move VM Storage": "Перенести хранилище ВМ", "Move VM storage": "Перенести хранилище ВМ", "Move all Virtual NVMe backing volumes": "Перенести все базовые тома Virtual NVMe", "Multipath →": "Multipath →", "Multiple raw paths require dm-multipath": "Для нескольких физических путей требуется dm-multipath", "Must be fixed": "Нужно исправить", "Must start with a letter, for example: pve-toolkit-data": "Должно начинаться с буквы, например: pve-toolkit-data", "Mutual CHAP password": "Пароль взаимной аутентификации CHAP", "Mutual CHAP secret": "Секрет взаимной аутентификации CHAP", "Mutual CHAP user": "Пользователь взаимной аутентификации CHAP", "Mutual CHAP username": "Имя пользователя взаимной аутентификации CHAP", "Mutual session CHAP password": "Пароль взаимной аутентификации CHAP сессии", "Mutual session CHAP user": "Пользователь взаимной аутентификации CHAP сессии", "N/A:": "Неприменимо:", "NTP only": "Только NTP", "NVMe index": "Индекс NVMe", "NVMe portals use the target I/O port. Enter transport,address,port explicitly. TCP 8009 is a legacy Suite fallback; verify the actual target port. Discovery ports are configured separately.": "Порталы NVMe используют порт ввода-вывода таргета. Укажите транспорт, адрес и порт явно. TCP 8009 — прежнее резервное значение Suite; проверьте фактический порт таргета. Порты обнаружения настраиваются отдельно.", "NVMe ver": "Версия NVMe", "NVMe-oF namespace identity is unavailable": "Идентичность пространства имён NVMe-oF недоступна", "NVMe-oF recovery": "Восстановление NVMe-oF", "Name": "Имя", "Namespace / LUN": "Пространство имён / LUN", "Namespace ID": "Идентификатор пространства имён", "Namespace UUID": "UUID пространства имён", "Namespace metadata / protection": "Метаданные / защита пространства имён", "Native PVE identity and matching local private/public keys": "Штатная идентичность PVE и соответствие локальных закрытых и открытых ключей", "Native configuration locks cover PF/VF owner VMs only; new assignments, VM arrival, migration and direct root changes require separate coordination.": "Блокировки конфигурации охватывают только ВМ, использующие PF/VF; новые назначения, появление ВМ, миграция и прямые изменения root требуют отдельной координации.", "Native configuration locks cover registered local VMs only; new VM arrival, migration and direct root changes require separate coordination.": "Блокируются настройки зарегистрированных локальных ВМ. Появление новых ВМ, миграция и прямые изменения root требуют отдельного согласования.", "Native host-key pin": "Ключ хоста Proxmox", "Native start and config updates for these local VMs may wait or time out during restore:": "Во время восстановления запуск и изменение настройки этих локальных ВМ могут ожидать блокировку или завершиться по тайм-ауту:", "Needs attention": "Требует внимания", "Network": "Сеть", "Network adapter": "Сетевой адаптер", "Network inventory or route query failed": "Не удалось прочитать интерфейсы или маршрут", "Network query returned an invalid list": "Сетевая проверка вернула некорректный список", "Network query returned invalid JSON": "Сетевая проверка вернула некорректный JSON", "New": "Новый", "New campaign": "Новая кампания", "Next qualification action": "Следующее действие проверки", "Next retry": "Следующая попытка", "Next step": "Следующий шаг", "No": "Нет", "No UPS is enrolled on this node. The README of the pve-toolkit-ups package shows how to add one.": "На этом узле нет добавленных ИБП. Как добавить ИБП, описано в README пакета pve-toolkit-ups.", "No UPS is known in this cluster. The README of the pve-toolkit-ups package shows how to add one.": "В этом кластере нет сведений об ИБП. Как добавить ИБП, описано в README пакета pve-toolkit-ups.", "No UPS is known, but some nodes gave no answer": "Нет сведений об ИБП, но ответили не все узлы", "No UPS known": "Нет сведений", "No UPS reports a problem, but NUT does not shut down every node": "ИБП не сообщают о проблемах, но не каждый узел выключается через NUT", "No UPS reports a problem, but some data is missing": "ИБП не сообщают о проблемах, но часть данных недоступна", "No VF assignments observed": "Назначения VF не обнаружены", "No VM assignments": "Нет назначений ВМ", "No active VFs are available on the selected adapter.": "На выбранном адаптере нет доступных активных VF.", "No adapters available. Reload inventory.": "Адаптеры недоступны. Обновите список.", "No additional context.": "Дополнительный контекст отсутствует.", "No alerts match the current filters.": "Нет уведомлений, соответствующих фильтрам.", "No answer": "Нет ответа", "No answer: the node cannot be reached, access is denied or the UPS package was removed.": "Нет ответа: узел недоступен, доступ запрещён или пакет ИБП удалён.", "No automatic reboot or rollback. A partial failure requires reviewing Jobs and current adapter state.": "Автоматической перезагрузки и отката нет. При частичной ошибке проверьте задачи и текущее состояние адаптеров.", "No changes": "Без изменений", "No changes required.": "Изменения не требуются.", "No checks returned.": "Результаты проверок отсутствуют.", "No cleanup candidates": "Нет объектов для очистки", "No configuration changes are required.": "Изменения конфигурации не требуются.", "No connected iSCSI or NVMe-oF block devices were discovered": "Подключённые блочные устройства iSCSI или NVMe-oF не обнаружены", "No context preview available.": "Предварительный просмотр контекста отсутствует.", "No current node results. Refresh the cluster observation.": "Нет актуальных результатов по нодам. Обновите наблюдение кластера.", "No data": "Нет данных", "No data to show for this UPS": "Для этого ИБП нет данных", "No eligible current connections were found on this node.": "На этом узле нет подходящих соединений для импорта.", "No guest hardware PHC detected": "Аппаратный PHC гостевой системы не обнаружен", "No guest hardware PHC reported": "Аппаратные PHC гостя не обнаружены при проверке", "No local remote-device path is available for this row.": "Для этой записи нет локального пути к удалённому устройству.", "No log records match the current filters.": "Нет записей журнала для выбранных фильтров.", "No node known": "Нет сведений", "No node overrides; profile source policy applies.": "Привязок узлов нет; используется политика профиля.", "No node results available.": "Результаты узлов отсутствуют.", "No observations available": "Нет доступных наблюдений", "No online cluster nodes are available.": "Нет доступных узлов кластера.", "No parsed measurements; inspect Technical details": "Измерения не распознаны; откройте технические подробности", "No peer nodes available.": "Нет соседних узлов.", "No persisted adapters. Configure an adapter first.": "Нет сохранённых адаптеров. Сначала настройте адаптер.", "No persistent operation marker.": "Постоянный маркер операции отсутствует.", "No preparation results. Recheck configured nodes.": "Нет результатов подготовки. Повторите проверку узлов.", "No problem found in the shutdown settings. A real shutdown was not tested": "В настройках выключения проблем не найдено. Настоящее выключение не проверялось", "No problems found": "Проблем не найдено", "No problems found, but some data is missing": "Проблем не найдено, но часть данных недоступна", "No qualification jobs available. Refresh campaign status before running checks.": "Нет заданий проверки. Обновите состояние кампании перед запуском.", "No reading": "Нет данных", "No reading from the UPS": "ИБП не передал данные", "No readings are collected": "Показания не собираются", "No recent reading": "Нет свежих данных", "No recent reading, only the history is shown": "Нет свежих данных, показана только история", "No records available.": "Нет записей.", "No retained backups": "Нет сохранённых резервных копий", "No retained campaign selected.": "Сохранённая кампания не выбрана.", "No retained cluster archive": "Нет сохранённого архива кластера", "No retained coordinator campaign is available. Use Run full qualification only for a new campaign.": "Нет сохранённой кампании координатора. Используйте «Запустить полную проверку» только для новой кампании.", "No running guest is managed by HA": "Среди работающих гостей нет управляемых HA", "No shared device is available on every selected node. Select a single node explicitly for local-only storage.": "Нет общего устройства, доступного на всех выбранных узлах. Для локального хранилища явно выберите один узел.", "No status returned; refresh node status.": "Статус не получен; обновите состояние узла.", "No successful sample yet.": "Успешных диагностических снимков ещё нет.", "No time source can be used": "Нет доступных источников времени", "No verified usable remote path": "Нет проверенного рабочего удалённого пути", "No volumes": "Без томов", "Node": "Узел", "Node API is temporarily unavailable": "API узла временно недоступен", "Node API unavailable. Refresh node connection before retrying.": "API узла недоступен. Обновите подключение к узлу перед повтором.", "Node CPU utilization is high": "Высокая загрузка CPU узла", "Node clock was changed": "Часы узла были переведены", "Node is not online": "Узел недоступен", "Node is offline": "Узел отключён", "Node list unavailable": "Список узлов недоступен", "Node memory utilization is high": "Высокое использование памяти узла", "Node restarted": "Узел перезагружался", "Node scope": "Область узлов", "Node source overrides": "Параметры источника для узлов", "Node source paths": "Исходные пути узлов", "Node startup": "Запуск на узле", "Node status is unknown": "Состояние узла неизвестно", "Node-local CPU, storage and DNS benchmark; run during a maintenance window": "Тест процессора, хранилища и DNS выбранного узла; запускайте в окно обслуживания", "Nodes": "Узлы", "Nodes observed": "Опрошено узлов", "Non-optimized": "Неоптимальный путь", "None": "Нет", "Not attempted": "Не запускалось", "Not available": "Нет данных", "Not available, this view only reads": "Недоступно, вкладка только показывает данные", "Not checked": "Не проверено", "Not configured": "Не настроено", "Not confirmed": "Не подтверждён", "Not connected": "Не подключено", "Not inspected: use VM Time Sync": "Не проверено: используйте Time Sync для ВМ", "Not installed": "Не установлено", "Not known": "Неизвестно", "Not mapped": "Не сопоставлено", "Not measured by this run": "Не измерялось в этом тесте", "Not reported by the UPS driver": "Драйвер ИБП его не сообщает", "Not seen": "Не замечен", "Not tested. Native pin presence does not prove authentication.": "Не проверено. Наличие сохранённого ключа хоста не доказывает возможность входа.", "Not verified": "Не проверено", "Not verified: the UPS reports no serial number": "Не проверен: ИБП не сообщает серийный номер", "Not yet at the last reading": "Ещё нет, по последнему опросу", "Not yet created": "Ещё не создана", "Notes": "Примечания", "Nothing": "Ничего", "OCP mode": "Режим OCP", "OK": "ОК", "OS": "ОС", "Object": "Объект", "Observation status": "Статус наблюдения", "Observations": "Наблюдения", "Observe only": "Только наблюдение", "Observed": "Наблюдение", "Observed on node": "Узел наблюдения", "Observer evidence": "Свидетельства наблюдателя", "Observer evidence only; follows coordinator {0}": "Только свидетельства наблюдателя; следует за координатором {0}", "Observer node: ": "Узел наблюдения: ", "Offline / temporarily unavailable": "Нода недоступна или временно не отвечает", "Offset": "Смещение", "On battery": "Работа от батареи", "On battery since": "Переход на батарею", "On mains power": "Работа от сети", "Online update": "Обновление онлайн", "Only an empty VG with a complete remote PV set can be removed. PV labels remain; no storage or connection is deleted.": "Можно удалить только пустую VG с полным набором удалённых PV. Метки PV сохраняются; хранилища и подключения не удаляются.", "Only an empty single-PV remote VG can be removed. No PV label, storage or connection is deleted.": "Удаляется только пустая удалённая VG с одним PV. Метка PV, хранилище и подключения сохраняются.", "Only existing local keys are published. Both SSH directions must pass; certificates and login policy are unchanged.": "Публикуются только существующие локальные ключи. SSH проверяется в обе стороны; сертификаты и правила входа сохраняются.", "Only the unused orphan PV label is removed. This is not secure data erasure. No VG, storage or connection is deleted.": "Удаляется только метка свободного PV. Это не безопасное стирание данных. VG, хранилища и подключения не удаляются.", "Open the page for this problem": "Открыть раздел с этой проблемой", "Open the page of this node": "Открыть страницу этого узла", "Opened from node": "Открыто с узла", "Operation": "Операция", "Operation in progress": "Операция выполняется", "Operation in progress.": "Операция выполняется.", "Operations": "Операции", "Operator fault required": "Требуется управляемый сбой от оператора", "Optimized": "Оптимальный путь", "Optional": "Необязательно", "Original LUN verified; orphan PV label removed": "Исходный LUN проверен; метка PV без VG удалена", "Original PV label changed without an exact verified cleanup receipt": "Исходная метка PV изменилась без точной проверенной записи об очистке", "Original remote LUN is missing or changed": "Исходный удалённый LUN отсутствует или изменился", "Other nodes start the HA guests of this node again, even if they lose power as well": "Другие узлы снова запустят гостей HA с этого узла, даже если сами останутся без питания", "Other system": "Другая система", "Other systems are signed in to the NUT server of this UPS, but not the address of this node": "На сервер NUT этого ИБП вошли другие системы, но не адрес этого узла", "Other systems signed in": "Подключено других систем", "Outcome unknown. Check Tasks and reload; the change is not repeated automatically.": "Исход неизвестен. Проверьте Tasks и перечитайте данные; изменение автоматически не повторяется.", "Output voltage": "Напряжение на выходе", "Output, V": "Выход, В", "Overload": "Перегрузка", "Overview": "Обзор", "Ownership": "Принадлежность", "PF PHC": "PHC физической функции", "PFs / interfaces": "PF / интерфейсы", "PHC name": "Имя PHC", "PTP Hardware Clock": "Аппаратные часы PTP", "PTP clock": "Часы PTP", "PTP-capable PFs": "PF с поддержкой PTP", "PV Free": "Свободно на PV", "PV UUID inventory is incomplete, duplicated or changed": "Список UUID PV неполон, содержит дубликаты или изменился", "PV UUID is absent or duplicated in LVM inventory": "UUID PV отсутствует или повторяется в списке LVM", "PV Used": "Использовано на PV", "PV inventory unavailable": "Список PV недоступен", "PV is allocated, missing, exported or its allocation/format state is unknown": "PV используется, отсутствует, экспортирован либо его состояние выделения или формат неизвестны", "PV is registered as PVE storage": "PV зарегистрирован как хранилище PVE", "PV label remains, ownership changed or original LUN is not verified unused": "Метка PV остаётся, принадлежность изменилась либо не подтверждено, что исходный LUN не используется", "PV still belongs to a VG; remove an unused VG separately": "PV ещё принадлежит VG; удалите неиспользуемую VG отдельным действием", "PV {0} is not one uniquely identified remote multipath/NVMe-oF device": "PV {0} не соответствует единственному однозначно определённому удалённому multipath/NVMe-oF устройству", "PVE Toolkit Storage Initiator Manager API is not available on node {0}. Install or upgrade the package on this node to use PVE Toolkit NVMe-oF/iSCSI management.": "API управления подключениями PVE Toolkit недоступен на узле {0}. Установите или обновите пакет на этом узле для управления NVMe-oF/iSCSI.", "PVE cluster has no quorum": "В кластере PVE нет кворума", "PVE task failed": "Ошибка задачи PVE", "PVE volume": "Том PVE", "Packages": "Пакеты", "Parameters": "Параметры", "Part number": "Номер модели", "Partial": "Частично", "Partial / unknown: {0} node(s) have unavailable status or incomplete evidence.": "Частично / неизвестно: состояние недоступно или свидетельства неполны на {0} узлах.", "Partial failure: check each adapter and reload before retrying.": "Частичная ошибка: проверьте каждый адаптер и обновите данные перед повтором.", "Partitions present": "Есть разделы", "Passed": "Пройдено", "Passed:": "Пройдено:", "Path": "Путь", "Path / Multipath Health": "Состояние путей / multipath", "Path check expired. Close and run a fresh check.": "Результат проверки устарел. Закройте окно и выполните проверку снова.", "Path diagnostics": "Диагностика пути", "Paths": "Пути", "Pause in collection": "Перерыв в сборе данных", "Paused": "Приостановлена", "Peak bandwidth is not measured in this timed run. BW average is the measured throughput; this is not a test failure.": "В этом тесте по времени пиковая скорость не измеряется. BW average — измеренная средняя скорость; это не ошибка теста.", "Peer": "Соседний узел", "Peer identity/state changed; refresh SSH inventory before a new check": "Идентичность или состояние ноды изменились; обновите список SSH перед новой проверкой", "Peer is offline; no SSH probe permitted.": "Нода недоступна; проверка SSH не разрешена.", "Pending": "Ожидает применения", "Pending start": "Ожидается запуск", "Performance": "Производительность", "Period": "Период", "Permission check failed": "Не удалось проверить права", "Permission denied": "Недостаточно прав", "Permission observation is stale. Recheck permissions.": "Данные о правах устарели. Проверьте права заново.", "Persist this path and reconnect it after path loss or reboot": "Сохранить этот путь и переподключать его при потере связи или перезагрузке", "Persistent lifecycle state is stored on this Suite node.": "История состояний сохраняется на этой ноде Suite.", "Persistent loss": "Постоянная потеря пути", "Phase": "Этап", "Physical adapter": "Физический адаптер", "Physical card": "Физическая карта", "Physical volume": "Физический том", "Plan & Apply": "Проверить план и применить", "Please check": "Нужно проверить", "Plugin": "Плагин", "Plugin version": "Версия плагина", "Plugin version:": "Версия плагина:", "Polling interval": "Интервал опроса", "Port": "Порт", "Portal": "Портал", "Portal host": "Хост портала", "Portal name": "Имя портала", "Portals": "Порталы", "Portals / CHAP / Digest": "Порталы / CHAP / контрольная сумма", "Power Management": "Питание", "Power cuts": "Отключения", "Power state": "Питание", "Powered by": "Питается от", "Powers nodes": "Питает узлы", "Prefer first source": "Предпочитать первый источник", "Preflight": "Предварительная проверка", "Preflight / Firmware": "Предварительная проверка / прошивка", "Preflight failed": "Предварительная проверка не выполнена", "Preflight is unavailable. No changes were made.": "Предварительная проверка недоступна. Изменения не внесены.", "Preflight ready": "Предварительная проверка пройдена", "Preparing cluster qualification...": "Подготовка проверки кластера…", "Present": "Есть", "Preserved": "Сохранённые", "Preview": "Предпросмотр", "Preview is incomplete, stale or incompatible. Refresh and run a new check before Apply.": "Просмотр неполный, устаревший или несовместимый. Обновите данные и выполните новую проверку перед применением.", "Preview is stale. Check and confirm again.": "Результат проверки устарел. Проверьте и подтвердите заново.", "Preview safe cleanup": "Предпросмотр очистки", "Priority": "Приоритет", "Problem": "Проблема", "Profile name": "Имя профиля", "Profile removed. Review synchronization on every node; live connectivity is not verified.": "Профиль удалён. Проверьте согласование на каждом узле; доступность хранилища не подтверждена.", "Profile retained. Some paths may already be disconnected. Review every node before retrying.": "Профиль сохранён. Часть путей уже может быть отключена. Проверьте каждый узел перед повтором.", "Profile saved. Retry synchronization after the current operation finishes on: ": "Профиль сохранён. Повторите синхронизацию после завершения текущей операции на узлах: ", "Profile state is stale. Close and refresh before editing.": "Данные профиля устарели. Закройте редактор и обновите список.", "Profiles": "Профили", "Profiles: {0}; target paths: {1}; nodes ready: {2}/{3}; pending drafts: {4}": "Профили: {0}; пути к таргетам: {1}; готовы узлы: {2}/{3}; неприменённые черновики: {4}", "Progress": "Прогресс", "Protocol": "Протокол", "Provision PVE Toolkit Block Storage": "Подготовить блочное хранилище PVE Toolkit", "QA": "QA", "QA automation context": "Контекст автоматизации QA", "QA prerequisite probe failed": "Проверка требований QA не выполнена", "QA prerequisites": "Требования QA", "QA update required: {0}": "Требуется обновление QA: {0}", "QA/support module unavailable": "Модуль QA/поддержки недоступен", "QEMU Guest Agent is unavailable. Check VM Options and the guest agent service.": "QEMU Guest Agent недоступен. Проверьте параметры VM и службу агента в гостевой системе.", "QGA not configured": "QGA не настроен", "QPs": "Пары очередей (QP)", "Qualification": "Проверка", "Qualification coordinator is offline.": "Координатор проверки недоступен.", "Qualification coordinator is offline; restore {0} before continuing.": "Координатор проверки недоступен; восстановите узел {0} перед продолжением.", "Qualification failed; support evidence is still being collected.": "Проверка завершилась ошибкой; сбор свидетельств поддержки продолжается.", "Qualification finished, but a consolidated archive could not be created because one or more node support bundles are missing.": "Проверка завершена, но общий архив не создан: отсутствуют архивы поддержки одного или нескольких узлов.", "Qualification is running on {0} node(s).": "Проверка выполняется на {0} узлах.", "Qualification runtime:": "Среда проверки:", "Queued": "В очереди", "Queueing consolidated cluster support archive...": "Постановка общего архива поддержки кластера в очередь…", "Queues": "Очереди", "RDMA": "RDMA", "RDMA (perftest)": "RDMA (perftest)", "RDMA CM (-R)": "RDMA CM (-R)", "RDMA capability is not verified on this interface": "Возможность RDMA не подтверждена на этом интерфейсе", "RDMA device": "Устройство RDMA", "RRD history": "История RRD", "RRD measurements; missing samples remain gaps": "Измерения RRD; отсутствующие значения показаны пропусками", "Read only or blocked: inspect adapter reasons and recovery status.": "Только чтение или блокировка: проверьте причины у адаптеров и состояние восстановления.", "Read only: mutation prerequisites or node privileges are unavailable.": "Только чтение: недоступны условия изменения или права на узел.", "Read the reason in the node shell: journalctl -b -u pve-toolkit-sriov-restore": "Посмотрите причину в консоли узла: journalctl -b -u pve-toolkit-sriov-restore", "Read-only access; cleanup and cancellation require Sys.Modify.": "Доступ только для чтения; для очистки и отмены требуется Sys.Modify.", "Read-only checks. No LVM or storage configuration is changed.": "Проверки только для чтения. Настройки LVM и хранилищ не изменяются.", "Read-only cluster preparation snapshot. No tests or configuration changes.": "Снимок подготовки кластера: только чтение, без тестов и изменений.", "Read-only device": "Устройство доступно только для чтения", "Read-only disk scan; cleanup requires a separate preview": "Анализ диска без изменений; очистка требует отдельного предпросмотра", "Read-only interface and route check. CHAP, sessions and LUN connectivity are not verified.": "Проверка интерфейсов и маршрутов без изменений. CHAP, сессии и доступность LUN не проверяются.", "Read-only local topology": "Локальная топология (только чтение)", "Read-only network inventory; default route does not prove management role": "Сетевой инвентарь без изменений; маршрут по умолчанию не подтверждает роль сети управления", "Read-only preview; up to 64 catalog entries. Launch rechecks authority, resources and evidence.": "Просмотр без изменений, до 64 записей каталога. Перед запуском права, ресурсы и свидетельства проверяются заново.", "Read-only snapshot. Current operations and recovery records are outside this view.": "Просмотр без изменений. Текущие операции и записи восстановления не входят в этот список.", "Read-only verification task started. Check its result before registering storage. No VG create was repeated.": "Запущена задача проверки без записи. Проверьте её результат перед регистрацией хранилища. Повторное создание VG не запускалось.", "Readiness and resources": "Готовность и ресурсы", "Readiness has not been verified": "Готовность не подтверждена", "Reading current cluster nodes...": "Чтение текущего списка узлов кластера…", "Reading is recent": "Данные свежие", "Reading local connections and current cluster scope...": "Чтение соединений узла и текущего состава кластера…", "Readings are back": "Данные снова поступают", "Readings are collected, but upsmon does not watch this UPS": "Показания собираются, но upsmon не следит за этим ИБП", "Readings on battery, without calibration": "Измерений от батареи, без калибровки", "Ready": "Готово", "Ready to run the complete Suite qualification on every online cluster node.": "Полная проверка Suite на всех доступных узлах кластера. Запуск выполняется явно.", "Reason": "Причина", "Reboot": "Перезагрузить", "Reboot or power cycle required.": "Требуется перезагрузка или отключение и включение питания.", "Reboot required": "Нужна перезагрузка", "Recheck prerequisites": "Повторить проверку", "Recommended": "Рекомендуется", "Recommended IOMMU": "Рекомендуемый IOMMU", "Reconcile LVM cache": "Согласовать кэш LVM", "Reconciliation nodes: ": "Узлы согласования: ", "Reconnect": "Переподключить", "Reconnect delay": "Задержка переподключения", "Reconnect now": "Переподключить сейчас", "Reconnecting": "Переподключение", "Recorded since": "Записи ведутся с", "Records": "Записи", "Recovery barrier cannot be cleared in the current scope.": "Барьер восстановления нельзя снять в текущем состоянии или с текущими правами.", "Recovery guide": "Руководство по восстановлению", "Recovery status": "Состояние восстановления", "Recovery verification required": "Требуется проверка восстановления", "Referenced by PVE VM/storage or an active ZFS pool": "Используется конфигурацией ВМ/хранилища PVE или активным пулом ZFS", "Refresh": "Обновить", "Refresh VM inventory before the next action.": "Обновите список VM перед следующим действием.", "Refresh campaign": "Обновить кампанию", "Refresh failed:": "Ошибка обновления:", "Refresh logs": "Обновить журналы", "Refresh operation status before changing disks.": "Обновите состояние операции перед изменением дисков.", "Refresh portals": "Обновить порталы", "Refreshing health checks…": "Обновление диагностики…", "Reinstall the package of this module on the node": "Переустановите пакет этого модуля на узле", "Reload": "Перезагрузить данные", "Reload and review Jobs before retrying.": "Обновите данные и проверьте задания перед повторной попыткой.", "Reload connections": "Обновить соединения", "Reload dashboard": "Обновить панель", "Reload devices": "Обновить устройства", "Reload interfaces": "Обновить интерфейсы", "Reload nodes": "Обновить узлы", "Reload policy and evidence preview": "Обновить политики и свидетельства", "Reload required": "Обновите проверки", "Reload the inventory and select an adapter first.": "Сначала перезагрузите данные и выберите адаптер.", "Remote LUN is absent or ambiguous": "Удалённый LUN отсутствует или неоднозначен", "Remote LUN set is incomplete or duplicated": "Набор удалённых LUN неполон или содержит дубликаты", "Remote LUN/PV is missing, changed, in use or still belongs to a VG": "Удалённый LUN/PV отсутствует, изменился, используется или ещё принадлежит VG", "Remote TCP/RDMA NVMe-oF only; local and Virtual NVMe PCIe devices are excluded.": "Только удалённые устройства TCP/RDMA NVMe-oF; локальные и Virtual NVMe PCIe исключены.", "Remote block": "Удалённые устройства", "Remote candidate identity/fingerprint is incomplete": "Идентичность или отпечаток удалённого устройства неполны", "Remote device information": "Информация об удалённом устройстве", "Remote device query failed": "Не удалось получить удалённые устройства", "Remote device query returned an invalid inventory. Reload devices.": "Запрос вернул некорректный список устройств. Обновите устройства.", "Remote iSCSI / NVMe-oF only": "Только удалённые iSCSI / NVMe-oF", "Removal outcome is unknown. Refresh the profile and every node before retrying.": "Результат удаления неизвестен. Обновите профиль и состояние каждого узла перед повтором.", "Remove": "Удалить", "Remove PV label": "Удалить метку PV", "Remove Storage": "Удалить хранилище", "Remove VG": "Удалить VG", "Remove config": "Удалить конфигурацию", "Remove desired configuration only? Existing sessions are not disconnected.": "Удалить только конфигурацию? Существующие сеансы не отключаются.", "Remove only configuration managed by this plugin?": "Удалить только конфигурацию, управляемую этим плагином?", "Remove orphan PV label": "Удалить метку свободного PV", "Remove unused VG": "Удалить неиспользуемую VG", "Removing cluster profile...": "Удаление кластерного профиля...", "Removing managed VM time source...": "Удаление управляемого источника времени VM...", "Reopen": "Открыть повторно", "Reopen max": "Максимум повторных открытий", "Repair": "Исправить", "Repair SSH": "Восстановить SSH", "Repair SSH trust guide": "Восстановление SSH-доверия", "Repair node": "Узел восстановления", "Repair packages, boot parameters and modules, then restore persisted VF state with running VM protection. A reboot may be required.": "Исправить пакеты, загрузочные параметры и модули, затем восстановить сохранённые VF с защитой работающих ВМ. Может потребоваться перезагрузка.", "Repair packages, boot parameters and modules. Restore persisted VFs separately from Adapters. A reboot may be required.": "Исправить пакеты, параметры загрузки и модули. Сохранённые VF восстанавливаются отдельно в разделе адаптеров. Может потребоваться перезагрузка.", "Replacement timeout": "Тайм-аут замены", "Replaces saved SR-IOV and boot configuration. Bootloader and initramfs may be rebuilt. Review the result before rebooting. Original files are retained for rollback on failure.": "Заменяет сохранённую конфигурацию SR-IOV и загрузки. Возможна пересборка загрузчика и initramfs. Проверьте результат перед перезагрузкой. Исходные файлы сохраняются для отката при ошибке.", "Report time": "Время отчёта", "Reported availability; not an I/O test": "Доступность по отчёту; ввод-вывод не проверялся", "Requested firmware": "Требуемая прошивка", "Required topology": "Требуемая топология", "Required topology is not available; see Required topology, Observed, and Blocker below.": "Требуемая топология недоступна; выберите узел и изучите топологию, наблюдаемое состояние и причину блокировки.", "Requirement": "Требование", "Requires attention": "Требует внимания", "Rescan nodes": "Повторно сканировать узлы", "Reserved QA launch outcome is unknown; refresh evidence without replaying.": "Результат зарезервированного запуска QA неизвестен. Обновите данные без повторного запуска.", "Reset VFs first": "Сначала сбросить VF", "Reset levels": "Сбросить уровни", "Reset refused; finish active jobs. Completed resets retain evidence.": "Очистка отклонена; завершите активные задания. Уже выполненная очистка сохраняет свидетельства.", "Resetting": "Переподключение", "Resolve": "Закрыть уведомление", "Resolved": "Закрыто", "Resolved history": "История закрытых уведомлений", "Resource": "Ресурс", "Resources": "Ресурсы", "Restart": "Перезапустить", "Restart chrony on node {0} and apply sources: {1}?": "Перезапустить chrony на ноде {0} и применить источники: {1}?", "Restart multipathd": "Перезапустить multipathd", "Restart the node when its guests can be stopped or moved": "Перезагрузите узел, когда его гостей можно остановить или перенести", "Restore SR-IOV configuration": "Восстановить конфигурацию SR-IOV", "Restore node/API access and install matching Suite and QA, then recheck": "Восстановите доступ к узлу/API и установите совместимые Suite и QA, затем повторите проверку", "Restore persisted VFs": "Восстановить сохранённые VF", "Restore scope changed. Reload and review again.": "Область восстановления изменилась. Обновите данные и проверьте план заново.", "Restore selected": "Восстановить выбранное", "Result": "Результат", "Result is unverified. Reload VM state and review Jobs before retrying.": "Результат не подтверждён. Обновите состояние ВМ и проверьте задания перед повторной попыткой.", "Results": "Результаты", "Resume unavailable": "Продолжение проверки недоступно", "Resume verification": "Продолжить проверку", "Resuming identity verification...": "Продолжение проверки идентичности…", "Retained archive": "Сохранённый архив", "Retained campaign belongs to another payload. Use New campaign to archive it explicitly; evidence is retained.": "Сохранённая кампания относится к другой сборке. Архивируйте её явно через «Новая кампания»; свидетельства сохранятся.", "Retained campaign evidence unavailable on {0}": "Свидетельства сохранённой кампании недоступны на узле {0}", "Retained label cleanup needs verification; removal will not be replayed": "Сохранённая очистка метки требует проверки; удаление не будет повторено", "Retained operation requires verification; removal will not be replayed": "Сохранённая операция требует проверки; удаление не будет повторено", "Retained originals are not deleted by acknowledgement.": "Подтверждение не удаляет сохранённые оригиналы.", "Retry interval": "Интервал повторных попыток", "Reverse direction": "Обратное направление", "Review & restore": "Проверить и восстановить", "Review and apply": "Проверить и применить", "Review draft fields before saving.": "Проверьте поля черновика перед сохранением.", "Review failed objects and task logs; refresh before retrying.": "Проверьте объекты с ошибками и журналы задач; перед повтором обновите состояние.", "Review host operation": "Проверить операцию на узле", "Reviewed SR-IOV plan is stale or does not match the selection.": "Проверенный план SR-IOV устарел или не соответствует выбору.", "Round ID": "ID этапа", "Run RDMA test": "Запустить тест RDMA", "Run Self-Test": "Запустить самопроверку", "Run checks for this campaign?": "Запустить проверки этой кампании?", "Run doctor": "Запустить Doctor", "Run full qualification": "Запустить полную проверку", "Run iperf3 test": "Запустить тест iperf3", "Run test": "Запустить тест", "Run test generates high-rate traffic between the selected endpoints; use a maintenance window. Unknown or down links are excluded.": "Запуск теста создаёт интенсивный трафик между выбранными интерфейсами; используйте окно обслуживания. Неизвестные и неработающие каналы исключены.", "Run: ha-manager crm-command arm-ha": "Выполните: ha-manager crm-command arm-ha", "Run: systemctl enable nut.target nut-monitor": "Выполните: systemctl enable nut.target nut-monitor", "Run: systemctl restart nut-monitor": "Выполните: systemctl restart nut-monitor", "Running": "Выполняется", "Running kernel": "Работающее ядро", "Running or locked VM uses this PF/VF": "Этот PF/VF используется работающей или заблокированной ВМ", "Running suite doctor...": "Выполняется Doctor Suite...", "Runtime": "Среда QA", "Runtime cap.": "Доступная ёмкость", "Runtime drift": "Отклонения во время работы", "Runtime state": "Текущее состояние", "SHUTDOWNCMD is a usual shutdown command. It was not run": "SHUTDOWNCMD содержит обычную команду выключения. Команда не запускалась", "SHUTDOWNCMD is not a usual shutdown command, so its effect is not known": "SHUTDOWNCMD содержит не обычную команду выключения, поэтому её действие неизвестно", "SR-IOV adapters": "Адаптеры SR-IOV", "SR-IOV assignment permission is unavailable.": "Право изменения назначений SR-IOV недоступно.", "SR-IOV changes wait for a restart of the node": "Изменения SR-IOV вступят в силу после перезагрузки узла", "SR-IOV inventory does not match the selected VM and node.": "Список SR-IOV не соответствует выбранной ВМ и узлу.", "SR-IOV job result is unverified. Refresh node state and review Jobs before retrying.": "Результат задачи SR-IOV не подтверждён. Обновите состояние узла и проверьте задачи перед повтором.", "SR-IOV recovery": "Восстановление SR-IOV", "SSH": "SSH", "SSH check passed; reverse direction is not verified.": "SSH-проверка пройдена; обратное направление не проверено.", "SSH inventory identity is invalid; refresh before checking.": "Идентификатор узла не подтверждён. Обновите данные перед проверкой.", "SSH inventory is stale. Refresh before checking.": "Список узлов для SSH устарел. Обновите его перед проверкой.", "SSH trust": "SSH-доверие", "SSH trust between PVE nodes": "SSH-доверие между узлами PVE", "Safe cleanup preview": "Предпросмотр безопасной очистки", "Safe fix": "Безопасное исправление", "Safety": "Безопасность", "Satisfied paths": "Пути, отвечающие требованиям", "Save": "Сохранить", "Save draft": "Сохранить черновик", "Save multipath config": "Сохранить конфигурацию multipath", "Saved campaign matrix differs. Use New campaign to archive it explicitly; evidence is retained.": "Матрица сохранённой кампании отличается. Создайте новую кампанию, явно архивировав прежнюю; свидетельства сохраняются.", "Saved discovery portals are scanned automatically.": "Сохранённые порталы обнаружения сканируются автоматически.", "Saved portal": "Сохранённый портал", "Saving draft. Closing this window does not cancel the request.": "Сохранение черновика. Закрытие окна не отменяет запрос.", "Saving draft...": "Сохранение черновика…", "Scope": "Область", "Scope: VM {0}; node {1}; state {2}.": "Область: ВМ {0}; узел {1}; состояние {2}.", "Scope: cluster; coordinator {0}; campaign {1}": "Область: кластер; координатор {0}; кампания {1}", "Search alerts": "Поиск уведомлений", "Search alerts...": "Поиск уведомлений...", "Search logs": "Поиск в логах", "Search logs...": "Поиск в логах...", "Seconds": "Секунды", "See technical details": "См. технические подробности", "Select a VF to inspect host metadata.": "Выберите VF для просмотра сведений хоста.", "Select a device to see its wipe eligibility.": "Выберите устройство, чтобы проверить возможность очистки.", "Select a hardware PHC before applying this mode.": "Выберите аппаратный PHC перед применением этого режима.", "Select a node and reload its interfaces.": "Выберите узел и загрузите список его интерфейсов.", "Select a node to inspect topology, blockers and support evidence.": "Выберите узел для просмотра топологии, причин блокировки и свидетельств поддержки.", "Select a physical SR-IOV adapter": "Выберите физический адаптер SR-IOV", "Select a prerequisite for its observed state and next step.": "Выберите требование для просмотра состояния и следующего шага.", "Select a record and press Enter or View details.": "Выберите запись и нажмите Enter или «Открыть подробности».", "Select an exact target and check before applying.": "Выберите точный объект и выполните проверку перед изменениями.", "Select at least one node or enable All current and future nodes.": "Выберите хотя бы один узел или включите все текущие и будущие узлы.", "Select endpoints and check their node permissions.": "Выберите конечные точки и проверьте права на их нодах.", "Select guest hardware PHC": "Выберите аппаратный PHC гостевой системы", "Select the coordinator and valid context references first.": "Сначала выберите координатор и укажите корректные ссылки контекста.", "Selected": "Выбрано", "Selected cluster nodes": "Выбранные узлы кластера", "Selected evidence is invalid, stale or belongs to another context": "Выбранное свидетельство недействительно, устарело или относится к другому контексту", "Selected node details": "Подробности выбранного узла", "Selected nodes": "Выбранные узлы", "Selected prerequisite details": "Подробности выбранного требования", "Selected source": "Выбранный источник", "Selection changed. Check and confirm the current target.": "Выбор изменился. Проверьте и подтвердите текущий объект.", "Serial": "Серийный номер", "Server interface": "Интерфейс сервера", "Service": "Служба", "Service state": "Состояние службы", "Session CHAP password": "Пароль CHAP сессии", "Session CHAP user": "Пользователь CHAP сессии", "Session auth": "Аутентификация сессии", "Session reopen max": "Максимум повторных открытий сессии", "Sessions": "Сессии", "Set MINSUPPLIES in /etc/nut/upsmon.conf to 1 or more": "Задайте MINSUPPLIES не меньше 1 в /etc/nut/upsmon.conf", "Set MODE in /etc/nut/nut.conf, then run: systemctl enable --now nut.target nut-monitor": "Задайте MODE в /etc/nut/nut.conf, затем выполните: systemctl enable --now nut.target nut-monitor", "Set SHUTDOWNCMD in /etc/nut/upsmon.conf": "Задайте SHUTDOWNCMD в /etc/nut/upsmon.conf", "Set ignorelb and override.battery.runtime.low in /etc/nut/ups.conf on the NUT server to the time needed or more": "На сервере NUT задайте в /etc/nut/ups.conf параметры ignorelb и override.battery.runtime.low не меньше нужного времени", "Set ignorelb and override.battery.runtime.low in /etc/nut/ups.conf on the NUT server to the time needed or more, or shorten the shutdown timeouts of the guests": "На сервере NUT задайте в /etc/nut/ups.conf параметры ignorelb и override.battery.runtime.low не меньше нужного времени либо сократите время ожидания выключения гостей", "Set ignorelb and override.battery.runtime.low in /etc/nut/ups.conf on the NUT server, if the UPS reports the time left": "Если ИБП сообщает остаток времени, задайте на сервере NUT в /etc/nut/ups.conf параметры ignorelb и override.battery.runtime.low", "Set the HA shutdown policy to freeze under Datacenter, Options": "Выберите для HA политику выключения freeze: «Датацентр», «Параметры»", "Settings": "Настройки", "Severity": "Важность", "Shared": "Общее", "Shared storage observations are unavailable or inconsistent; inspect per-node visibility": "Наблюдения общего хранилища недоступны или расходятся; проверьте доступность на каждом узле", "Shorten the shutdown timeouts of the guests under Options, Start/Shutdown order": "Сократите время ожидания выключения гостей: «Параметры», «Порядок запуска и отключения»", "Shutdown": "Выключение", "Shutdown by NUT": "Выключение через NUT", "Signatures / reasons": "Сигнатуры / причины", "Signed browser evidence SHA256": "SHA256 подписанного UI evidence", "Signed browser evidence requires a lab policy and exact campaign/round IDs.": "Для подписанного UI evidence нужны политика стенда и точные ID кампании/этапа.", "Signed evidence must match the approved policy, build, campaign and round. Schema presence is not browser test evidence.": "Подписанное evidence должно соответствовать политике, сборке, кампании и этапу. Наличие schema не доказывает прохождение UI-тестов.", "Size": "Размер", "Some answers need a look before you rely on the shutdown": "Прежде чем полагаться на выключение, проверьте отмеченные пункты", "Some selected nodes are absent from the current inventory. Reload or change the selection.": "Некоторых выбранных узлов нет в текущем списке. Обновите список или измените выбор.", "Source": "Источник", "Source IP": "Исходный IP", "Source IP (NVMe)": "Исходный IP (NVMe)", "Source interface": "Исходный интерфейс", "Source network policy": "Политика сети источника", "Source path": "Исходный путь", "Stable device path is unavailable or changed": "Постоянный путь устройства недоступен или изменился", "Stale": "Устарело", "Stale preparation snapshot. Recheck prerequisites before preparing or running tests.": "Снимок подготовки устарел. Повторите проверку перед подготовкой или запуском тестов.", "Stale snapshot. Refresh to verify current state.": "Снимок устарел. Обновите для проверки текущего состояния.", "Standalone controller": "Отдельный контроллер", "Standalone lifecycle:": "Жизненный цикл отдельного контроллера:", "Standard disks": "Стандартные диски", "Start": "Запустить", "Start chrony on the page System of the node": "Запустите chrony на странице «Система» этого узла", "Starting": "Запуск", "Starting VG task...": "Запуск задачи создания VG…", "Starting listener": "Запуск слушателя", "Startup": "Запуск", "State": "Состояние", "State changed. Reload and review a new plan.": "Состояние изменилось. Обновите проверки и рассмотрите новый план.", "State not reported": "Состояние не сообщается", "State will be refreshed after the operation.": "Состояние обновится после операции.", "Status": "Статус", "Status is unavailable on {0} node(s); {1} job(s) were last reported active. Retry status before starting or archiving a campaign.": "Статус недоступен на {0} узлах; по последним данным активны заданий: {1}. Повторите проверку статуса перед запуском или архивированием кампании.", "Status retry {0}: {1}": "Повтор получения состояния {0}: {1}", "Stop": "Остановить", "Stop active checks for this campaign?": "Остановить активные проверки этой кампании?", "Stop guests or move them to another node": "Остановите часть ВМ и контейнеров или перенесите их на другой узел", "Stop the VM before changing SR-IOV VFs.": "Остановите ВМ перед изменением назначений VF SR-IOV.", "Stopped": "Остановлено", "Stopped (host only)": "Остановлена (только хост)", "Storage": "Хранилище", "Storage Connectivity": "Подключения хранилища", "Storage ID": "Идентификатор хранилища", "Storage backend": "Модуль хранилища", "Storage behavior": "Поведение хранилища", "Storage configuration changed during refresh. Reload devices.": "Конфигурация хранилищ изменилась во время обновления. Обновите устройства.", "Storage configuration is unavailable. Reload devices.": "Конфигурация хранилищ недоступна. Обновите устройства.", "Storage inventory": "Инвентаризация хранилищ", "Storage is not available on the node": "Хранилище недоступно на узле", "Storage nodes": "Узлы хранилища", "Storage or node observation is unavailable": "Сведения о хранилище или узле недоступны", "Storage plugin update: checking…": "Обновление плагина хранилища: проверка…", "Storage utilization is high": "Хранилище почти заполнено", "Storage visibility": "Доступность хранилищ", "Storage →": "Хранилище →", "Streams": "Потоки", "Subsystem NQN": "NQN подсистемы", "Subtype": "Подтип", "Succeeded": "Выполнено", "Suite API unavailable": "API Suite недоступен", "Suite core": "Core Suite", "Suite doctor": "Doctor Suite", "Support Bundle": "Архив для поддержки", "Support Bundles": "Архивы для поддержки", "Support bundle": "Архив поддержки", "Support bundles": "Архивы поддержки", "Synchronization": "Согласование", "Synchronization busy": "Синхронизация занята", "Synchronizing": "Синхронизация", "System routing / default": "Системная маршрутизация", "Take ownership of matching local desired connections": "Принять управление соответствующими локальными подключениями", "Target": "Цель", "Target I/O portals": "Целевые порталы ввода-вывода", "Target address": "Адрес цели", "Target node": "Целевой узел", "Target storage": "Целевое хранилище", "Target storage (all local disks)": "Целевое хранилище (все локальные диски)", "Task": "Задача", "Task acceptance is unverified. Check node Tasks before retrying.": "Запуск задачи не подтверждён. Проверьте задачи узла перед повторной попыткой.", "Task completed. Reload and check the resulting state.": "Задача завершена. Обновите данные и проверьте результат.", "Task failed or peer verification is pending. Check its log, then use Resume verification. Do not recreate an already created VG.": "Задача завершилась с ошибкой или ожидает проверки на других узлах. Проверьте её журнал и выберите продолжение проверки. Не создавайте повторно уже созданную VG.", "Task failed or verification is incomplete. Inspect the task and retained operation.": "Задача не выполнена или проверка неполная. Изучите задачу и сохранённую операцию.", "Task monitoring timed out; inspect the retained PVE task": "Истекло время наблюдения; проверьте сохранённую задачу PVE", "Task status unavailable. Check the PVE task log before retrying.": "Статус задачи недоступен. Перед повтором проверьте журнал задачи PVE.", "Task status unavailable; inspect the PVE task": "Статус задачи недоступен; проверьте задачу PVE", "Technical details": "Технические подробности", "Temp": "Температура", "Terminal": "Завершённые", "Terminal / keep": "Завершено / оставить", "Test": "Тест", "The NUT server does not answer for this UPS": "Сервер NUT не отвечает на запрос об этом ИБП", "The UPS does not report how long the battery lasts after the low battery signal": "ИБП не сообщает, на сколько хватит батареи после сигнала о низком заряде", "The UPS is connected to another system, but upsmon is the primary here": "ИБП подключён к другой системе, но upsmon здесь главный", "The UPS is connected to this node, but upsmon is only a secondary": "ИБП подключён к этому узлу, но upsmon здесь ведомый", "The UPS package is not installed on this node": "На этом узле не установлен пакет ИБП", "The UPS package is not ready on this node.": "Пакет ИБП на этом узле не готов к работе.", "The UPS package on this node is older and gives no summary": "Пакет ИБП на этом узле старее и не передаёт сводку", "The UPS state is not checked here": "Состояние ИБП здесь не проверяется", "The adopted connection becomes a cluster-wide template for all current and future nodes. Target portals, transport, recovery settings and source-network policy are copied from the working connection; each node resolves its matching source interface/IP before Apply.": "Принятое подключение становится шаблоном для всех текущих и будущих узлов. Порталы таргета, транспорт, настройки восстановления и политика исходной сети копируются из рабочего подключения; перед применением каждый узел выбирает подходящие интерфейс и IP.", "The battery lasts long enough after the low battery signal": "После сигнала о низком заряде батареи хватит на выключение", "The battery may be empty before the shutdown is complete": "Батарея может разрядиться раньше, чем узел выключится", "The battery probably lasts long enough, but the UPS does not report the time left at low battery": "Батареи, вероятно, хватит, но ИБП не сообщает, сколько времени остаётся при низком заряде", "The clock of the node is not synchronized": "Часы узла не синхронизированы", "The guests and the HA settings of this node cannot be read": "Не удалось прочитать список гостей и настройки HA этого узла", "The iSCSI iface has no verifiable network binding": "Не удалось подтвердить сетевую привязку iface iSCSI", "The last check of the UPS was interrupted. To check it again, run on this node:": "Последняя проверка ИБП была прервана. Чтобы проверить его снова, выполните на этом узле:", "The log of power cuts cannot be read on this node.": "Журнал отключений на этом узле не читается.", "The log starts with the next reading.": "Журнал начнётся со следующего опроса ИБП.", "The node gives no usable answer": "Узел не дал пригодного ответа", "The nodes of the cluster cannot be read": "Не удалось получить список узлов кластера", "The number of virtual functions differs from the saved settings": "Число VF отличается от сохранённых настроек", "The program in SHUTDOWNCMD does not exist or cannot be started": "Программы из SHUTDOWNCMD нет, или её нельзя запустить", "The required node or VM privileges are unavailable.": "Необходимые права узла или VM недоступны.", "The route uses a different source interface": "Маршрут использует другой исходный интерфейс", "The saved UPS histories cannot be read": "Не удаётся прочитать сохранённые истории ИБП", "The saved readings cannot be read": "Не удаётся прочитать сохранённые показания", "The selected iSCSI iface is unavailable": "Выбранный iface iSCSI недоступен", "The selected route interface is absent or down": "Интерфейс выбранного маршрута отсутствует или выключен", "The shutdown by NUT needs attention on": "Проверьте выключение через NUT на узлах", "The shutdown check gave no answer on this node": "Проверка выключения не дала ответа на этом узле", "The shutdown may take longer than 30 minutes. The system then switches the node off at once": "Выключение может занять больше 30 минут. Тогда система отключит узел сразу", "The shutdown settings are being checked": "Настройки выключения проверяются", "The source address is not assigned to this interface": "Исходный адрес не назначен этому интерфейсу", "The state of this module cannot be read": "Не удаётся получить состояние модуля", "The state or the settings of upsmon cannot be read": "Не удалось прочитать состояние или настройки upsmon", "The time on battery is estimated from readings. A short return of mains power between them is not noticed. \"Measured\" means that the upper limit is not known.": "Время от батареи оценено по опросам. Краткий возврат сети между ними не виден. «Измерено» означает, что верхняя граница неизвестна.", "The time service chrony does not run": "Служба времени chrony не работает", "The virtual functions cannot be compared with the saved settings": "Не удаётся сравнить VF с сохранёнными настройками", "The virtual functions were not restored when the node started": "VF не восстановлены при запуске узла", "These values apply to the next run. No job is started in this window.": "Значения применяются к следующему запуску. Это окно не запускает задания.", "This UPS is not available now. Select another one.": "Этот ИБП сейчас недоступен. Выберите другой.", "This action irreversibly removes filesystem, partition-table and LVM signatures from this remote LUN. All cluster nodes must be online; mounted, referenced, degraded or PV/VG-owned devices are refused.": "Действие необратимо удаляет сигнатуры файловой системы, таблицы разделов и LVM с этого удалённого LUN. Все узлы кластера должны быть доступны. Смонтированные, используемые, деградировавшие устройства и устройства в PV/VG блокируются.", "This is a check of settings and worst case times. Nothing is changed. Try a real shutdown before you rely on it.": "Проверяются только настройки и наибольшее возможное время, ничего не меняется. Прежде чем полагаться на результат, проведите настоящее выключение.", "This node is not ready to be shut down in a power cut": "Узел не готов к выключению при отключении питания", "This node is set up as a secondary of a UPS on another system": "Этот узел настроен как ведомый: ИБП подключён к другой системе", "This node is set up as the primary: it waits for the others and switches the UPS off": "Этот узел настроен как главный: он ждёт остальные узлы и отключает ИБП", "This node was not started in the admitted round. Continue resumes only unstarted nodes.": "Этот узел ещё не запущен в согласованной попытке. Продолжение запускает только не начатые узлы.", "This page only reads. The page \"Power Management\" of a node shows its history and checks the shutdown settings in detail.": "Эта страница только показывает данные. История и подробная проверка настроек выключения есть на странице «Питание» каждого узла.", "Time": "Время", "Time Sync": "Синхронизация времени", "Time Sync integration error:": "Ошибка интеграции синхронизации времени:", "Time Sync is not installed or not available on node {0}.": "Синхронизация времени не установлена или недоступна на узле {0}.", "Time Sync task could not start": "Не удалось запустить задачу синхронизации времени", "Time Sync view is unavailable.": "Раздел синхронизации времени недоступен.", "Time left": "Осталось", "Time left at low battery": "Остаток при низком заряде", "Time needed": "Нужно времени", "Time on battery": "Время от батареи", "Time range": "Период", "Time since the previous reading is uncertain": "Время с прошлого измерения неизвестно", "Time source": "Источник времени", "Times on battery": "Переходов на батарею", "Timestamp": "Метка времени", "To attach VMClock, power off the VM first. Start the VM and apply again for guest setup.": "Перед подключением VMClock выключите ВМ. Затем запустите ВМ и примените настройку гостевой системы.", "To collect every minute, also after a reboot, run on this node:": "Чтобы собирать данные каждую минуту, в том числе после перезагрузки, выполните на этом узле:", "Tool": "Утилита", "Tools": "Инструменты", "Top": "Первые", "Topology": "Топология", "Total": "Всего", "Transient status request failed": "Временная ошибка получения состояния", "Transport": "Транспорт", "Troubleshooting": "Устранение неполадок", "Try the command when the node may go down, or use: /sbin/shutdown -h +0": "Проверьте команду, когда узел можно выключить, или используйте: /sbin/shutdown -h +0", "Type": "Тип", "UPS": "ИБП", "UPS alarm": "ИБП сообщает о неисправности", "UPS check in progress": "Идёт проверка ИБП", "UPS control": "Управление ИБП", "UPS devices": "ИБП", "UPS driver data is out of date": "Данные драйвера ИБП устарели", "UPS driver disconnected": "Драйвер ИБП отключён", "UPS driver starting": "Драйвер ИБП запускается", "UPS identity": "Какой это ИБП", "UPS not confirmed": "ИБП не подтверждён", "UPS not enrolled, or an older history": "ИБП не добавлен, или история старого формата", "UPS output is off": "Выход ИБП выключен", "UPS reports no serial number": "ИБП не сообщает серийный номер", "Unable to evaluate cluster alerts": "Не удалось проверить уведомления кластера", "Unable to list cluster nodes": "Не удалось получить список узлов кластера", "Unable to list nodes": "Не удалось получить список нод", "Unable to queue cluster archive": "Не удалось поставить архив кластера в очередь", "Unable to read cluster archive status": "Не удалось получить состояние архива кластера", "Unable to start": "Не удалось запустить", "Unavailable": "Недоступно", "Uncheck conflicting VFs before applying this selection.": "Снимите выбор конфликтующих VF перед применением.", "Unknown": "Неизвестно", "Unknown device size": "Размер устройства неизвестен", "Unknown error": "Неизвестная ошибка", "Unknown power state": "Состояние питания неизвестно", "Unknown: not enrolled, or an older history": "Неизвестно: ИБП не добавлен, или история старого формата", "Unsupported": "Не поддерживается", "Unsupported OS": "Неподдерживаемая ОС", "Unusable sources": "Недоступные источники", "Unused signatures can be wiped after explicit confirmation. Backend checks all cluster nodes again.": "Неиспользуемые сигнатуры можно очистить после явного подтверждения. Сервер повторно проверит все ноды кластера.", "Unverified node response": "Неподтверждённый ответ узла", "Unverified or stale network response": "Ответ сетевой проверки не подтверждён или устарел", "Update available": "Доступно обновление", "Update firmware online": "Обновить прошивку онлайн", "Update storage plugin": "Обновить плагин хранилища", "Updated": "Обновлено", "Updates automatically": "Обновляется автоматически", "Usable sources": "Доступные источники", "Usage": "Использование", "Use": "Использовать", "Use a fresh round ID for new evidence.": "Используйте новый ID этапа для нового evidence.", "Use recommended IOMMU": "Использовать рекомендуемый IOMMU", "Use the exact lowercase hexadecimal reference.": "Введите точный идентификатор в шестнадцатеричном формате, строчные буквы.", "Used": "Использовано", "Used by another block stack": "Используется другим блочным устройством", "User": "Пользователь", "User friendly names": "Понятные имена устройств", "V": "В", "VF MAC": "MAC виртуальной функции", "VF PCI": "PCI виртуальной функции", "VF PHC": "PHC виртуальной функции", "VF assignment conflict": "Конфликт назначения VF", "VF count changes reset networking; MAC addresses are reapplied. Matching VF counts are verified without rewriting MACs.": "Изменение числа VF сбрасывает сетевые функции и заново задаёт MAC. При совпадении числа VF выполняется проверка без изменения MAC.", "VF inventory is stale or unverified. Reload before changing assignments.": "Список VF устарел или не проверен. Обновите его перед изменением назначений.", "VF reset or firmware changes can interrupt networking. Firmware rollback may require manual recovery.": "Сброс VF или изменение прошивки может прервать сеть. Откат прошивки может потребовать ручного восстановления.", "VFs assigned to other VMs are locked.": "VF, назначенные другим ВМ, заблокированы.", "VG contains logical volumes, including hidden volumes": "VG содержит логические тома, включая скрытые", "VG inventory unavailable": "Список VG недоступен", "VG is read-only, partial, exported, clustered or shared-LVM managed": "VG доступна только для чтения, неполна, экспортирована либо управляется clustered/shared LVM", "VG is still present or its name was reused; removal is not verified": "VG ещё существует или её имя использовано повторно; удаление не подтверждено", "VG name": "Имя VG", "VG name/UUID is absent, changed or ambiguous": "Имя или UUID VG отсутствует, изменилось или неоднозначно", "VG removed; separately verified PV cleanup": "VG удалена; отдельная очистка PV подтверждена", "VG removed; unused PV labels retained": "VG удалена; неиспользуемые метки PV сохранены", "VG sequence is unavailable": "Номер изменения VG недоступен", "VG/cluster state changed under lock; refresh preview": "VG или состояние кластера изменились под блокировкой; обновите предварительную проверку", "VM": "ВМ", "VM / VF assignments": "Назначения ВМ / VF", "VM IDs": "Идентификаторы ВМ", "VM SR-IOV": "SR-IOV ВМ", "VM Time Sync": "Синхронизация времени ВМ", "VM Time Sync status": "Состояние синхронизации ВМ", "VM action result is unverified. Refresh and review Tasks before retrying.": "Результат действия VM не подтверждён. Обновите данные и проверьте задачи перед повтором.", "VM impact": "Влияние на ВМ", "VM inspection has not run yet.": "Проверка ВМ ещё не запускалась.", "VM inventory checked. Action permissions are checked before execution.": "Список VM проверен. Права на действие проверяются перед выполнением.", "VM inventory unavailable. Refresh to retry.": "Список VM недоступен. Обновите для повторной проверки.", "VM observation is stale. Refresh before changing configuration.": "Данные VM устарели. Обновите их перед изменением конфигурации.", "VM state": "Состояние ВМ", "VM state changed. Refresh and reopen the action.": "Состояние VM изменилось. Обновите данные и откройте действие снова.", "VM state or permissions changed. Refresh before retrying.": "Состояние VM или права изменились. Обновите данные перед повтором.", "VMClock attached": "VMClock подключён", "VMClock host support": "Поддержка VMClock хостом", "VMs": "ВМ", "Value": "Значение", "Vendor": "Производитель", "Verification required": "Требуется проверка", "Verified": "Проверено", "Verified SSH repair": "Проверяемое восстановление SSH", "Verified route": "Маршрут проверен", "Verify": "Проверить", "Verify peer identity first. For authentication rejection inspect authorized_keys, the selected key and effective root login policy. For a host-key mismatch verify the peer fingerprint out of band and follow native Proxmox cluster recovery. Do not blindly delete known_hosts or accept a new key. Run this check again in both directions after repair.": "Сначала подтвердите идентификатор узла. При отказе входа проверьте authorized_keys, выбранный ключ и действующие правила входа root. При конфликте ключа хоста подтвердите его отпечаток по независимому каналу и следуйте штатному восстановлению кластера Proxmox. Не удаляйте known_hosts и не принимайте новый ключ без проверки. После восстановления повторите проверку в обоих направлениях.", "Verify result": "Проверить результат", "Verify the retained VG retirement before removing its PV labels": "Проверьте сохранённый результат удаления VG перед очисткой её меток PV", "Verify the stopped operation and backing volumes before allowing VM start.": "Проверьте завершение операции и базовые тома перед разрешением запуска ВМ.", "Verify the task log, VM configuration and backing volumes before manual recovery.": "Перед ручным восстановлением проверьте журнал задачи, конфигурацию ВМ и базовые тома.", "Version": "Версия", "View changed; request was not sent.": "Представление изменилось; запрос не отправлен.", "View details": "Открыть подробности", "Virtual Function assignment updated.": "Назначение виртуальных функций обновлено.", "Virtual NVMe diagnostics": "Диагностика Virtual NVMe", "Virtual NVMe parameters": "Параметры Virtual NVMe", "Volume group": "Группа томов", "WWID / stable ID": "WWID / стабильный ID", "Wait for the running task, or remove a lock that was left behind: qm unlock ID, pct unlock ID": "Дождитесь конца задачи или снимите оставшуюся блокировку: qm unlock ID, pct unlock ID", "Warning": "Предупреждение", "Warnings": "Предупреждения", "What to do": "Что сделать", "Wipe eligibility": "Возможность очистки", "Wipe eligibility is unknown or refused. Reload devices.": "Возможность очистки неизвестна или очистка запрещена. Обновите устройства.", "Wipe metadata": "Стереть метаданные", "Wipe remote LUN metadata": "Очистить метаданные удалённого LUN", "Wipe unavailable": "Очистка недоступна", "Write LVM metadata to {0}, {1} bytes, on writer {2}? Existing data must not be present.": "Записать метаданные LVM на {0}, {1} байт, на узле {2}? На устройстве не должно быть существующих данных.", "Writer node": "Узел записи", "Yes": "Да", "You have no permission to read this node": "Нет прав на чтение данных этого узла", "acknowledged": "Подтверждено", "active": "Активно", "alerts": "предупреждений", "archived": "Архивировано", "auto / keep existing": "автоматически / сохранить текущее", "bytes": "байт", "cluster resources unavailable": "Ресурсы кластера недоступны", "context fields": "полей контекста", "critical": "Критическая ошибка", "damaged or unknown format": "повреждена или неизвестный формат", "discoveryDB: auto-import": "discoveryDB: автоматический импорт", "earlier enrollment": "до повторного добавления ИБП", "estimate": "оценка", "h": "ч", "hardware": "аппаратные", "health endpoint unavailable": "API диагностики недоступен", "historical events; not current health": "событий в истории; это не текущее состояние", "iSCSI Settings": "Настройки iSCSI", "iSCSI iface and source interface disagree": "Сетевой интерфейс не совпадает с привязкой iface iSCSI", "iSCSI interface": "Интерфейс iSCSI", "iSCSI recovery / authentication": "Восстановление / аутентификация iSCSI", "iSCSI session is not active": "Сессия iSCSI не активна", "in use": "занята", "info": "Сведения", "iperf3 below 3.16 has limited multithread support": "iperf3 ниже 3.16 имеет ограниченную поддержку многопоточности", "leave blank to keep current": "Оставьте пустым для сохранения текущего значения", "measured": "измерено", "min": "мин", "no power cuts recorded": "отключений не записано", "nodes observed": "узлов опрошено", "not checked in time": "не успели проверить", "not installed": "не установлено", "optional": "необязательно", "optional friendly name": "необязательное понятное имя", "optional host interface": "необязательный интерфейс хоста", "optional open-iscsi iface": "необязательный iface open-iscsi", "ptp_kvm module": "Модуль ptp_kvm", "ptp_vmclock module": "Модуль ptp_vmclock", "qualification runtime is incompatible": "Среда проверки несовместима", "readable": "читается", "resolved": "Закрыто", "s": "с", "select configured host": "выберите настроенный хост", "text contains...": "текст содержит…", "unavailable": "недоступно", "upsmon does not run, so a power cut never shuts this node down": "Служба upsmon не работает, поэтому при отключении питания узел не выключится", "upsmon has no shutdown command": "В настройках upsmon нет команды выключения", "upsmon is not set up, so a power cut never shuts this node down": "Служба upsmon не настроена, поэтому при отключении питания узел не выключится", "upsmon is not signed in to the NUT server of this UPS": "Служба upsmon не вошла на сервер NUT этого ИБП", "upsmon runs and starts with the node": "Служба upsmon работает и запускается вместе с узлом", "upsmon runs now but does not start with the node": "Служба upsmon сейчас работает, но не запускается вместе с узлом", "upsmon watches no UPS that powers this node": "Служба upsmon не следит ни за одним ИБП, который питает этот узел", "upsmon.conf was changed after upsmon had started, so upsmon may still use the older settings": "Файл upsmon.conf изменён после запуска upsmon, поэтому upsmon может работать со старыми настройками", "version skew": "различие версий", "virtual": "виртуальные", "warning": "Предупреждение", "{0} devices": "Устройств: {0}", "{0} differs across cluster nodes": "Поле {0} различается между узлами кластера", "{0} node(s) have verified topology and are ready to capture; click Continue qualification.": "Топология подтверждена на {0} узлах; для сбора свидетельств нажмите «Продолжить проверку».", "{0} node(s) passed this qualification step.": "Этот шаг проверки пройден на {0} узлах.", "{0} node(s) reported an error.": "Узлов с ошибкой: {0}.", "{0} node(s) require an operator action before qualification can continue.": "Перед продолжением проверки требуется действие оператора на {0} узлах.", "{0} nodes / {1} LUNs / exactly {2} paths": "{0} узлов / {1} LUN / ровно {2} путей", "{0} nodes / {1} LUNs / paths {2}": "{0} узлов / {1} LUN / пути {2}", "{0} prerequisites observed": "Проверено требований: {0}", "{0} unhealthy": "С проблемами: {0}"};
    var diagnostics = [{"code": "vg.identity", "source": "VG name/UUID is absent, changed or ambiguous"}, {"code": "vg.sequence", "source": "VG sequence is unavailable"}, {"code": "vg.logical-volumes", "source": "VG contains logical volumes, including hidden volumes"}, {"code": "vg.attributes", "source": "VG is read-only, partial, exported, clustered or shared-LVM managed"}, {"code": "vg.pv-set", "source": "Complete PV set (1 to 64 remote PVs) is required"}, {"code": "vg.pv-identity", "source": "PV UUID inventory is incomplete, duplicated or changed"}, {"code": "vg.lun-set", "source": "Remote LUN set is incomplete or duplicated"}, {"code": "lun.identity", "source": "Remote candidate identity/fingerprint is incomplete"}, {"code": "pv.storage", "source": "PV is registered as PVE storage"}, {"code": "lun.path", "source": "No verified usable remote path"}, {"code": "vg.cluster", "source": "Every node must agree on VG/PV/LUN identity and sequence, with no usage"}, {"code": "vg.pending", "source": "Retained operation requires verification; removal will not be replayed"}, {"code": "lun.absent", "source": "Remote LUN is absent or ambiguous"}, {"code": "pv.orphan-identity", "source": "Exactly one verified orphan PV UUID is required"}, {"code": "pv.duplicate", "source": "PV UUID is absent or duplicated in LVM inventory"}, {"code": "pv.vg-owner", "source": "PV still belongs to a VG; remove an unused VG separately"}, {"code": "pv.allocation", "source": "PV is allocated, missing, exported or its allocation/format state is unknown"}, {"code": "lun.local-path", "source": "Invalid local device path"}, {"code": "pv.cluster", "source": "Every current node must agree on the same unused orphan PV/LUN"}, {"code": "pv.vg-pending", "source": "Verify the retained VG retirement before removing its PV labels"}, {"code": "pv.pending", "source": "Retained label cleanup needs verification; removal will not be replayed"}, {"code": "iscsi.session", "source": "iSCSI session is not active"}, {"code": "iscsi.raw-paths", "source": "Multiple raw paths require dm-multipath"}, {"code": "lun.stable-path", "source": "Stable device path is unavailable or changed"}, {"code": "lun.size", "source": "Unknown device size"}, {"code": "lun.geometry", "source": "Block geometry is unavailable"}, {"code": "lun.lvm-owner", "source": "Existing LVM PV/VG"}, {"code": "lun.references", "source": "Referenced by PVE VM/storage or an active ZFS pool"}, {"code": "lun.swap", "source": "Active swap"}, {"code": "lun.partitions", "source": "Partitions present"}, {"code": "lun.mount", "source": "Mounted filesystem"}, {"code": "lun.holders", "source": "Used by another block stack"}, {"code": "lun.disappeared", "source": "Block device disappeared during inventory"}, {"code": "lun.readonly", "source": "Read-only device"}, {"code": "cluster.quorum", "source": "PVE cluster has no quorum"}, {"code": "lun.owner", "source": "LUN belongs to an existing PV/VG or registered storage"}, {"code": "cluster.online", "source": "All cluster nodes must be online to verify that the LUN is unused"}, {"code": "nvme.identity", "source": "NVMe-oF namespace identity is unavailable"}, {"code": "ssh.untested", "source": "Not tested. Native pin presence does not prove authentication."}, {"code": "ssh.offline", "source": "Peer is offline; no SSH probe permitted."}, {"code": "ssh.identity", "source": "Peer identity/state changed; refresh SSH inventory before a new check"}, {"code": "cluster.identity", "source": "Local identity or cluster membership is inconsistent"}, {"code": "vg.changed", "source": "VG/cluster state changed under lock; refresh preview"}, {"code": "vg.unverified", "source": "VG is still present or its name was reused; removal is not verified"}, {"code": "lun.changed", "source": "Remote LUN/PV is missing, changed, in use or still belongs to a VG"}, {"code": "pv.cleanup-receipt", "source": "Original PV label changed without an exact verified cleanup receipt"}, {"code": "pv.lun-changed", "source": "Original remote LUN is missing or changed"}, {"code": "pv.unverified", "source": "PV label remains, ownership changed or original LUN is not verified unused"}, {"code": "cluster.verification", "source": "Cluster scope changed during result verification"}, {"code": "pv.removed", "source": "Original LUN verified; orphan PV label removed"}, {"code": "vg.removed", "source": "VG removed; unused PV labels retained"}, {"code": "vg.labels-cleaned", "source": "VG removed; separately verified PV cleanup"}, {"code": "inventory.offline", "source": "Offline / temporarily unavailable"}, {"code": "inventory.doctor", "source": "Doctor API unavailable"}, {"code": "inventory.vg", "source": "VG inventory unavailable"}, {"code": "inventory.pv", "source": "PV inventory unavailable"}, {"code": "inventory.preflight", "source": "Preflight failed"}, {"code": "vg.config-reference", "prefix": "Cluster configuration references this VG: ", "source": "Cluster configuration references this VG: {0}", "suffix": ""}, {"code": "lun.config-reference", "prefix": "Cluster configuration references this LUN: ", "source": "Cluster configuration references this LUN: {0}", "suffix": ""}, {"code": "lun.incomplete", "prefix": "Incomplete block inventory: ", "source": "Incomplete block inventory: {0}", "suffix": ""}, {"code": "lun.signature", "prefix": "Existing signature: ", "source": "Existing signature: {0}", "suffix": ""}, {"code": "pv.remote-identity", "prefix": "PV ", "source": "PV {0} is not one uniquely identified remote multipath/NVMe-oF device", "suffix": " is not one uniquely identified remote multipath/NVMe-oF device"}];
    function sourceMessage(entry, args) {
        if (!entry || !Array.isArray(args)) { return null; }
        if (Object.prototype.hasOwnProperty.call(entry, 'prefix')) {
            if (args.length !== 1 || typeof args[0] !== 'string' || !args[0] || args[0].length > 1024 || /[\r\n\x00]/.test(args[0])) { return null; }
            return entry.prefix + args[0] + entry.suffix;
        }
        return args.length === 0 ? entry.source : null;
    }
    function diagnosticDetail(message) {
        if (message.length > 4096) { return null; }
        for (var i = 0; i < diagnostics.length; i++) {
            var entry = diagnostics[i], args = [];
            if (Object.prototype.hasOwnProperty.call(entry, 'prefix')) {
                if (message.indexOf(entry.prefix) !== 0 || (entry.suffix && message.slice(-entry.suffix.length) !== entry.suffix)) { continue; }
                args = [message.slice(entry.prefix.length, entry.suffix ? -entry.suffix.length : message.length)];
            }
            if (sourceMessage(entry, args) === message) { return {message:message, message_code:entry.code, message_args:args}; }
        }
        return null;
    }
    var labels = {archived:'Archived', pass:'Passed', done:'Completed', offline:'Unavailable', unknown:'Unknown', partial:'Partial', cancelled:'Cancelled', cancelling:'Cancelling', starting:'Starting', absent:'Not installed', unconfigured:'Not configured', live:'Live', connecting:'Connecting', resetting:'Resetting', new:'New', deleting:'Deleting', dead:'Dead', optimized:'Optimized', 'non-optimized':'Non-optimized', change:'Changing', inaccessible:'Inaccessible', 'persistent-loss':'Persistent loss', ok:'Healthy', healthy:'Healthy', degraded:'Degraded', warning:'Warning', failed:'Failed', critical:'Critical', error:'Error', info:'Info', queued:'Queued', pending:'Pending', running:'Running', paused:'Paused', stopped:'Stopped', succeeded:'Succeeded', completed:'Completed', blocked:'Blocked', ready:'Ready', missing:'Missing', unsupported:'Unsupported', unavailable:'Unavailable', available:'Available', connected:'Connected', disconnected:'Disconnected', configured:'Configured', 'not configured':'Not configured', disabled:'Disabled', enabled:'Enabled', synchronizing:'Synchronizing', yes:'Yes', no:'No'};
    var api = {
        apiVersion: 2, revision: revision,
        translate: function (message) {
            var language = typeof Proxmox !== 'undefined' ? String(Proxmox.defaultLang || '') : '';
            if (/^ru(?:[-_]|$)/i.test(language) && Object.prototype.hasOwnProperty.call(russian,message)) { return russian[message]; }
            return nativeGettext(message);
        },
        format: function (message, values) {
            values = Array.isArray(values) ? values : [];
            return String(api.translate(message)).replace(/\{(\d+)\}/g, function (token, index) {
                index = Number(index);
                if (!Object.prototype.hasOwnProperty.call(values,index)) { return token; }
                return values[index] === null || values[index] === undefined ? '' : String(values[index]);
            });
        },
        html: function (message, values) {
            return api.format(message,values).replace(/[&<>"']/g, function (character) {
                return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[character];
            });
        },
        diagnostic: function (value) {
            // Exact public display metadata only. Never infer success/eligibility or translate an ID/log.
            var object = value && typeof value === 'object' && !Array.isArray(value);
            var raw = object ? value.message : value;
            if (typeof raw !== 'string') { return raw === null || raw === undefined ? '' : String(raw); }
            var detail = object ? value : diagnosticDetail(raw);
            if (!detail || typeof detail.message_code !== 'string') { return raw; }
            var entry = diagnostics.find(function (row) { return row.code === detail.message_code; });
            if (sourceMessage(entry, detail.message_args) !== raw) { return raw; }
            return api.format(entry.source, detail.message_args);
        },
        diagnosticList: function (messages, details) {
            if (!Array.isArray(messages)) { return ''; }
            return messages.map(function (message, index) {
                var detail = Array.isArray(details) && details.length === messages.length ? details[index] : null;
                return api.diagnostic(detail && detail.message === message ? detail : message);
            }).join('; ');
        },
        state: function (value) {
            var raw = String(value === null || value === undefined ? '' : value);
            var key = raw.toLowerCase();
            return Object.prototype.hasOwnProperty.call(labels,key) ? api.translate(labels[key]) : raw;
        }
    };
    window.PVEToolkitI18n = api;
})();
/* PVE_TOOLKIT I18N GENERATED END */
/* Shared helpers and native Proxmox node-menu integration. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }

    var P = window.PVEToolkitTimeSync = window.PVEToolkitTimeSync || {};
    P.views = P.views || {};

    P.errorText = function (error) {
        return error && error.message ? error.message : String(error || 'Unknown error');
    };

    P.escape = function (value) {
        return Ext.String.htmlEncode(String(value === undefined ? '' : value));
    };

    P.textRenderer = function (value) {
        return P.escape(value === null || value === undefined ? '' : value);
    };

    P.statusBoxHtml = function (kind, html) {
        return '<div class="pvetk-timesync-status-box pvetk-timesync-status-' + P.escape(kind)
            + '">' + html + '</div>';
    };

    P.statusBox = function (kind, text) {
        return P.statusBoxHtml(kind, P.escape(text));
    };

    P.statusBadge = function (kind, text) {
        text = window.PVEToolkitI18n.state(text);
        return '<span class="pvetk-timesync-status-badge pvetk-timesync-status-' + P.escape(kind)
            + '">' + P.escape(text) + '</span>';
    };

    // Grid-friendly state: icon + text (pvetk-state classes from pve-toolkit.css).
    P.stateCell = function (kind, text) {
        text = window.PVEToolkitI18n.state(text);
        return '<span class="pvetk-state pvetk-state-' + P.escape(kind) + '">' + P.escape(text) + '</span>';
    };

    P.boolState = function (value, falseKind) {
        if (value === null || value === undefined) { return P.stateCell('muted', '\u2014'); }
        return P.stateCell(value ? 'success' : (falseKind || 'muted'), value ? 'Yes' : 'No');
    };

    P.boolBadge = function (value, falseKind) {
        return P.statusBadge(value === true ? 'success' : value === false ? (falseKind || 'muted') : 'unknown', pvetkGettext(value === true ? 'Yes' : value === false ? 'No' : 'Unknown'));
    };

    P.stateKind = function (value, healthy, hasError) {
        var text = String(value || '').toLowerCase();
        if (hasError || /failed|failure|error|unavailable|false ticker/.test(text)) {
            return 'error';
        }
        if (!text || /\bunknown\b|not.checked/.test(text)) { return 'unknown'; }
        if (/disabled|not selected/.test(text)) {
            return 'muted';
        }
        // Negative phrases first: "QGA not configured" must not match "configured".
        if (/\bnot\b|unsynchronized|verify source|pending|too variable|limited|stopped|unsupported/.test(text)) {
            return 'warning';
        }
        if (healthy === true || /\bsynchronized\b|\bhealthy\b/.test(text)) {
            return 'success';
        }
        if (/configured/.test(text)) { return 'warning'; }
        if (/inspected/.test(text)) {
            return 'muted';
        }
        return 'info';
    };

    P.message = function (title, message, icon) {
        var box = Ext.Msg.show({
            title: title, msg: message, buttons: Ext.Msg.OK,
            icon: icon || Ext.Msg.INFO
        });
        box.on('beforehide', function () {
            var active = document.activeElement;
            if (active && box.el && box.el.dom && box.el.dom.contains(active)) {
                active.blur();
            }
        }, null, { single: true });
        return box;
    };

    P.errorMessage = function (title, error) {
        return P.message(title, P.escape(P.errorText(error)), Ext.Msg.ERROR);
    };

    P.isNodeUnavailable = function (error) {
        return !!(error && (error.pvetkTimesyncUnavailable
            || error.status === 404 || error.status === 501));
    };

    P.nodeUnavailableHtml = function (node, error) {
        var text = window.PVEToolkitI18n.format('Time Sync is not installed or not available on node {0}.', [String(node || '')]);
        if (error && error.message) { text += ' ' + error.message; }
        return '<div class="pvetk-timesync-page">' + P.statusBox('info', text) + '</div>';
    };

    P.markNodeUnavailable = function (panel, node, error) {
        if (!panel || panel.destroyed) { return false; }
        panel.pvetkTimesyncNodeUnavailable = true;
        if (typeof panel.update === 'function') {
            panel.update(P.nodeUnavailableHtml(node, error));
        }
        return true;
    };

    P.errorPanel = function (message) {
        var html = '<b>' + P.escape(pvetkGettext('Time Sync integration error:')) + '</b> ' + P.escape(message);
        return {
            xtype: 'panel',
            border: false,
            bodyPadding: 0,
            html: '<div class="pvetk-timesync-page">' + P.statusBoxHtml('error', html) + '</div>'
        };
    };

    function registerCard() {
        if (Ext.ClassManager.get('PVEToolkitTimeSync.panel.DynamicCard')) {
            return;
        }
        Ext.define('PVEToolkitTimeSync.panel.DynamicCard', {
            extend: 'Ext.panel.Panel',
            alias: 'widget.pvetkTimesyncDynamicCard',
            layout: 'fit',
            border: false,
            header: false,
            initComponent: function () {
                var me = this;
                var view = P.views[me.pvetkTimesyncViewKey];
                var content;
                try {
                    content = view && view.factory
                        ? view.factory(me.pvetkTimesyncNode)
                        : P.errorPanel(pvetkGettext('Time Sync view is unavailable.'));
                } catch (e) {
                    content = P.errorPanel(P.errorText(e));
                }
                me.items = [content];
                Ext.panel.Panel.prototype.initComponent.call(me);
            }
        });
    }

    function makeCard(node, key, view) {
        registerCard();
        return {
            xtype: 'pvetkTimesyncDynamicCard',
            itemId: view.itemId,
            title: view.text,
            iconCls: view.iconCls,
            header: false,
            pvetkTimesyncNode: node,
            pvetkTimesyncViewKey: key
        };
    }

    P.injectMenu = function (config, order) {
        var store = config && config.store;
        var saved = config && config.savedItems;
        if (!store || !saved || typeof store.getRoot !== 'function') {
            throw new Error('PVE config panel internals unavailable');
        }
        var node = config.pveSelNode && config.pveSelNode.data
            && config.pveSelNode.data.node;
        if (!node) {
            throw new Error('PVE node name unavailable');
        }
        var root = store.getRoot();
        if (root.findChild('id', 'pvetk-timesync-timesync', false)) {
            return;
        }
        var group = Ext.create('Ext.data.TreeModel', {
            id: 'pvetk-timesync-timesync',
            text: pvetkGettext('Time Sync'),
            iconCls: 'fa fa-clock-o',
            leaf: false,
            expanded: true
        });
        root.appendChild(group);
        order.forEach(function (key) {
            var view = P.views[key];
            if (!view || !view.itemId || typeof view.factory !== 'function') {
                return;
            }
            var card = makeCard(node, key, view);
            saved[card.itemId] = card;
            group.appendChild(Ext.create('Ext.data.TreeModel', {
                id: card.itemId,
                text: view.text,
                iconCls: view.iconCls,
                leaf: true
            }));
        });
    };

    P.installMenu = function (order) {
        if (!window.PVE || !PVE.node || !PVE.node.Config
            || !PVE.node.Config.prototype
            || typeof PVE.node.Config.prototype.initComponent !== 'function') {
            throw new Error('PVE.node.Config unavailable');
        }
        var proto = PVE.node.Config.prototype;
        if (proto.pvetkTimesyncMenuPatched) {
            return;
        }
        var original = proto.initComponent;
        proto.initComponent = function () {
            original.apply(this, arguments);
            try {
                P.injectMenu(this, order);
            } catch (e) {
                if (window.console) {
                    console.warn('PTP KVM menu injection failed:', e);
                }
            }
        };
        proto.pvetkTimesyncMenuPatched = true;
    };
})();
/* Time Sync calls to the native PVE node API: /nodes/{node}/toolkit/timesync/... */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var P = window.PVEToolkitTimeSync;

    // True when the answer means "Time Sync is not installed on that node".
    function moduleUnavailable(status, code, message) {
        return code === 'plugin_unavailable' || status === 501 ||
            (status === 404 && /method.*not implemented|plugin.*not installed|not available on node/i.test(message));
    }

    // HTTP success is transport evidence, not confirmation of an API operation.
    function apiError(response, payload, node, invalid) {
        var object = payload && typeof payload === 'object' && !Array.isArray(payload) ? payload : {};
        var detail = object.error && typeof object.error === 'object' ? object.error : {};
        var message = typeof detail.message === 'string' && detail.message ? detail.message :
            (typeof object.error === 'string' && object.error ? object.error :
            (typeof object.message === 'string' && object.message ? object.message :
            (invalid ? pvetkGettext('Invalid server response') : ('HTTP ' + response.status))));
        var error = new Error(message);
        var status = object.status;
        error.status = typeof status === 'number' && status % 1 === 0 && status >= 400 && status <= 599 ? status : response.status;
        error.httpStatus = response.status;
        error.code = typeof detail.code === 'string' ? detail.code : (invalid ? 'invalid_response' : 'api_error');
        error.node = typeof detail.node === 'string' && detail.node ? detail.node : node;
        error.body = payload;
        error.pvetkTimesyncUnavailable = moduleUnavailable(error.status, error.code, message);
        return error;
    }

    function nativeTaskMatches(upid, node, vmid) {
        if (typeof upid !== 'string' || upid.length > 512) { return false; }
        var match = /^UPID:([a-zA-Z0-9](?:[a-zA-Z0-9-]*[a-zA-Z0-9])?):([0-9A-Fa-f]{8}):([0-9A-Fa-f]{8,9}):([0-9A-Fa-f]{8}):pvetoolkittimesync:([^:\s/]*):([^:\s/]+):$/.exec(upid);
        return !!match && match[0] === upid && match[1] === node && match[5] === vmid &&
            [2, 3, 4].every(function (i) { return parseInt(match[i], 16) > 0; });
    }

    function request(method, node, path, body) {
        if (/^\/logs(?:[/?]|$)/.test(path)) {
            return Promise.reject(new Error(pvetkGettext('Use native PVE journal or task logs.')));
        }
        if (/^\/support\/bundle(?:[/?]|$)/.test(path)) {
            return Promise.reject(new Error(pvetkGettext('Support archive admission is held.')));
        }
        var suite = window.PVEToolkit, vm = /^\/vms\/(\d+)\/(configure|disable|inspect)$/.exec(path);
        var action = method === 'POST' && vm ? 'vm.' + vm[2] :
            (method === 'POST' && path === '/host/configure' ? 'host.configure' :
            (method === 'GET' && path === '/vms?inspect=1' ? 'node.inspect' : ''));
        if (action) {
            if (!suite || typeof suite.api !== 'function' || typeof suite.watchTask !== 'function') {
                return Promise.reject(new Error(pvetkGettext('Native Time Sync task unavailable.')));
            }
            return new Promise(function (resolve, reject) {
                var received = false;
                suite.api(node, 'timesync/task', 'POST', {action:action, vmid:vm ? vm[1] : undefined, payload:JSON.stringify(body || {})},
                    function (task) {
                        if (received) { return; }
                        received = true;
                        // An incomplete acceptance response may still represent a started task.
                        // Reject it; never retry POST or fall back to the legacy mutation route.
                        if (!task || typeof task.upid !== 'string' ||
                            !nativeTaskMatches(task.upid, node, vm ? vm[1] : '') ||
                            typeof task.task_id !== 'string' || !/^[0-9a-f]{64}$/.test(task.task_id)) {
                            reject(apiError({status:200}, {error:{message:pvetkGettext('Task acceptance is unverified. Check node Tasks before retrying.')}, data:task}, node, true));
                            return;
                        }
                        try {
                            Promise.resolve(suite.watchTask(node, task.upid, {quiet: /inspect$/.test(action)})).then(function () {
                                return request('GET', node, '/tasks/'+task.task_id+'?upid='+encodeURIComponent(task.upid));
                            }).then(resolve).catch(reject);
                        } catch (e) { reject(e); }
                    }, function (r) {
                        if (received) { return; }
                        received = true;
                        try {
                            var payload = r && r.result && typeof r.result === 'object' ? r.result : {};
                            var error = apiError({status:r && typeof r.status === 'number' ? r.status : 0}, payload, node, false);
                            error.message = suite.apiErrorMessage ? suite.apiErrorMessage(r, pvetkGettext('Time Sync task could not start')) :
                                (typeof payload.message === 'string' && payload.message || r && r.statusText || pvetkGettext('Time Sync task could not start'));
                            reject(error);
                        } catch (e) { reject(e); }
                    });
            });
        }

        if (method !== 'GET') {
            return Promise.reject(new Error(pvetkGettext('Native Time Sync task required.')));
        }
        if (!suite || typeof suite.toolkitRequest !== 'function') {
            return Promise.reject(new Error(pvetkGettext('PVE Toolkit Core is not loaded.')));
        }
        return suite.toolkitRequest(node, 'timesync' + path, 'GET').catch(function (error) {
            error.pvetkTimesyncUnavailable = moduleUnavailable(error.status, error.code, error.message);
            throw error;
        });
    }

    P.api = {
        get: function (node, path) { return request('GET', node, path); },
        post: function (node, path, body) { return request('POST', node, path, body); }
    };
})();
/* Host synchronization and backend capability summary. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var P = window.PVEToolkitTimeSync;

    function versionWarning(data) {
        var pkg = String(data.package_version || data.version || '').split('-')[0];
        var api = String(data.api_version || '');
        var engine = String(data.engine_version || '');
        if (pkg && api && engine && (pkg !== api || pkg !== engine)) {
            return P.statusBoxHtml('error', '<b>Version mismatch:</b> package='
                + P.escape(data.package_version || '') + ', API=' + P.escape(api)
                + ', engine=' + P.escape(engine));
        }
        return '';
    }

    function validPhcs(data) {
        var rows = data.hardware_phcs;
        return Array.isArray(rows) && rows.length <= 4096 &&
            Number.isSafeInteger(data.hardware_phc_count) && data.hardware_phc_count === rows.length &&
            rows.every(item => item && typeof item.device === 'string' && /^\/dev\/ptp[0-9]+$/.test(item.device) &&
                Array.isArray(item.netdevs) && item.netdevs.length <= 256 && item.netdevs.every(v => typeof v === 'string')) &&
            new Set(rows.map(item => item.device)).size === rows.length;
    }

    function phcRows(data) {
        if (!validPhcs(data)) { return '<p>' + P.escape(pvetkGettext('PHC inventory unavailable or inconsistent')) + '</p>'; }
        var items = data.hardware_phcs;
        if (!items.length) { return '<p>' + P.escape(pvetkGettext('No host PHC devices reported')) + '</p>'; }
        return '<table class="proxmox-rrd-grid"><tr><th>Device</th><th>Clock</th>'
            + '<th>PCI</th><th>Network</th></tr>' + items.map(function (item) {
                return '<tr><td>' + P.escape(item.device) + '</td><td>'
                    + P.escape(item.clock_name || '') + '</td><td>'
                    + P.escape(item.pci || '') + '</td><td>'
                    + P.escape(item.netdevs.join(', ')) + '</td></tr>';
            }).join('') + '</table>';
    }

    function render(data) {
        var unknown = pvetkGettext('Unknown');
        var text = value => typeof value === 'string' && value.length ? value : unknown;
        var yesNo = value => value === true ? pvetkGettext('Yes') : value === false ? pvetkGettext('No') : unknown;
        var metrics = [
            ['Chrony active', yesNo(data.chrony_active)],
            ['Host synchronized', yesNo(data.ntp_synchronized)],
            ['Reference', text(data.reference_id)],
            ['Last offset', text(data.last_offset)],
            ['QEMU VMClock device', yesNo(data.vmclock_supported)],
            ['Host PHC devices', validPhcs(data) ? data.hardware_phc_count : unknown]
        ];
        return '<div class="pvetk-timesync-page"><div class="pvt-workspace-header"><div><strong>Time Sync</strong><span>'
            + P.escape(pvetkGettext('Node')) + ': ' + P.escape(data.node) + '</span></div>'
            + '<span class="pvt-workspace-version">' + P.escape(text(data.package_version || data.version)) + '</span></div>'
            + versionWarning(data) + '<div class="pvt-workspace-metrics" style="margin-top:10px">'
            + metrics.map(row => '<div class="pvt-workspace-metric"><span>' + P.escape(pvetkGettext(row[0]))
                + '</span><strong>' + P.escape(row[1]) + '</strong></div>').join('') + '</div>'
            + '<p class="pvt-workspace-freshness">' + P.escape(pvetkGettext('Observed status. Refresh before making changes.')) + '</p>'
            + '<p>API: ' + P.escape(text(data.api_version)) + ' · Engine: ' + P.escape(text(data.engine_version)) + '</p>'
            + '<h3>Host PHC inventory</h3>' + phcRows(data)
            + P.statusBoxHtml('info', '<b>Hardware PHC note:</b> selecting a passed-through PHC assumes it is disciplined by an appropriate PTP setup. Hardware PHC is an explicit choice; automatic selection prefers attached VMClock, then KVM PTP, then NTP.')
            + '<p class="pvetk-timesync-status-muted pvetk-timesync-note-gap">Updated: '
            + P.escape(Ext.Date.format(new Date(), 'H:i:s')) + '</p></div>';
    }

    function factory(node) {
        var generation = 0;
        var panel = Ext.create('Ext.panel.Panel', {
            border: false,
            bodyPadding: 0,
            autoScroll: true,
            tbar: [{text: pvetkGettext('Refresh'), iconCls: 'fa fa-refresh', handler: reload}],
            html: '<div class="pvetk-timesync-page">'
                + P.statusBox('loading', 'Loading Time Sync status...') + '</div>'
        });
        function reload() {
            if (panel.destroyed || panel.pvetkTimesyncNodeUnavailable) { return; }
            var request = ++generation;
            panel.update(P.statusBox('loading', 'Refreshing Time Sync status...'));
            panel.setLoading('Refreshing Time Sync status...');
            P.api.get(node, '/status').then(function (result) {
                if (panel.destroyed || request !== generation) { return; }
                var data = result && result.data;
                if (!data || typeof data !== 'object' || Array.isArray(data) || data.node !== node) { throw Error(pvetkGettext('Invalid server response')); }
                panel.update(render(data));
            }).catch(function (error) {
                if (panel.destroyed || request !== generation) { return; }
                if (P.isNodeUnavailable(error)) {
                    P.markNodeUnavailable(panel, node, error);
                    return;
                }
                if (!panel.destroyed) {
                    panel.update('<div class="pvetk-timesync-page">'
                        + P.statusBox('error', P.errorText(error)) + '</div>');
                }
            }).finally(function () { if (!panel.destroyed && request === generation) { panel.setLoading(false); } });
        }
        panel.on('afterrender', reload);
        return panel;
    }

    P.views.overview = {
        itemId: 'pvetk-timesync-overview',
        text: pvetkGettext('Clock observations'),
        iconCls: 'fa fa-dashboard',
        factory: factory
    };
})();
/* Node-local chrony configuration with fresh native permission observations. */
(function () {
    'use strict';
    function tr(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    function fmt(message, values) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.format(message, values) : tr(message).replace(/\{(\d+)\}/g, function (_, i) { return String(values[i]); }); }
    var P = window.PVEToolkitTimeSync;
    function sourcesOf(value) { return String(value || '').split(/[\s,]+/).map(function (v) { return v.trim(); }).filter(Boolean); }
    function validSources(values) {
        return Array.isArray(values) && values.length <= 16 && new Set(values).size === values.length
            && values.every(value => typeof value === 'string' && /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,252}$/.test(value));
    }
    function statusHtml(data) {
        var health = data.source_health || {}, unknown = tr('Unknown');
        var count = Number.isSafeInteger(health.total) && health.total >= 0 && Number.isSafeInteger(health.usable)
            && health.usable >= 0 && health.usable <= health.total ? health.usable + '/' + health.total : unknown;
        var selected = typeof health.selected === 'string' && health.selected.length ? health.selected : unknown;
        var metrics = [['Selected source', selected], ['Reported usable sources', count],
            ['Chrony active', data.chrony_active === true ? tr('Yes') : data.chrony_active === false ? tr('No') : unknown]];
        return '<div class="pvt-workspace-metrics">' + metrics.map(row => '<div class="pvt-workspace-metric"><span>'
            + P.escape(tr(row[0])) + '</span><strong>' + P.escape(row[1]) + '</strong></div>').join('') + '</div>'
            + '<details><summary>' + P.escape(tr('Clock diagnostics')) + '</summary><b>chronyc tracking</b><pre>'
            + P.escape(typeof data.tracking === 'string' ? data.tracking : unknown) + '</pre><b>chronyc sources</b><pre>'
            + P.escape(typeof data.sources_text === 'string' ? data.sources_text : unknown) + '</pre></details>';
    }
    function factory(node) {
        var panel, state = {generation: 0, busy: false, sampled: null, allowed: false, supported: false, loaded: false, dirty: false, note: ''};
        var sources = Ext.create('Ext.form.field.TextArea', {fieldLabel: tr('Managed NTP sources'), labelWidth: 170, anchor: '100%', height: 100, emptyText: '192.0.2.10\ntime.example.net'});
        var prefer = Ext.create('Ext.form.field.ComboBox', {fieldLabel: tr('Prefer first source'), labelWidth: 170, editable: false, forceSelection: true, queryMode: 'local', store: [['yes', tr('Yes')], ['no', tr('No')]], emptyText: tr('Choose explicitly')});
        var note = Ext.create('Ext.Component', {padding: 8, ariaRole: 'status', ariaAttributes: {'aria-live': 'polite', 'aria-atomic': 'true'}});
        var status = Ext.create('Ext.panel.Panel', {border: false, bodyPadding: 8, html: ''});
        var apply = Ext.create('Ext.button.Button', {text: tr('Apply and restart chrony'), iconCls: 'fa fa-save', disabled: true, handler: applyConfig});
        var refresh = Ext.create('Ext.button.Button', {text: tr('Refresh'), iconCls: 'fa fa-refresh', handler: reload});
        panel = Ext.create('Ext.panel.Panel', {border: false, bodyPadding: 10, layout: 'anchor', scrollable: true,
            tbar: {enableOverflow: true, items: [refresh, apply]}, items: [note,
                {xtype: 'component', padding: '0 0 10 0', html: P.escape(tr('Configure only the Toolkit-managed chrony sources. Existing Proxmox sources are retained. Applying changes restarts chrony.'))}, sources, prefer, status]});
        panel.hostClock = {state: state, sources: sources, prefer: prefer, note: note, status: status, apply: apply, refresh: refresh, reload: reload, update: update};
        function live(generation) { return !panel.destroyed && generation === state.generation; }
        function fresh() { return state.sampled !== null && performance.now() - state.sampled < 15000; }
        function canApply() { return !state.busy && state.allowed && state.supported && state.loaded && fresh() && validSources(sourcesOf(sources.getValue()))
                && ['yes', 'no'].indexOf(prefer.getValue()) >= 0; }
        function update() {
            if (panel.destroyed) { return; }
            apply.setDisabled(!canApply()); refresh.setDisabled(state.busy);
            sources.setDisabled(state.busy || !state.allowed || !state.supported); prefer.setDisabled(state.busy || !state.allowed || !state.supported);
            var reason = state.note;
            if (!state.busy && state.loaded && !fresh()) { reason = tr('Host clock observation is stale. Refresh before applying changes.'); }
            note.update(P.escape(tr('Node') + ': ' + node + ' · ' + reason));
        }
        function busy(value) { state.busy = value; panel.setLoading(value ? tr('Checking host clock and permissions...') : false); update(); }
        function reload() {
            if (panel.destroyed || state.busy) { return; }
            var generation = ++state.generation, config = null, permission = null, failed = false, settled = false, configAt = null, permissionAt = null;
            state.sampled = null; state.allowed = false; state.supported = false; state.loaded = false;
            status.update(''); state.note = tr('Checking host clock and permissions...'); busy(true);
            function complete() {
                if (!live(generation) || settled || !config || !permission) { return; }
                settled = true; state.allowed = permission.privileges['Sys.Modify'] === true;
                state.supported = config.dropin_supported === true; state.loaded = true; state.sampled = Math.min(configAt, permissionAt);
                if (!state.dirty) { sources.suspendEvents(); sources.setValue(config.managed_sources.join('\n')); sources.resumeEvents(); prefer.suspendEvents(); prefer.setValue(null); prefer.resumeEvents(); }
                status.update(statusHtml(config));
                state.note = !state.supported ? tr('Chrony confdir is unavailable. Enable it before applying managed sources.')
                    : !state.allowed ? tr('Applying sources requires Sys.Modify on this node.') : tr('Host clock and node permissions checked.');
                busy(false);
            }
            function unavailable(error) {
                if (!live(generation) || failed || settled) { return; }
                failed = true; settled = true; state.sampled = null; state.allowed = false; state.loaded = false;
                state.note = tr('Host clock or node permissions unavailable. Refresh to retry.') + ' ' + String(error && error.message || error || '');
                busy(false);
            }
            var suite = window.PVEToolkit;
            if (!suite || !suite.api || !/^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$/.test(node) || node === 'localhost') { unavailable(tr('Choose an explicit node.')); return; }
            var permissionDone = false;
            suite.api(node, 'node-capabilities', 'GET', {}, function (data) {
                if (!live(generation) || settled || permissionDone) { return; } permissionDone = true;
                if (!data || data.node !== node || data.schema !== 1 || data.scope !== 'selected-node' || data.read_only !== true || data.execution_rechecks_permissions !== true || !data.privileges || data.privileges['Sys.Audit'] !== true || typeof data.privileges['Sys.Modify'] !== 'boolean') { unavailable(tr('Invalid node permission observation.')); return; }
                permission = data; permissionAt = performance.now(); complete();
            }, function (error) { if (!permissionDone) { permissionDone = true; unavailable(suite.apiErrorMessage ? suite.apiErrorMessage(error, tr('Permission check failed')) : error); } }, 20000);
            P.api.get(node, '/host').then(function (result) {
                if (!live(generation) || settled) { return; }
                var data = result && result.data;
                if (!data || data.node !== node || !validSources(data.managed_sources) || typeof data.dropin_supported !== 'boolean') { unavailable(tr('Invalid host clock response.')); return; }
                config = data; configAt = performance.now(); complete();
            }).catch(unavailable);
        }
        function applyConfig() {
            if (!canApply()) { update(); return; }
            var generation = state.generation, values = {sources: sourcesOf(sources.getValue()), prefer_first: prefer.getValue() === 'yes'}, serialized = JSON.stringify(values);
            Ext.Msg.confirm(tr('Apply host time sources'), P.escape(fmt('Restart chrony on node {0} and apply sources: {1}; prefer first: {2}?', [node, values.sources.join(', ') || tr('None'), values.prefer_first ? tr('Yes') : tr('No')])), function (answer) {
                if (answer !== 'yes' || !live(generation) || !canApply() || JSON.stringify({sources: sourcesOf(sources.getValue()), prefer_first: prefer.getValue() === 'yes'}) !== serialized) { update(); return; }
                state.sampled = null; state.allowed = false; state.loaded = false; state.note = tr('Applying host time sources...'); busy(true);
                P.api.post(node, '/host/configure', values).then(function () {
                    if (!live(generation)) { return; }
                    state.dirty = false; state.busy = false; panel.setLoading(false); reload();
                }).catch(function (error) {
                    if (!live(generation)) { return; }
                    status.update(''); state.note = tr('Apply result is unverified. Refresh and review the host before applying again.') + ' ' + String(error && error.message || error || ''); busy(false);
                });
            });
        }
        sources.on('change', function () { state.dirty = true; update(); }); prefer.on('change', function () { state.dirty = true; update(); });
        panel.on('afterrender', function () { reload(); panel.hostClockTimer = Ext.TaskManager.start({run: update, interval: 1000}); });
        panel.on('beforedestroy', function () { state.generation += 1; if (panel.hostClockTimer) { Ext.TaskManager.stop(panel.hostClockTimer); } });
        update(); return panel;
    }
    P.views.host = {itemId: 'pvetk-timesync-host', text: tr('Host Clock'), iconCls: 'fa fa-server', factory: factory};
})();
/* Multi-backend Linux VM time synchronization management. */
(function () {
    'use strict';
    function pvetkGettext(message) { return window.PVEToolkitI18n ? window.PVEToolkitI18n.translate(message) : gettext(message); }
    var P = window.PVEToolkitTimeSync;

    function available(value) { return value === true || value === 1 || value === '1' ? true : value === false || value === 0 || value === '0' ? false : null; }

    function migrationText(mode) {
        if (mode === 'vmclock' || mode === 'ntp') { return pvetkGettext('Yes'); }
        if (mode === 'kvm') { return pvetkGettext('Limited'); }
        if (mode === 'hardware') { return pvetkGettext('Device dependent'); }
        return '-';
    }

    function phcHtml(items) {
        if (!items || !items.length) {
            return '<span class="pvetk-timesync-status-muted">' + P.escape(pvetkGettext('None')) + '</span>';
        }
        return items.map(function (item) {
            var kind = pvetkGettext(item.virtual === true ? 'virtual' : item.virtual === false ? 'hardware' : 'Unknown');
            return P.escape(item.device) + ' — ' + P.escape(item.clock_name)
                + ' (' + kind + (item.netdev ? ', ' + P.escape(item.netdev) : '') + ')';
        }).join('<br>');
    }

    function managedState(data) {
        var state = data.chrony_managed_source_state || '';
        return P.statusBadge(P.stateKind(state, data.sync_healthy, false), pvetkGettext(state || 'Unknown'));
    }

    function inspectHtml(data) {
        var runtime = data.time_state || 'Unknown';
        var service = [data.chrony_service_state, data.chrony_service_result]
            .filter(Boolean).join(' / ');
        return '<div class="pvetk-timesync-scroll-detail"><table class="pvetk-timesync-detail-table">'
            + '<tr><td><b>' + P.escape(pvetkGettext('VM')) + '</b></td><td>' + P.escape(data.vmid) + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('OS')) + '</b></td><td>' + P.escape(data.os || '') + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Kernel')) + '</b></td><td>' + P.escape(data.kernel || '') + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('VMClock host support')) + '</b></td><td>' + P.boolBadge(data.vmclock_host_supported) + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('VMClock attached')) + '</b></td><td>' + P.boolBadge(data.vmclock_configured) + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('ptp_vmclock module')) + '</b></td><td>' + P.boolBadge(available(data.ptp_vmclock_available)) + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('ptp_kvm module')) + '</b></td><td>' + P.boolBadge(available(data.ptp_kvm_available)) + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Recommended')) + '</b></td><td>' + P.escape(data.recommended_mode || '') + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Selected')) + '</b></td><td>' + P.escape(data.selected_mode || '') + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Chrony active')) + '</b></td><td>' + P.boolBadge(data.chrony_active, 'warning') + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Chrony selected source')) + '</b></td><td>' + P.escape(data.chrony_selected_source || '') + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Managed PHC state')) + '</b></td><td>' + managedState(data) + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Managed PHC details')) + '</b></td><td>' + P.escape(data.chrony_managed_source_details || '') + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Managed PHC device')) + '</b></td><td>' + P.escape(data.managed_phc_device || '') + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Chrony service')) + '</b></td><td>' + P.escape(service) + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Last offset')) + '</b></td><td>' + P.escape(data.chrony_last_offset || '') + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Leap status')) + '</b></td><td>' + P.escape(data.chrony_leap_status || '') + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Runtime state')) + '</b></td><td>'
            + P.statusBadge(P.stateKind(runtime, data.sync_healthy, false), pvetkGettext(runtime)) + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Migration')) + '</b></td><td>' + P.escape(migrationText(data.selected_mode)) + '</td></tr>'
            + '<tr><td><b>' + P.escape(pvetkGettext('Guest PHCs')) + '</b></td><td>' + phcHtml(data.guest_phcs || []) + '</td></tr>'
            + '</table></div>';
    }

    function makeStore() {
        return Ext.create('Ext.data.Store', {
            fields: ['vmid', 'name', 'status', 'ostype', 'linux', 'agent_configured',
                'vmclock_host_supported', 'vmclock_configured', 'host_config_allowed', 'kernel', 'recommended_mode',
                'selected_mode', 'time_state', 'inspection_error', 'inspection_duration_ms',
                'hardware_guest_phcs', 'guest_phcs', 'chrony_installed', 'chrony_active',
                'chrony_selected_source', 'chrony_managed_source_state',
                'chrony_managed_source_details', 'managed_phc_device', 'chrony_service_state',
                'chrony_service_result', 'chrony_exec_main_status', 'chrony_last_offset',
                'chrony_leap_status', 'sync_healthy', 'settle_attempts', 'settle_complete'],
            sorters: [{property: 'vmid', direction: 'ASC'}],
            data: []
        });
    }

    function hardwareReason(record, phcs, values) {
        if (values.mode !== 'hardware') { return ''; }
        if (!phcs.length) {
            return pvetkGettext('Hardware PHC is unavailable because no hardware PHC is visible in the guest.');
        }
        if (!values.phc_device || !phcs.some(item => item && item.device === values.phc_device)) { return pvetkGettext('Select a hardware PHC before applying this mode.'); }
        return '';
    }

    function configureReason(record, phcs, values) {
        if (['auto', 'vmclock', 'kvm', 'hardware', 'ntp'].indexOf(values.mode) < 0) { return pvetkGettext('Select a valid time source.'); }
        if (record.get('host_config_allowed') !== true && (
            values.mode === 'vmclock' && !record.get('vmclock_configured') ||
            ['kvm', 'hardware', 'ntp'].indexOf(values.mode) >= 0 && record.get('vmclock_configured'))) {
            return pvetkGettext('Changing VMClock attachment requires node Sys.Modify. Auto preserves the current attachment.');
        }
        var reason = hardwareReason(record, phcs, values);
        if (reason) { return reason; }
        if (values.mode === 'vmclock' && record.get('status') === 'running'
            && !record.get('vmclock_configured')) {
            return pvetkGettext('Apply is unavailable because the VM must be powered off before VMClock is attached.');
        }
        if (record.get('status') !== 'running' && values.mode !== 'vmclock') {
            return pvetkGettext('Apply is unavailable because the VM must be running for this guest time source.');
        }
        return '';
    }

    function configureWindow(record, applyFn) {
        var hwStore = Ext.create('Ext.data.Store', { fields: ['device', 'label'], data: [] });
        var phcs = record.get('hardware_guest_phcs') || [];
        hwStore.loadData(phcs.map(function (item) {
            var suffix = [item.clock_name, item.netdev, item.pci].filter(Boolean).join(' / ');
            return { device: item.device, label: item.device + (suffix ? ' — ' + suffix : '') };
        }));
        var currentMode = record.get('selected_mode') || 'auto';
        var mode = Ext.create('Ext.form.field.ComboBox', {
            name: 'mode', fieldLabel: pvetkGettext('Time source'), editable: false, queryMode: 'local',
            store: [['auto', pvetkGettext('Auto')], ['vmclock', 'VMClock'], ['kvm', 'KVM PTP'],
                ['hardware', pvetkGettext('Hardware PHC')], ['ntp', pvetkGettext('NTP only')]], value: currentMode
        });
        var phc = Ext.create('Ext.form.field.ComboBox', {
            name: 'phc_device', fieldLabel: pvetkGettext('Hardware PHC'), queryMode: 'local',
            displayField: 'label', valueField: 'device', store: hwStore, forceSelection: true,
            emptyText: pvetkGettext(phcs.length ? 'Select guest hardware PHC' : 'No guest hardware PHC detected'),
            editable: false, disabled: currentMode !== 'hardware',
            value: currentMode === 'hardware' ? (record.get('managed_phc_device') || '') : ''
        });
        var reason = Ext.create('Ext.Component', { margin: '8 0 0 0', html: '' });
        var form = Ext.create('Ext.form.Panel', {
            bodyPadding: 12,
            border: false,
            items: [mode, phc, { xtype: 'checkbox', name: 'install_chrony',
                fieldLabel: pvetkGettext('Install chrony'), checked: true },
            { xtype: 'component', cls: 'pvetk-timesync-help-block', margin: '8 0 0 0', html:
                P.statusBoxHtml('info', '<p>' + P.escape(pvetkGettext('Auto uses attached VMClock, otherwise KVM PTP, otherwise NTP.'))
                    + '</p><p>' + P.escape(pvetkGettext('To attach VMClock, power off the VM first. Start the VM and apply again for guest setup.'))
                    + '</p><p>' + P.escape(pvetkGettext('Hardware PHC must already be exposed to the guest through PCI or SR-IOV passthrough.'))
                    + '</p><p>' + P.escape(pvetkGettext('Guest-only changes use VM permissions. Changing VMClock attachment also requires node Sys.Modify.')) + '</p>') }, reason]
        });
        var applyButton = Ext.create('Ext.button.Button', {
            text: pvetkGettext('Apply'), iconCls: 'fa fa-save', handler: function () {
                var values = form.getForm().getValues();
                if (configureReason(record, phcs, values)) { return; }
                applyFn(win, values);
            }
        });
        var win = Ext.create('Ext.window.Window', {
            title: pvetkGettext('Configure VM Time Sync') + ' — ' + String(record.get('vmid')),
            modal: true,
            width: 610,
            layout: 'fit',
            items: [form],
            buttons: [applyButton, { text: pvetkGettext('Cancel'), handler: function () { win.close(); } }]
        });

        function refreshValidation() {
            var text = configureReason(record, phcs, form.getForm().getValues());
            applyButton.setDisabled(!!text);
            reason.update(text ? P.statusBox('warning', text) : '');
        }

        mode.on('change', function (field, value) {
            phc.setDisabled(value !== 'hardware');
            if (value !== 'hardware') { phc.reset(); }
            refreshValidation();
        });
        phc.on('change', refreshValidation);
        win.on('show', refreshValidation);
        win.show();
    }

    function factory(node) {
        var store = makeStore();
        var state = {generation: 0, busy: false, loaded: false, sampled: null, note: ''};
        var summary = Ext.create('Ext.Component', {padding: 8, ariaRole: 'status', ariaAttributes: {'aria-live': 'polite', 'aria-atomic': 'true'}});
        var grid = Ext.create('Ext.grid.Panel', {
            store: store,
            flex: 1,
            border: false,
            columns: [
                { text: pvetkGettext('VMID'), dataIndex: 'vmid', width: 70, renderer: P.textRenderer },
                { text: pvetkGettext('Name'), dataIndex: 'name', flex: 1, minWidth: 140, renderer: P.textRenderer },
                { text: pvetkGettext('Status'), dataIndex: 'status', width: 95, renderer: function (value) {
                    return P.stateCell(value === 'running' ? 'running' : value === 'stopped' ? 'stopped' : 'unknown', value || 'unknown');
                } },
                { text: pvetkGettext('State'), dataIndex: 'time_state', width: 240,
                    renderer: function (value, meta, record) {
                        var error = record.get('inspection_error');
                        if (error) { meta.tdAttr = 'data-qtip="' + Ext.String.htmlEncode(P.escape(error)) + '"'; }
                        return P.statusBadge(P.stateKind(value, record.get('sync_healthy'), !!error), pvetkGettext(value || 'Unknown'));
                    } },
                { text: pvetkGettext('Selected'), dataIndex: 'selected_mode', width: 85, renderer: P.textRenderer },
                { text: pvetkGettext('Recommended'), dataIndex: 'recommended_mode', width: 105, renderer: P.textRenderer },
                { text: pvetkGettext('QGA'), dataIndex: 'agent_configured', width: 70,
                    renderer: function (value) { return P.boolState(value, 'warning'); } },
                { text: pvetkGettext('Chrony'), dataIndex: 'chrony_active', width: 80,
                    renderer: function (value) { return P.boolState(value, 'warning'); } },
                { text: pvetkGettext('Source'), dataIndex: 'chrony_selected_source', width: 90, renderer: P.textRenderer },
                { text: pvetkGettext('Offset'), dataIndex: 'chrony_last_offset', width: 150, renderer: P.textRenderer },
                { text: 'OS', dataIndex: 'ostype', width: 75, renderer: P.textRenderer },
                { hidden: true, text: pvetkGettext('Kernel'), dataIndex: 'kernel', width: 155, renderer: P.textRenderer }
            ],
            tbar: {enableOverflow: true, items: [
                { text: pvetkGettext('Refresh inventory'), iconCls: 'fa fa-refresh', handler: reload }, '-',
                { text: pvetkGettext('Inspect'), iconCls: 'fa fa-search', handler: inspectSelected },
                { text: pvetkGettext('Configure'), iconCls: 'fa fa-clock-o', handler: configureSelected },
                { text: pvetkGettext('Disable managed source'), iconCls: 'fa fa-times', handler: disableSelected }, '-',
                { text: pvetkGettext('Inspect visible guests'), iconCls: 'fa fa-search', handler: inspectAll }
            ]}
        });
        var panel = Ext.create('Ext.panel.Panel', {border: false, layout: {type: 'vbox', align: 'stretch'}, items: [summary, grid]});
        var toolbar = grid.getDockedItems('toolbar[dock="top"]')[0];
        var buttons = toolbar.items.items.filter(function (item) { return item.isButton; });
        var refreshButton = buttons[0], inspectButton = buttons[1], configureButton = buttons[2], disableButton = buttons[3], inspectAllButton = buttons[4];
        panel.vmTimeSync = {state: state, grid: grid, note: summary, reload: reload, update: update,
            inspect: inspectSelected, configure: configureSelected, disable: disableSelected};
        function live(generation) { return !panel.destroyed && generation === state.generation; }
        function fresh() { return state.loaded && state.sampled !== null && performance.now() - state.sampled < 15000; }
        function selected() { return grid.getSelectionModel().getSelection()[0] || null; }
        function update() {
            if (panel.destroyed) { return; }
            var record = selected(), enabled = !!record && fresh() && !state.busy && ['running', 'stopped', 'paused'].indexOf(record.get('status')) >= 0;
            refreshButton.setDisabled(state.busy); inspectAllButton.setDisabled(state.busy);
            inspectButton.setDisabled(!enabled || record.get('status') !== 'running');
            configureButton.setDisabled(true);
            disableButton.setDisabled(true);
            summary.update(P.escape(pvetkGettext('Node') + ': ' + node + ' · ' + (state.loaded && !fresh()
                ? pvetkGettext('VM observation is stale. Refresh before changing configuration.') : state.note)));
        }
        function busy(value, message) {
            state.busy = value;
            if (!panel.destroyed) { panel.setLoading(value ? pvetkGettext(message || 'Checking VM state and permissions...') : false); update(); }
        }
        function invalidate(message) { state.loaded = false; state.sampled = null; state.note = pvetkGettext(message); update(); }
        function reload() { loadInventory(false); }
        function inspectAll() { loadInventory(true); }
        function loadInventory(inspect) {
            if (panel.destroyed || state.busy) { return; }
            var generation = ++state.generation;
            store.removeAll(); invalidate('Checking VM state and permissions...');
            busy(true, inspect ? 'Inspecting visible guests...' : 'Loading VM inventory...');
            P.api.get(node, inspect ? '/vms?inspect=1' : '/vms').then(function (result) {
                if (!live(generation)) { return; }
                var rows = result && result.data, ids = {};
                if (!Array.isArray(rows) || rows.length > 4096 || rows.some(function (row) {
                    if (!row || !Number.isInteger(row.vmid) || row.vmid < 100 || ids[row.vmid]
                        || ['running', 'stopped', 'paused', 'unknown'].indexOf(row.status) < 0) { return true; }
                    ids[row.vmid] = true; return false;
                })) { throw new Error(pvetkGettext('Invalid server response')); }
                if (!inspect) { rows = rows.map(row => Object.assign({}, row, {chrony_active:null, sync_healthy:null, time_state:'Not inspected'})); }
                store.loadData(rows); state.loaded = true; state.sampled = performance.now();
                state.note = pvetkGettext(inspect ? 'Guest observations reported. Action permissions are checked before execution.'
                    : 'Host inventory only. Inspect visible guests explicitly for runtime time synchronization details.');
            }).catch(function (error) {
                if (!live(generation)) { return; }
                store.removeAll(); invalidate('VM inventory unavailable. Refresh to retry.');
                P.errorMessage('Time Sync', error);
            }).finally(function () { if (live(generation)) { busy(false); } });
        }
        function snapshot(record) {
            return JSON.stringify(['vmid', 'status', 'linux', 'agent_configured', 'vmclock_configured', 'vmclock_host_supported']
                .map(function (key) { return record.get(key); }));
        }
        function readiness(record, action, generation) {
            return P.api.get(node, '/vms/' + record.get('vmid') + '/readiness').then(function (result) {
                if (!live(generation) || !fresh() || record.destroyed || store.indexOf(record) < 0) { throw new Error(pvetkGettext('VM observation is stale. Refresh before changing configuration.')); }
                var data = result && result.data;
                if (!data || data.schema !== 1 || data.node !== node || data.vmid !== record.get('vmid')
                    || data.read_only !== true || data.execution_rechecks_permissions !== true || !data.actions
                    || ['inspect', 'configure', 'disable', 'host_config'].some(function (key) { return typeof data.actions[key] !== 'boolean'; })
                    || !data.vm || data.vm.vmid !== data.vmid
                    || ['linux', 'agent_configured', 'vmclock_configured', 'vmclock_host_supported'].some(function (key) { return typeof data.vm[key] !== 'boolean'; })
                    || ['running', 'stopped', 'paused'].indexOf(data.vm.status) < 0) { throw new Error(pvetkGettext('Invalid server response')); }
                if (data.actions[action] !== true) { throw new Error(pvetkGettext('The required node or VM privileges are unavailable.')); }
                if (!data.qga || ['ready', 'unavailable', 'not-running', 'not-configured', 'not-checked'].indexOf(data.qga.state) < 0
                    || typeof data.qga.ready !== 'boolean' || typeof data.qga.checked !== 'boolean' || typeof data.qga.reason !== 'string'
                    || data.qga.ready !== (data.qga.state === 'ready') || data.qga.checked !== (['ready', 'unavailable'].indexOf(data.qga.state) >= 0)) {
                    throw new Error(pvetkGettext('Invalid server response'));
                }
                if (data.vm.status === 'running' && data.qga.ready !== true) {
                    throw new Error(pvetkGettext('QEMU Guest Agent is unavailable. Check VM Options and the guest agent service.') + ' ' + data.qga.reason);
                }

                record.set('host_config_allowed', data.actions.host_config);
                var before = snapshot(record);
                ['status', 'linux', 'agent_configured', 'vmclock_configured', 'vmclock_host_supported'].forEach(function (key) { record.set(key, data.vm[key]); });
                if (before !== snapshot(record)) { throw new Error(pvetkGettext('VM state changed. Refresh and reopen the action.')); }
                return data;
            });
        }
        function updateRecord(record, data) {
            if (record.destroyed || store.indexOf(record) < 0) { return; }
            Object.keys(data || {}).forEach(function (key) { if (key !== 'vmid') { record.set(key, data[key]); } });
        }
        function failure(error, generation, started) {
            if (!live(generation)) { return; }
            invalidate(started ? 'VM action result is unverified. Refresh and review Tasks before retrying.'
                : 'VM state or permissions changed. Refresh before retrying.');
            P.errorMessage('Time Sync', error);
        }
        function begin(action) {
            var record = selected();
            if (!record || !fresh() || state.busy || panel.destroyed) { update(); return null; }
            if (action === 'inspect' && record.get('status') !== 'running' || action === 'configure' && record.get('linux') !== true) { return null; }
            busy(true); return {record: record, generation: state.generation};
        }
        function inspectSelected() {
            var context = begin('inspect'); if (!context) { return; }
            var record = context.record, generation = context.generation, started = false;
            readiness(record, 'inspect', generation).then(function () {
                started = true; invalidate('Inspecting VM...');
                return P.api.post(node, '/vms/' + record.get('vmid') + '/inspect', {});
            }).then(function (result) {
                if (!live(generation)) { return; }
                updateRecord(record, result.data);
                P.message(pvetkGettext('VM Time Sync status') + ' · ' + node + ' · VM ' + record.get('vmid'), inspectHtml(result.data || {}), Ext.Msg.INFO);
                state.note = pvetkGettext('Refresh VM inventory before the next action.');
            }).catch(function (error) { failure(error, generation, started); })
                .finally(function () { if (live(generation)) { busy(false); } });
        }
        function configureSelected() {
            var context = begin('configure'); if (!context) { return; }
            var record = context.record, generation = context.generation;
            readiness(record, 'configure', generation).then(function () {
                if (!live(generation)) { return; }
                configureWindow(record, function (win, values) {
                    if (!live(generation) || state.busy || !fresh()) { update(); win.close(); return; }
                    var started = false; busy(true); win.setLoading(pvetkGettext('Checking VM state and permissions...'));
                    readiness(record, 'configure', generation).then(function () {
                        if (!live(generation) || win.destroyed) { return; }
                        var reason = configureReason(record, record.get('hardware_guest_phcs') || [], values);
                        if (reason) { throw new Error(reason); }
                        started = true; invalidate('Applying VM time source...');
                        return P.api.post(node, '/vms/' + record.get('vmid') + '/configure', {
                            mode: values.mode || 'auto', phc_device: values.phc_device || '',
                            install_chrony: values.install_chrony === 'on' || values.install_chrony === true
                        });
                    }).then(function (result) {
                        if (!started || !live(generation)) { return; }
                        updateRecord(record, result.data); if (!win.destroyed) { win.close(); }
                        state.note = pvetkGettext('Refresh VM inventory before the next action.');
                        P.message('Time Sync', result.data && result.data.message ? P.escape(result.data.message) : inspectHtml(result.data || {}), Ext.Msg.INFO);
                    }).catch(function (error) { failure(error, generation, started); })
                        .finally(function () { if (!win.destroyed) { win.setLoading(false); } if (live(generation)) { busy(false); } });
                });
            }).catch(function (error) { failure(error, generation, false); })
                .finally(function () { if (live(generation)) { busy(false); } });
        }
        function disableSelected() {
            var context = begin('disable'); if (!context) { return; }
            var record = context.record, generation = context.generation;
            readiness(record, 'disable', generation).then(function () {
                if (!live(generation)) { return; }
                busy(false);
                Ext.Msg.confirm(pvetkGettext('Disable managed time source'), P.escape(pvetkGettext('Node') + ': ' + node + ' · VM ' + record.get('vmid') + '. '
                    + pvetkGettext('Remove only configuration managed by this plugin?')), function (answer) {
                    if (answer !== 'yes' || !live(generation) || state.busy || !fresh()) { update(); return; }
                    var started = false; busy(true);
                    readiness(record, 'disable', generation).then(function () {
                        started = true; invalidate('Removing managed VM time source...');
                        return P.api.post(node, '/vms/' + record.get('vmid') + '/disable', {});
                    }).then(function () { if (live(generation)) { state.note = pvetkGettext('Refresh VM inventory before the next action.'); } })
                        .catch(function (error) { failure(error, generation, started); })
                        .finally(function () { if (live(generation)) { busy(false); } });
                });
            }).catch(function (error) { failure(error, generation, false); })
                .finally(function () { if (live(generation)) { busy(false); } });
        }
        grid.getSelectionModel().on('selectionchange', update);
        panel.on('afterrender', function () { reload(); panel.vmTimeSyncTimer = Ext.TaskManager.start({run: update, interval: 1000}); });
        panel.on('activate', function () { if (!state.loaded) { reload(); } });
        panel.on('beforedestroy', function () { state.generation += 1; if (panel.vmTimeSyncTimer) { Ext.TaskManager.stop(panel.vmTimeSyncTimer); } });
        update(); return panel;
    }
    P.inspectHtml = inspectHtml;
    P.views.vms = {itemId: 'pvetk-timesync-vms', text: pvetkGettext('VM Time Sync'), iconCls: 'fa fa-desktop', factory: factory};
})();
/* Log observations are centralized in native PVE Diagnostics. */
(function () {
    'use strict';
    var P = window.PVEToolkitTimeSync;
    P.views.logs = {
        itemId: 'pvetk-timesync-logs', text: gettext('Log observations'),
        iconCls: 'fa fa-file-text-o', factory: function () {
            return {xtype: 'panel', border: false, bodyPadding: 12,
                html: Ext.String.htmlEncode(gettext('Use Diagnostics for service journals and native PVE Tasks for operation logs.'))};
        }
    };
})();

