"""Check the reader of the disk health history with made-up files of smartd.

Nothing is asked from a real disk: the files are written into a temporary
folder, and the list of connected disks is replaced by a made-up one.
"""

import json
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

CORE = Path(__file__).resolve().parents[1] / "source/pve9/pve-toolkit-core"
sys.path.insert(0, str(CORE / "usr/share/pve-toolkit"))

import disk_health  # noqa: E402

HALF_HOUR = 1800
NVME = "Example_SSD_1TB-S6Z1NJ0W.nvme"
SATA = "EXAMPLE_HDD_4TB-WD_WCC7K0.ata"
SAS = "EXAMPLE-ST4000NM-ZC1A.scsi"


def stamp(moment: float) -> str:
    """Write a time the way smartd does, in local time."""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(moment))


def nvme_line(moment: float, **values: int) -> str:
    """One line of smartd 7.5 for an NVMe disk."""
    fields = {"critical-warning": 0, "temperature": 40, "available-spare": 100,
              "available-spare-threshold": 10, "percentage-used": 3,
              "data-units-written": 1000, "power-on-hours": 500,
              "unsafe-shutdowns": 1, "media-errors": 0, **values}
    return stamp(moment) + ";" + "".join(
        f"\t{name.replace('_', '-')};{value};" for name, value in fields.items())


def sata_line(moment: float, moved: int = 0, waiting: int = 0) -> str:
    """One line of smartd for a SATA disk: number;value;raw."""
    # Attribute 194 keeps the lowest and highest temperature in the upper bytes.
    temperature = (47 << 32) | (20 << 16) | 31
    return (f"{stamp(moment)};\t1;200;0;\t5;200;{moved};"
            f"\t194;120;{temperature};\t197;200;{waiting};")


class DiskHealthTests(unittest.TestCase):
    """Read made-up files and compare the answers."""

    def setUp(self) -> None:
        """Create an empty folder for the files of smartd."""
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.now = time.time()

    def write(self, disk_id: str, lines: list[str]) -> None:
        """Write the file of one disk."""
        path = self.folder / f"attrlog.{disk_id}.csv"
        path.write_text("".join(line + "\n" for line in lines))

    def listing(self, connected: list[dict] | None = (), days: int = 30) -> dict:
        """Run "list" with a made-up list of connected disks."""
        disks = None if connected is None else list(connected)
        with mock.patch.object(disk_health, "local_disks", return_value=disks), \
                mock.patch.object(disk_health, "run", return_value="none"):
            return disk_health.list_disks(self.folder, days)

    def problems(self, answer: dict, disk_id: str) -> list[str]:
        """Return the codes of the problems of one disk."""
        disk = next(row for row in answer["disks"] if row["id"] == disk_id)
        return [problem["code"] for problem in disk["problems"]]

    def test_a_healthy_nvme_disk_has_values_and_no_problem(self) -> None:
        """The last reading is shown, with the change inside the period."""
        self.write(NVME, [nvme_line(self.now - HALF_HOUR * (10 - i),
                                    temperature=40 + i, data_units_written=1000 + i)
                          for i in range(10)])
        connected = [{"device": "nvme0n1", "model": "Example SSD 1TB", "serial": "S6Z1NJ0W"}]
        disk = self.listing(connected)["disks"][0]
        self.assertEqual(disk["devices"], ["nvme0n1"])
        self.assertEqual(disk["model"], "Example SSD 1TB")
        self.assertEqual(disk["latest"]["temperature"], 49)
        self.assertEqual(disk["temperature_max"], 49)
        self.assertEqual(disk["latest"]["wear_used"], 3)
        self.assertEqual(disk["change"]["written_bytes"], 9 * 512000)
        self.assertEqual(disk["problems"], [])

    def test_problems_of_an_nvme_disk(self) -> None:
        """A warning flag, a low spare area, wear and new errors are named."""
        self.write(NVME, [nvme_line(self.now - 3600),
                          nvme_line(self.now - 60, critical_warning=4, available_spare=5,
                                    percentage_used=95, media_errors=2)])
        answer = self.listing([{"device": "nvme0n1", "model": "", "serial": "S6Z1NJ0W"}])
        self.assertEqual(self.problems(answer, NVME),
                         ["critical_warning", "spare_low", "wear_high", "errors_grew"])

    def test_sata_values_and_old_errors(self) -> None:
        """Wear is not in a SATA file, so it is absent and not zero."""
        self.write(SATA, [sata_line(self.now - 3600, moved=2),
                          sata_line(self.now - 60, moved=2, waiting=1)])
        answer = self.listing([{"device": "sda", "model": "", "serial": "WD-WCC7K0"}])
        disk = answer["disks"][0]
        self.assertEqual(disk["latest"], {"reallocated": 2, "pending": 1, "temperature": 31})
        self.assertNotIn("wear_used", disk["latest"])
        self.assertEqual(disk["devices"], ["sda"])
        self.assertEqual(self.problems(answer, SATA), ["pending", "errors_old"])

    def test_sas_errors_are_added_up(self) -> None:
        """The three error counters of a SAS disk give one number."""
        line = (f"{stamp(self.now - 60)};\tread-total-unc-errors;1;"
                "\twrite-total-unc-errors;2;\tverify-total-unc-errors;0;"
                "\tnon-medium-errors;7;\ttemperature;35;")
        self.write(SAS, [line])
        disk = self.listing()["disks"][0]
        self.assertEqual(disk["latest"], {"temperature": 35, "non_medium_errors": 7,
                                          "media_errors": 3})
        self.assertEqual((disk["model"], disk["serial"]), ("EXAMPLE ST4000NM", "ZC1A"))

    def test_a_counter_that_goes_down_is_reported(self) -> None:
        """A replaced disk with the same name starts its counters again."""
        self.write(NVME, [nvme_line(self.now - 3600, power_on_hours=900),
                          nvme_line(self.now - 60, power_on_hours=2)])
        answer = self.listing(None)
        self.assertEqual([row["metric"] for row in answer["disks"][0]["resets"]],
                         ["power_on_hours"])
        self.assertIn("counter_reset", self.problems(answer, NVME))

    def test_missing_and_old_readings_are_not_healthy(self) -> None:
        """A removed disk, a silent disk and a disk without a file are named."""
        self.write(NVME, [nvme_line(self.now - 3 * 3600)])
        self.write(SATA, [sata_line(self.now - 3 * 3600)])
        answer = self.listing([{"device": "sda", "model": "", "serial": "WD-WCC7K0"},
                               {"device": "sdb", "model": "Other", "serial": "X1"}])
        self.assertEqual(self.problems(answer, NVME), ["not_connected"])
        self.assertEqual(self.problems(answer, SATA), ["no_recent_reading"])
        self.assertEqual([row["device"] for row in answer["without_history"]], ["sdb"])

    def test_an_unknown_list_of_disks_is_not_healthy(self) -> None:
        """Without lsblk no disk is called removed, and none is called good."""
        self.write(NVME, [nvme_line(self.now - 60)])
        answer = self.listing(None)
        self.assertFalse(answer["connected_known"])
        self.assertIsNone(answer["disks"][0]["present"])
        self.assertEqual(self.problems(answer, NVME), ["connection_unknown"])

    def test_a_fresh_line_without_values_does_not_hide_a_problem(self) -> None:
        """An old critical reading stays, and the damaged end is named."""
        connected = [{"device": "nvme0n1", "model": "", "serial": "S6Z1NJ0W"}]
        for broken in (stamp(self.now - 60) + ";", stamp(self.now - 60) + ";\tunknown-name;1;",
                       stamp(self.now - 60) + ";\ttemperature;nan;",
                       stamp(self.now - 60) + ";\ttemperature;inf;"):
            with self.subTest(line=broken):
                self.write(NVME, [nvme_line(self.now - 3600, critical_warning=1), broken])
                answer = self.listing(connected)
                self.assertEqual(self.problems(answer, NVME),
                                 ["critical_warning", "latest_damaged"])
                json.loads(json.dumps(answer, allow_nan=False))
        # A healthy disk with a damaged end is Unknown, not OK.
        self.write(NVME, [nvme_line(self.now - 3600), stamp(self.now - 60) + ";"])
        self.assertEqual(self.problems(self.listing(connected), NVME), ["latest_damaged"])
        # A damaged line in the middle does not stay a problem.
        self.write(NVME, [nvme_line(self.now - 3600), "broken", nvme_line(self.now - 60)])
        answer = self.listing(connected)
        self.assertEqual(self.problems(answer, NVME), [])
        self.assertEqual(answer["disks"][0]["damaged_lines"], 1)

    def test_a_last_reading_with_fewer_values_is_unknown(self) -> None:
        """A line with the temperature only says nothing about the errors."""
        self.write(NVME, [nvme_line(self.now - 3600),
                          stamp(self.now - 60) + ";\ttemperature;40;"])
        answer = self.listing([{"device": "nvme0n1", "model": "", "serial": "S6Z1NJ0W"}])
        self.assertEqual(self.problems(answer, NVME), ["values_missing"])
        self.assertIn("critical_warning", answer["disks"][0]["lost_values"])

    def test_a_file_with_damaged_lines_only_is_counted(self) -> None:
        """Such a file does not vanish from the answer without a trace."""
        self.write(NVME, ["broken", stamp(self.now - 60) + ";"])
        answer = self.listing()
        self.assertEqual((answer["disks"], answer["unreadable"]), ([], 1))

    def test_new_transfer_errors_give_a_warning(self) -> None:
        """Cable errors of SATA and transfer errors of SAS are not ignored."""
        def crc(moment: float, count: int) -> str:
            return f"{stamp(moment)};\t5;200;0;\t199;200;{count};"

        def sas(moment: float, count: int) -> str:
            return f"{stamp(moment)};\tnon-medium-errors;{count};"

        self.write(SATA, [crc(self.now - 3600, 1), crc(self.now - 60, 4)])
        self.write(SAS, [sas(self.now - 3600, 2), sas(self.now - 60, 3)])
        answer = self.listing(None)
        for disk_id in (SATA, SAS):
            self.assertIn("link_errors_grew", self.problems(answer, disk_id))
        # Old transfer errors without new ones are only named.
        self.write(SATA, [crc(self.now - 3600, 4), crc(self.now - 60, 4)])
        self.assertEqual(self.problems(self.listing(None), SATA),
                         ["errors_old", "connection_unknown"])

    def test_a_cut_file_is_not_healthy(self) -> None:
        """A period that was not read completely gives Unknown."""
        self.write(NVME, [nvme_line(self.now - HALF_HOUR * (400 - i)) for i in range(400)])
        with mock.patch.object(disk_health, "LIST_BYTES", 4096):
            answer = self.listing([{"device": "nvme0n1", "model": "", "serial": "S6Z1NJ0W"}])
        self.assertEqual(self.problems(answer, NVME), ["file_cut"])

    def test_the_period_and_damaged_lines(self) -> None:
        """Older readings are left out; a broken line is counted, not used."""
        self.write(NVME, [nvme_line(self.now - 40 * 86400, media_errors=0),
                          "not a line of smartd", "2026-01-01 00:00:00;\tx;y;",
                          nvme_line(self.now - 60, media_errors=5)])
        disk = self.listing()["disks"][0]
        self.assertEqual((disk["samples"], disk["damaged_lines"]), (1, 2))
        self.assertEqual(disk["change"]["media_errors"], 0)
        self.assertEqual(self.listing(days=60)["disks"][0]["change"]["media_errors"], 5)

    def test_a_large_file_is_read_from_its_end(self) -> None:
        """The cut is reported when it removed readings of the period."""
        lines = [nvme_line(self.now - HALF_HOUR * (400 - i)) for i in range(400)]
        self.write(NVME, lines)
        path = self.folder / f"attrlog.{NVME}.csv"
        data = disk_health.read_samples(path, "nvme", 0, 4096)
        self.assertTrue(data["truncated"])
        self.assertLess(len(data["samples"]), 400)
        self.assertEqual(data["samples"][-1]["time"], int(self.now - HALF_HOUR))
        self.assertEqual(data["damaged"], 0)
        recent = disk_health.read_samples(path, "nvme", self.now - 3 * HALF_HOUR - 5, 4096)
        self.assertFalse(recent["truncated"])

    def test_history_is_thinned_out(self) -> None:
        """A chart gets at most 300 readings, and the newest one is kept."""
        self.write(NVME, [nvme_line(self.now - HALF_HOUR * (1000 - i), temperature=i % 50)
                          for i in range(1000)])
        answer = disk_health.disk_history(self.folder, NVME, 30)
        self.assertEqual(answer["samples"], 1000)
        self.assertLessEqual(len(answer["points"]), disk_health.MAX_POINTS)
        self.assertEqual(answer["points"][-1]["time"], int(self.now - HALF_HOUR))

    def test_only_listed_disks_and_plain_files_are_read(self) -> None:
        """A name outside the folder and a link are refused."""
        secret = self.folder / "secret"
        secret.write_text(nvme_line(self.now - 60) + "\n")
        (self.folder / f"attrlog.{NVME}.csv").symlink_to(secret)
        answer = self.listing()
        self.assertEqual((answer["disks"], answer["unreadable"]), ([], 1))
        with self.assertRaises(OSError):
            disk_health.disk_history(self.folder, NVME, 30)
        with self.assertRaises(ValueError):
            disk_health.disk_history(self.folder, SATA, 30)
        for name in ("../secret.ata", "a/b.nvme", "x.txt", ""):
            with self.assertRaises(SystemExit):
                disk_health.main(["readings", "--disk", name])

    def test_the_command_prints_json_and_its_exit_status(self) -> None:
        """Exit status 0 with an answer, 1 with the reason of a failure."""
        with mock.patch("builtins.print") as printed:
            self.assertEqual(disk_health.main(
                ["--log-dir", str(self.folder), "readings", "--disk", NVME]), 1)
        self.assertEqual(json.loads(printed.call_args[0][0]),
                         {"ok": False, "error": "No history for this disk"})


if __name__ == "__main__":
    unittest.main()
