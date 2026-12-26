"""W4b gate: Turtle's model engine and OpenCode on Windows, the real programs (plan WINDOWS_PORT_PLAN.md, W4).

  - engines.lock pins a llama.cpp build per Windows engine choice (cpu / vulkan / cuda + NVIDIA's runtime), all from
    the release the Mac/Linux engines use; opencode.lock pins OpenCode for Windows (npm integrity)
  - the machine check picks the build (the runner has no graphics card -> cpu); each build has its own folder
  - `organism model start` on a fresh organism: llama.cpp installed from the pinned zip (sha256 checked), started
    through the organism command (no bash, no exec), and a REAL completion succeeds (check_ready); the engine is
    recognised as Turtle's own by the program Windows says it runs; `organism model stop` ends it
  - OpenCode (fetched by tests/windows/fetch_tools.py --opencode, sha512 checked) runs and reports the pinned version

Needs (set by .github/workflows/windows.yml): W4_DATA = a data folder whose models/ already holds the catalog's
qwen3.5-4b (fetched with `organism model get`, sha256 checked; cached between runs). Without it the engine test fails
with that message: a gate never passes by skipping on CI (W4_ALLOW_SKIP=1 only for a person running it by hand).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "lib"))
import launch  # noqa: E402

MODEL = "qwen3.5-4b"
CTX = 8192


def lock_rows(name: str) -> dict:
    rows = {}
    for ln in (KIT / "lib" / "install" / name).read_text(encoding="utf-8").splitlines():
        p = ln.split()
        if p and not p[0].startswith("#") and p[0] != "version" and len(p) >= 3:
            rows[(p[0], p[1])] = p[2:]
    return rows


class Locks(unittest.TestCase):
    def test_llama_builds_pinned(self):
        rows = lock_rows("engines.lock")
        ver = next(ln.split()[2] for ln in (KIT / "lib/install/engines.lock").read_text().splitlines()
                   if ln.startswith("version llama.cpp "))
        for b, part in (("cpu", "win-cpu-x64"), ("vulkan", "win-vulkan-x64"), ("cuda", "win-cuda-12.4-x64")):
            sha, url = rows[("llama.cpp", f"windows-x64-{b}")]
            self.assertRegex(sha, r"^[0-9a-f]{64}$")
            self.assertEqual(url, f"https://github.com/ggml-org/llama.cpp/releases/download/{ver}/"
                                  f"llama-{ver}-bin-{part}.zip")
        sha, url = rows[("llama.cpp-runtime", "windows-x64-cuda")]
        self.assertRegex(sha, r"^[0-9a-f]{64}$")
        self.assertEqual(url, f"https://github.com/ggml-org/llama.cpp/releases/download/{ver}/"
                              "cudart-llama-bin-win-cuda-12.4-x64.zip")

    def test_opencode_pinned(self):
        lines = (KIT / "lib/install/opencode.lock").read_text().splitlines()
        ver = next(ln.split()[1] for ln in lines if ln.startswith("version "))
        for plat in ("windows-x64", "windows-x64-baseline"):
            row = next(ln.split() for ln in lines if ln.split()[:1] == [plat])
            self.assertRegex(row[1], r"^sha512-[A-Za-z0-9+/]{86}==$")
            self.assertEqual(row[2], f"https://registry.npmjs.org/opencode-{plat}/-/opencode-{plat}-{ver}.tgz")


def model_mod(env_extra: dict | None = None) -> dict:
    """What the model code answers in a fresh process (its build choice is cached per process)."""
    code = ("import sys, json; sys.path.insert(0, sys.argv[1]); import model as m; "
            "print(json.dumps({'plat': m.plat(), 'build': m.llama_build(), 'eplat': m.engine_plat('llama.cpp'), "
            "'home': str(m.engine_home('llama.cpp')), 'bin': str(m.engine_bin('llama.cpp'))}))")
    r = subprocess.run([sys.executable, "-B", "-c", code, str(KIT / "core" / "model")], capture_output=True, text=True,
                       timeout=120, env={**os.environ, "SEEDLING_DATA_HOME": tempfile.mkdtemp(), **(env_extra or {})})
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@unittest.skipUnless(os.name == "nt", "Windows only")
class BuildChoice(unittest.TestCase):
    def test_runner_without_gpu_gets_cpu(self):
        a = model_mod({"SEEDLING_LLAMA_BUILD": ""})
        self.assertEqual(a["plat"], "windows-x64")
        self.assertEqual(a["build"], "cpu")           # Hyper-V video only: no computing graphics card
        self.assertEqual(a["eplat"], "windows-x64-cpu")
        self.assertTrue(a["home"].endswith(os.sep.join(["llama.cpp", "b13171-cpu"])), a["home"])
        self.assertTrue(a["bin"].endswith("llama-server.exe"), a["bin"])

    def test_each_build_has_its_own_folder(self):
        a = model_mod({"SEEDLING_LLAMA_BUILD": "cuda"})
        self.assertEqual(a["eplat"], "windows-x64-cuda")
        self.assertTrue(a["home"].endswith("b13171-cuda"), a["home"])


def org(env: dict, *a, cwd=None, timeout=300) -> subprocess.CompletedProcess:
    return subprocess.run([*launch.organism(KIT), *a], env=env, cwd=str(cwd) if cwd else None, capture_output=True,
                          text=True, timeout=timeout, stdin=subprocess.DEVNULL)


@unittest.skipUnless(os.name == "nt", "Windows only")
class EngineAnswers(unittest.TestCase):
    def setUp(self):
        data = os.environ.get("W4_DATA")
        if not data or not (Path(data) / "models").is_dir():
            if os.environ.get("W4_ALLOW_SKIP") == "1":
                self.skipTest("W4_DATA not set")
            self.fail("W4_DATA must name a data folder whose models/ holds qwen3.5-4b (windows.yml fetches it)")
        self.data = Path(data)
        self.h = Path(tempfile.mkdtemp(prefix="w4b-"))
        self.root = self.h / "Turtle"
        self.env = {**os.environ, "HOME": str(self.h), "USERPROFILE": str(self.h),
                    "XDG_STATE_HOME": str(self.h / ".local" / "state"), "XDG_CONFIG_HOME": str(self.h / ".config"),
                    "SEEDLING_DATA_HOME": str(self.data), "PYTHONDONTWRITEBYTECODE": "1"}
        for k in ("ORGANISM_ROOT", "ORGANISM_TURN", "SEEDLING_LLAMA_BUILD"):
            self.env.pop(k, None)
        shutil.rmtree(self.data / "engines", ignore_errors=True)       # the pinned download is part of the gate

    def tearDown(self):
        org({**self.env, "ORGANISM_ROOT": str(self.root)}, "model", "stop", "--org", str(self.root), timeout=120)
        shutil.rmtree(self.h, ignore_errors=True)

    def test_start_answers_and_stops(self):
        r = org(self.env, "init", str(self.root), "--name", "Turtle", "--binder", "Do what the owner asks.")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        env = {**self.env, "ORGANISM_ROOT": str(self.root)}
        r = org(env, "model", "use", MODEL, "--context", str(CTX), cwd=self.root)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        used = r.stdout
        t0 = time.time()
        r = org(env, "model", "start", cwd=self.root, timeout=1500)
        took = time.time() - t0
        log = self.root / "logs" / "model-engine.log"
        tail = log.read_text(errors="replace")[-3000:] if log.exists() else "(no engine log)"
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr + "\n--- engine log ---\n" + tail)
        self.assertIn("a real completion succeeded", r.stdout)
        # installed from the pinned zip by whichever came first (model use installs a missing engine)
        self.assertIn("installing llama.cpp b13171 (windows-x64-cpu)", used + r.stdout)
        self.assertIn("sha256 checked", used + r.stdout)
        print(f"\nW4b: install + load + first completion in {took:.0f} s on this runner", file=sys.stderr)
        # recognised as Turtle's own engine by the program Windows says it runs (not by its command line)
        code = ("import sys, json; sys.path.insert(0, sys.argv[1]); import model as m; "
                "print(json.dumps(m.turtle_engines()))")
        q = subprocess.run([sys.executable, "-B", "-c", code, str(KIT / "core" / "model")], env=env,
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(q.returncode, 0, q.stderr)
        engines = json.loads(q.stdout)
        self.assertEqual(len(engines), 1, engines)
        self.assertEqual(engines[0]["kind"], "llama.cpp")
        pid = engines[0]["pid"]
        st = json.loads(org(env, "model", "status", "--json", cwd=self.root).stdout or "{}")
        self.assertTrue(st, "model status --json gave nothing")
        r = org(env, "model", "ready", "--json", cwd=self.root, timeout=300)
        self.assertEqual(json.loads(r.stdout).get("ready"), True, r.stdout + r.stderr)
        r = org(env, "model", "stop", "--org", str(self.root), timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        sys.path.insert(0, str(KIT / "lib"))
        import organism_proc as proc
        deadline = time.time() + 30
        while proc.alive(pid) and time.time() < deadline:
            time.sleep(0.5)
        self.assertFalse(proc.alive(pid), f"engine pid {pid} still runs after model stop")


@unittest.skipUnless(os.name == "nt", "Windows only")
class OpenCode(unittest.TestCase):
    def test_pinned_opencode_runs(self):
        exe = KIT / ".tools" / "opencode" / "opencode.exe"
        self.assertTrue(exe.is_file(), "run tests/windows/fetch_tools.py <kit> --opencode first (windows.yml does)")
        ver = (KIT / ".tools" / "opencode" / "VERSION").read_text().strip()
        r = subprocess.run([str(exe), "--version"], capture_output=True, text=True, timeout=180,
                           stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stdout.strip().splitlines()[-1].strip(), ver)
        self.assertTrue((KIT / ".tools" / "opencode" / "config-seed" / "MANIFEST.sha256").is_file())


if __name__ == "__main__":
    unittest.main()
