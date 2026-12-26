"""core/turtle/hwcheck.py (Windows plan W2): GPU records -> engine build -> class -> verdict, and the tester's report.
Runs on every OS. The registry records below are BUILT from the documented layout of the display class keys
(DriverDesc, MatchingDeviceId, DriverVersion, HardwareInformation.qwMemorySize); they are not recordings of real
machines. Real records replace them as testers send `organism machine report --json` (plan section 7)."""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(KIT / "core" / "turtle"), str(KIT / "tests" / "runtime")]
import hwcheck as H  # noqa: E402

GB = 2**30


def rec(desc, ven, dev="0000", mem=None, ver="32.0.15.6094", memsize=None):
    r = {"DriverDesc": desc, "MatchingDeviceId": f"PCI\\VEN_{ven}&DEV_{dev}", "DriverVersion": ver,
         "DriverDate": "11-12-2026"}
    if mem is not None:
        r["HardwareInformation.qwMemorySize"] = mem
    if memsize is not None:
        r["HardwareInformation.MemorySize"] = memsize
    return r


def machine(gpus, ram_mb=32768, avx2=True, arch="AMD64", vulkan=True):
    return {"os": {"system": "windows", "version": "10.0.26100", "release": "11", "vulkan_loader": vulkan},
            "cpu": {"name": "x", "avx2": avx2, "avx512f": False, "arch": arch.lower()}, "cpus": 16,
            "ram_mb": ram_mb, "ram_free_mb": ram_mb // 2, "disk_free_mb": 200000, "gpus": H.parse_display_keys(gpus)}


# as measured on windows-latest (run 51928016320): no PCI vendor id, no memory size
HYPERV = {"DriverDesc": "Microsoft Hyper-V Video", "MatchingDeviceId": "VMBUS\\{da0a7802-e377-4aac-8e77-0558eb1073f8}",
          "DriverVersion": "10.0.26100.1150", "DriverDate": "6-21-2006"}
BASIC = rec("Microsoft Basic Display Adapter", "1414", ver="10.0.26100.1")


class Parse(unittest.TestCase):
    def test_vendors_memory_and_basic(self):
        g = H.parse_display_keys([rec("NVIDIA GeForce RTX 4060 Ti", "10DE", mem=16 * GB), HYPERV,
                                  rec("AMD Radeon RX 7600", "1002", memsize=(8 * GB).to_bytes(8, "little")),
                                  rec("Intel(R) UHD Graphics", "8086", mem=128 * 2**20)])
        self.assertEqual([x["vendor"] for x in g], ["nvidia", "microsoft", "amd", "intel"])
        self.assertEqual(g[0]["vram_mb"], 16384)
        self.assertEqual(g[2]["vram_mb"], 8192)                 # REG_BINARY MemorySize read as little-endian
        self.assertFalse(g[1]["compute"])                        # a virtual display adapter computes nothing
        self.assertTrue(g[3]["integrated"])
        self.assertFalse(g[0]["integrated"])

    def test_nvidia_driver_number(self):
        self.assertEqual(H.nvidia_driver("32.0.15.6094"), "560.94")
        self.assertEqual(H.nvidia_driver("31.0.15.3623"), "536.23")
        self.assertEqual(H.nvidia_driver("31.0.15.5161"), "551.61")
        self.assertEqual(H.nvidia_driver("32.0.16.12"), "600.12")          # Windows drops leading zeros
        self.assertIsNone(H.nvidia_driver(None))
        self.assertIsNone(H.nvidia_driver("garbage"))


class Verdicts(unittest.TestCase):
    def v(self, *a, **k):
        return H.verdict(machine(*a, **k))

    def test_design_median_not_yet_tested(self):
        v = self.v([rec("NVIDIA GeForce RTX 4060 Ti", "10DE", mem=16 * GB), BASIC])
        self.assertEqual((v["engine"], v["class"], v["verdict"]), ("cuda", "gpu-16", "not_yet_tested"))
        self.assertIn("not yet been measured", v["say"])
        self.assertNotIn("supported", v["say"].lower())

    def test_old_nvidia_driver_fix_first(self):
        v = self.v([rec("NVIDIA GeForce RTX 3060", "10DE", mem=12 * GB, ver="31.0.15.3623")])
        self.assertEqual(v["verdict"], "fix_first")
        self.assertIn("536.23", v["say"])
        self.assertIn("nvidia.com/drivers", v["say"])
        self.assertIn("not quietly", v["say"])

    def test_amd_vulkan_and_missing_loader(self):
        g = [rec("AMD Radeon RX 7600", "1002", mem=8 * GB)]
        self.assertEqual(self.v(g)["class"], "amd-other")
        self.assertEqual(self.v(g)["engine"], "vulkan")
        v = self.v(g, vulkan=False)
        self.assertEqual(v["verdict"], "fix_first")
        self.assertIn("Vulkan", v["say"])

    def test_amd_16gb_is_design_median_row(self):
        self.assertEqual(self.v([rec("AMD Radeon RX 7800 XT", "1002", mem=16 * GB)])["class"], "gpu-16")

    def test_ci_runner_shape(self):
        v = self.v([HYPERV], ram_mb=16378)               # windows-latest: Hyper-V video, 16 GB, AVX2
        self.assertEqual((v["engine"], v["class"], v["verdict"]), ("cpu", "cpu-16", "not_yet_tested"))

    def test_integrated_only_is_cpu(self):
        v = self.v([rec("Intel(R) UHD Graphics", "8086", mem=128 * 2**20)], ram_mb=8192)
        self.assertEqual((v["engine"], v["class"]), ("cpu", "cpu-low"))

    def test_too_little_memory_is_poor_fact(self):
        v = self.v([BASIC], ram_mb=4096)
        self.assertEqual(v["verdict"], "poor")
        self.assertIn("4 GB", v["say"])

    def test_no_avx2_is_a_warning_not_a_verdict(self):
        v = self.v([BASIC], avx2=False)                  # unmeasured: no "poor" verdict, a stated warning
        self.assertEqual(v["verdict"], "not_yet_tested")
        self.assertIn("lacks AVX2", v["say"])

    def test_20gb_card_label(self):
        v = self.v([rec("AMD Radeon RX 7900 XT", "1002", mem=20 * GB)])
        self.assertEqual(v["class"], "gpu-20")
        self.assertEqual(self.v([rec("NVIDIA GeForce RTX 4090", "10DE", mem=24 * GB)])["class"], "gpu-24plus")

    def test_apu_is_not_a_graphics_card(self):
        apu = rec("AMD Radeon(TM) 780M", "1002", mem=16 * GB)
        self.assertTrue(H.parse_display_keys([apu])[0]["integrated"])
        self.assertEqual(self.v([apu])["engine"], "cpu")
        laptop = self.v([rec("AMD Radeon(TM) Graphics", "1002", mem=8 * GB),
                         rec("NVIDIA GeForce RTX 4050 Laptop GPU", "10DE", mem=6 * GB)])
        self.assertEqual((laptop["engine"], laptop["class"]), ("cuda", "nvidia-small"))
        self.assertFalse(H.parse_display_keys([rec("AMD Radeon RX 7600", "1002", mem=8 * GB)])[0]["integrated"])

    def test_missing_vendor_driver_fix_first(self):
        miss = H.parse_pci_display([{"id": "VEN_10DE&DEV_2803&SUBSYS_00000000", "DeviceDesc": "@oem.inf;NVIDIA GeForce RTX 4060 Ti",
                                     "Service": "BasicDisplay", "Driver": "{x}\\0001"},
                                    {"id": "VEN_10DE&DEV_2804", "DeviceDesc": "ok", "Service": "nvlddmkm",
                                     "Driver": "{x}\\0002"}])
        self.assertEqual([m["name"] for m in miss], ["NVIDIA GeForce RTX 4060 Ti"])
        p = machine([BASIC])
        p["gpus"] += miss
        v = H.verdict(p)
        self.assertEqual(v["verdict"], "fix_first")
        self.assertIn("no NVIDIA driver is installed", v["say"])

    def test_unreadable_nvidia_version_is_said(self):
        v = self.v([rec("NVIDIA GeForce RTX 4060 Ti", "10DE", mem=16 * GB, ver="weird")])
        self.assertEqual(v["verdict"], "not_yet_tested")
        self.assertIn("could not be read", v["say"])

    def test_arm(self):
        self.assertEqual(self.v([BASIC], arch="ARM64")["class"], "win-arm64")

    def test_measured_row_is_used(self):
        t = H.tiers()
        for c in t["classes"]:
            if c["id"] == "gpu-16":
                c["measured"] = {"verdict": "works_well", "say": "measured", "machine": "tester PC 1",
                                 "speed": {"gen_tps": 1}, "success": 0.9}
        v = H.verdict(machine([rec("NVIDIA GeForce RTX 4060 Ti", "10DE", mem=16 * GB)]), t)
        self.assertEqual((v["verdict"], v["measured_on"]), ("works_well", "tester PC 1"))

    def test_shipped_table_has_no_measurement_yet(self):
        # honesty gate: a row may only carry a verdict together with the machine it was measured on
        for c in H.tiers()["classes"]:
            m = c.get("measured")
            if m is not None:
                self.assertTrue(m.get("machine") and m.get("verdict") and m.get("speed"), c["id"])


class Report(unittest.TestCase):
    def test_real_probe_report_has_nothing_personal(self):
        r = H.report()
        txt = json.dumps(r)
        for secret in {os.environ.get("USERNAME"), os.environ.get("USER"), os.environ.get("COMPUTERNAME"),
                       __import__("platform").node(), str(Path.home())} - {None, ""}:
            self.assertNotIn(secret, txt)
        self.assertIn(r["result"]["verdict"], ("works_well", "works_slowly", "poor", "not_yet_tested", "fix_first"))
        self.assertTrue(H.words(r))

    def test_cli(self):
        import subprocess
        import organism_cmd
        out = subprocess.run(organism_cmd.organism(KIT) + ["machine", "report", "--json"], capture_output=True, text=True,
                             timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout)["report"], "coherent-turtle-machine/1")


if __name__ == "__main__":
    unittest.main()
