# Local NUT driver test

This optional check uses Debian 13 amd64 NUT 2.8.1 and a private temporary
directory. Run it as an ordinary user on a development machine with
loopback sockets available. It does not install packages or contact a UPS.
Use a trusted extracted Debian tree containing nut-server, nut-client
and libupsclient6t64. Point the prefix at its usr directory. The tool runs
binaries from that tree, so never use an unverified prefix.

From the repository root in the Python development environment, run

```sh
python3 -B -m tools.ups_nut_lab --help
python3 -B -m tools.ups_nut_lab --prefix /path/to/root/usr --dry-run
python3 -B -m tools.ups_nut_lab --prefix /path/to/root/usr
```

Optionally add `--capture sample.dev` for an online baseline. Only normalized
measurements and status flags are copied into the dummy driver input.
The default baseline is synthetic. No hardware commands are used.

The tool starts dummy-ups and upsd on a temporary loopback port, reads
with upsc, pauses its own driver, waits for stale data and resumes it.
A temporary SQLite history records the results. Missing readings during
startup and the forced pause are expected. Read the final JSON and exit
code. PASS and 0 require a missing stale sample, communication recovery
and matching readings. FAIL and 1 indicate test failure. Invalid arguments
exit 2. The lab removes the temporary history when it exits.

## Observations on 2026-12-15

The public [NUT Smart-UPS 1500 data](https://networkupstools.org/ddl/APC/Smart-UPS_1500.html)
included a [commented device sample](https://networkupstools.org/ddl/APC/raw/APC__Smart-UPS_1500__apcsmart__2.2.1__01.dev)
with SHA-256
`fa4bea7c7bf72843923217b46e11d4bff130cd376024712cd3f8fff7c8f5d0ba`.
The full file parsed offline. The lab replayed the normalized fields.

The client initially returned WAIT with exit 0. With MAXAGE set to six
seconds the server continued returning the previous OL for several polls
after the pause. It then returned an error with Data stale. The next
successful reading after resuming the driver was OL. The observation
does not establish a physical outage, runtime or actual device freshness.
The intended 1400INET hardware remains untested.

## Serial APC driver, observed on 2026-12-26

The planned UPS is an APC Smart-UPS 1400INET on a USB to serial cable
(CP2102 chip, APC wiring 940-0024C). Linux shows such a cable as
`/dev/ttyUSB0`, and NUT reads the UPS with the driver `apcsmart`, not
with the USB driver. The driver expects the wiring 940-0024C by default,
so no `cable` setting is needed.

The driver `apcsmart` of NUT 2.8.1 was started on a pseudo terminal that
answered like a third generation Smart-UPS 1400. Its `upsc` output was
given to the UPS module. The output is kept, with a made-up serial
number, in `tests/test_ups_serial_driver.py`.

| Checked | Result |
| --- | --- |
| Charge, runtime, load, input and output voltage | Read. Runtime arrives in seconds, load with a leading zero. |
| Mains, battery, low battery, replace battery, boost, calibration, overload | Mode and flags are right. The driver sends `OB` without `DISCHRG`. |
| Maker, model and serial number | All three present, the same under the `device.` and `ups.` names. Enrollment works without `--allow-unverified`. |
| Silent serial line | The server answers "Data stale" and the module records `driver_stale`. |
| Port under `/dev/serial/by-id` | Accepted by the port check. |

The driver also reports battery voltage, temperature and mains
frequency. The module does not store them.

Not established: whether the real unit gives a serial number (very old
firmware does not; such a unit needs `--allow-unverified`), and how the
real cable behaves. Many CP2102 cables carry the same serial number
`0001`, so two such cables on one node get the same name under
`/dev/serial/by-id`; use `/dev/serial/by-path` then.

The module does not configure NUT. A minimal `ups.conf` entry for this
UPS, to adapt by hand:

```ini
[apc1400]
    driver = apcsmart
    port = /dev/serial/by-id/usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0
```

## Virtual serial link

Run from the same repository and extracted NUT prefix as the dummy test.

```sh
python3 -B -m tools.ups_serial_lab --prefix /path/to/root/usr --dry-run
python3 -B -m tools.ups_serial_lab --prefix /path/to/root/usr
```

This test creates both ends of a private Linux pseudoterminal. It accepts
no device argument. The generic nutdrv_qx driver queries synthetic Q1
status, identification and rating data. A local upsd and upsc use a
temporary loopback port. Only the temporary driver's own file descriptors
are checked against the virtual terminal inode.

The responder stops answering without suspending the driver. A passing
run requires an unavailable reading marked driver_stale, continued
driver ownership of the virtual port and communication recovery with
the expected readings. The observed run returned 16 polls. Counts can
vary. This exercises a silent connection, not USB removal, another
driver contending for a real port, an electrical outage or the actual
1400INET protocol. No real device was opened.

## Serial history through the native GET handler

Use the trusted extracted Perl dependencies described in
[the integration review](INTEGRATION.md) and the NUT tree above.

```sh
python3 -B -m tools.ups_serial_lab --prefix /path/to/root/usr \
    --pve-perl /path/to/extracted/usr/share/perl5
```

After the driver recovers, the test copies its closed SQLite file into
an isolated fixture directory. It runs the 24 route checks plus four
assertions for missing stale samples, the recovery event, recovered
voltage and recovered load. The fixture substitutes the node identity,
RPC caller and permissions. It never connects to a real PVE service.

## Collector and driver replacement

Both NUT labs use one explicit initial history observation. Every later
poll goes through the package collector. The test redirects the history
directory and local client to temporary resources. It polls faster than
the proposed service and never starts a systemd unit.

To test a driver exit after the silent-link exercise, run

```sh
python3 -B -m tools.ups_serial_lab --prefix /path/to/root/usr \
    --pve-perl /path/to/extracted/usr/share/perl5 --reconnect
```

The lab reserves a second private terminal before releasing the first.
It stops its first driver and responder, keeps upsd running and waits for
upsc to report a disconnected driver. Only then does it start a new
driver on the second terminal. It checks the replacement descriptor and
the communication recovery event. The two additional GET checks verify
that disconnected samples have no readings and both recoveries are visible.
The test performs the replacement explicitly. It does not establish
automatic reconnection after a physical unplug.

The recorded run on 2026-12-15 produced 22 samples and passed 30 GET
checks. The dummy driver replay produced 20 samples and kept the simulator
classification. Both runs returned online after communication recovered.
The number of startup and stale polls can vary between runs.

## Timer and service isolation

Use an ordinary account on Debian 13 amd64. This test needs a trusted
local Linux kernel, QEMU system emulation, cpio, ldd, systemd 257, libbpf,
libkmod, Python 3.13 and the system Loguru package. Use a new private
console file. The lab refuses to replace an existing file.

```sh
python3 -B -m tools.ups_systemd_lab --help
python3 -B -m tools.ups_systemd_lab --kernel "$KERNEL" --console "$OUT/guest.log" --dry-run
python3 -B -m tools.ups_systemd_lab --kernel "$KERNEL" --console "$OUT/guest.log"
```

The lab builds a temporary boot image using system libraries and unmodified
UPS templates, collector and CLI. Python bytecode is compiled in the image
to keep emulation overhead within the original service timeout. QEMU uses
software emulation, no disk, no shared directories and no network adapter.
No package is installed. The guest starts one timer for a synthetic device.
Only the guest contains the substitute upsc client.

The first poll reports a disconnected driver. The next poll must occur
after the configured interval and restore data. Both attempts must have
no effective capabilities, no new privileges, private devices, umask 0077
and a read-only system tree. The result includes guest monotonic timestamps.
Exit 0 and PASS indicate both samples and the restrictions were observed.
Exit 1 indicates failure. Inspect the private guest console for details.
This test does not exercise network filtering, real NUT or a running PVE
node. The separate virtual serial lab exercises NUT.

## Native PVE 9.3 checks without a running node

Use an ordinary account and trusted Debian packages. Extract pve-manager,
libpve-common-perl, libpve-access-control and their Perl dependencies into
one temporary directory. Keep the original usr/share layout. The tests
load executable Perl code from this directory. Run from the repository
root in the Python development environment.

```sh
export PVE_UPS_TEST_PERL=/path/to/extracted/usr/share/perl5
test -r "$PVE_UPS_TEST_PERL/PVE/API2/Nodes.pm" &&
test -r "$PVE_UPS_TEST_PERL/../pve-manager/index.html.tpl" &&
python3 -B -m unittest -v tests.test_ups_integration tests.test_ups_api
```

Check that both test_native and test_native_acl report OK. Without the
environment variable they are skipped. The first test patches disposable
copies of Nodes.pm and the template, then runs tests/ups_registration.pl
in a temporary package tree with and without UPS. The second runs
tests/ups_acl.pl with synthetic users and tokens. These tests do not
exercise a real login, package upgrade or physical UPS.
