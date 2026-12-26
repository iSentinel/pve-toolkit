"""Check the UPS module against what a serial APC driver really reports.

The sample below is the output of upsc for the NUT driver apcsmart
2.8.1, taken on 2026-12-26 from the driver talking to a pretend
Smart-UPS 1400 on a pseudo terminal. The serial number and the port are
made up. No UPS, driver or port is needed to run these tests.
"""

import unittest

from tools.ups_runtime import ups_inventory as inventory
from tools.ups_runtime import ups_observation as ups

# A USB to serial cable usually appears under a link such as this one.
PORT = (b"/dev/serial/by-id/usb-Silicon_Labs_CP2102_USB_to_UART_"
        b"Bridge_Controller_0001-if00-port0")
SAMPLE = b"""battery.charge: 100.0
battery.date: 07/12/08
battery.runtime: 3360
battery.voltage: 27.60
device.mfr: APC
device.model: Smart-UPS 1400
device.serial: EXAMPLE000001
device.type: ups
driver.name: apcsmart
driver.parameter.pollinterval: 1
driver.parameter.port: %s
driver.parameter.synchronous: auto
driver.version: 2.8.1
driver.version.internal: 3.32
input.frequency: 50.00
input.quality: FF
input.transfer.reason: simulated power failure or UPS test
input.voltage: 231.4
input.voltage.maximum: 232.7
input.voltage.minimum: 230.1
output.voltage: 231.4
ups.firmware: 70.11.I
ups.id: UPS_IDEN
ups.load: 019.2
ups.mfr: APC
ups.mfr.date: 09/21/99
ups.model: Smart-UPS 1400
ups.serial: EXAMPLE000001
ups.status: OL
ups.temperature: 038.5
ups.test.result: NO
""" % PORT


def with_status(status: bytes) -> bytes:
    """Return the sample with another status line."""
    return SAMPLE.replace(b"ups.status: OL", b"ups.status: " + status)


class SerialDriverTests(unittest.TestCase):
    """The module must read, identify and map a serial APC device."""

    def test_values(self) -> None:
        """All five stored values are read, also with leading zeros."""
        row = ups.snapshot(SAMPLE)
        self.assertEqual(row["mode"], "online")
        self.assertEqual(row["charge_percent"], 100.0)
        self.assertEqual(row["runtime_seconds"], 3360.0)
        self.assertEqual(row["load_percent"], 19.2)
        self.assertEqual(row["input_volts"], 231.4)
        self.assertEqual(row["output_volts"], 231.4)

    def test_states(self) -> None:
        """This driver sends OB without DISCHRG and marks calibration."""
        self.assertEqual(ups.snapshot(with_status(b"OB"))["mode"], "battery")
        self.assertTrue(ups.snapshot(with_status(b"OB LB"))["low_battery"])
        self.assertTrue(ups.snapshot(with_status(b"OB CAL"))["calibrating"])
        for status in (b"OL RB", b"OL BOOST", b"OL TRIM", b"OL OVER"):
            self.assertEqual(ups.snapshot(with_status(status))["mode"],
                             "online")

    def test_identity(self) -> None:
        """Old and new field names carry the same maker, model and serial."""
        found = ups.identity(SAMPLE)
        self.assertEqual(found, ["APC", "Smart-UPS 1400", "EXAMPLE000001"])
        stored = ups.owner_fingerprint(found, False)
        self.assertNotIn("EXAMPLE", stored)
        ups.check_identity(SAMPLE, stored)
        other = SAMPLE.replace(b"EXAMPLE000001", b"EXAMPLE000002")
        with self.assertRaises(ups.DeviceChanged):
            ups.check_identity(other, stored)

    def test_no_serial(self) -> None:
        """A unit that gives no serial number needs an explicit choice."""
        lines = [line for line in SAMPLE.splitlines()
                 if b".serial:" not in line]
        found = ups.identity(b"\n".join(lines))
        self.assertEqual(found, ["APC", "Smart-UPS 1400", ""])
        with self.assertRaises(ValueError):
            ups.owner_fingerprint(found, False)
        stored = ups.owner_fingerprint(found, True)
        self.assertTrue(stored.startswith("unverified:"))

    def test_port(self) -> None:
        """The link of a USB to serial cable is accepted as a port."""
        driver, port = inventory.binding(SAMPLE)
        self.assertEqual(driver, "apcsmart")
        self.assertEqual(port, ("path", PORT.decode()))


if __name__ == "__main__":
    unittest.main()
