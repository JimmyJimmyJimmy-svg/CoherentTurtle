#!/usr/bin/env python3
"""0.1.7: the Metal start gate (owner's 32 GB M1 Max went down loading the 35B-A3B in the bench, 2026-12-21).

On Apple silicon an engine never starts a GGUF whose weights + KV cache + engine buffers pass Metal's working-set
limit: it starts at a smaller context that stays under it, or not at all (engine problem, choose a smaller model).
Hermetic: sparse files stand in for model files; the Mac is simulated (apple=True, ram_mb).
  python3 tests/runtime/test_metal_guard.py
"""
import sparse_files  # noqa: E402 - NTFS needs sparse marking for model-size stand-ins (Windows)
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KIT / "lib"))
sys.path.insert(0, str(KIT / "core" / "model"))
import found  # noqa: E402
import model  # noqa: E402

GB = 1 << 30


class MetalGuard(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="test-metal-"))
        self.root = self.d / "org"
        (self.root / ".organism").mkdir(parents=True)
        (self.root / "logs").mkdir()

    def gguf(self, name, size):
        p = self.d / name
        with open(p, "wb") as f:
            sparse_files.sparse(f)
            f.truncate(size)          # sparse: no disk used
        return p

    def ch(self, p, ctx):
        return {"model": p.stem, "path": str(p), "format": "gguf", "engine": "llama.cpp", "port": 18080,
                "context": ctx, "api_model": p.stem}

    def test_limit_is_two_thirds_up_to_36gb(self):
        self.assertEqual(found.metal_limit_mb(32768), int(32768 * 2 / 3) - 512)
        self.assertEqual(found.metal_limit_mb(65536), int(65536 * 0.75) - 512)

    def test_35b_on_32gb_is_not_started(self):
        p = self.gguf("Qwen3.5-35B-A3B-Q4_K_M.gguf", 22016023168)        # the catalog's file size
        with self.assertRaises(SystemExit) as e:
            model.metal_guard(self.root, self.ch(p, 16384), apple=True, ram_mb=32768)
        self.assertIn("could stall or restart the Mac", str(e.exception))
        self.assertEqual(model.engine_problem(self.root).get("kind"), "out_of_memory")

    def test_same_model_starts_on_64gb_and_9b_on_32gb_unchanged(self):
        big = self.gguf("big.gguf", 22016023168)
        self.assertEqual(model.metal_guard(self.root, self.ch(big, 16384), apple=True, ram_mb=65536)["context"], 16384)
        nine = self.gguf("nine.gguf", 5680522464)
        self.assertEqual(model.metal_guard(self.root, self.ch(nine, 32768), apple=True, ram_mb=32768)["context"], 32768)

    def test_context_lowered_to_stay_under_the_limit(self):
        p = self.gguf("mid.gguf", 17 * GB)                     # fits at 8K on 32 GB, not at 128K
        out = model.metal_guard(self.root, self.ch(p, 131072), apple=True, ram_mb=32768)
        self.assertLess(out["context"], 131072)
        self.assertGreaterEqual(out["context"], found.MIN_CTX)
        self.assertLessEqual(found.need_mb(17 * 1024, None, out["context"]), found.metal_limit_mb(32768))
        self.assertEqual(out["context_by"], "metal limit")

    def test_not_apple_or_not_gguf_untouched(self):
        p = self.gguf("Qwen3.5-35B-A3B-Q4_K_M.gguf", 22016023168)
        ch = self.ch(p, 16384)
        self.assertIs(model.metal_guard(self.root, ch, apple=False, ram_mb=32768), ch)
        small = self.gguf("small.lamq", 3 * GB)
        self.assertEqual(model.metal_guard(self.root, dict(ch, path=str(small), format="lamq", engine="lamq"),
                                           apple=True, ram_mb=32768)["format"], "lamq")

    def test_lamq_and_mlx_past_the_limit_refused(self):
        p = self.gguf("big.lamq", 19 * GB)                     # a lamq 35B build on a 24 GB Mac
        with self.assertRaises(SystemExit):
            model.metal_guard(self.root, self.ch(p, 16384) | {"format": "lamq", "engine": "lamq"}, apple=True,
                              ram_mb=24576)

    def test_fit_context_follows_the_metal_limit_on_apple_silicon(self):
        w = 22016023168 / (1 << 20)
        old = found.APPLE_SILICON
        try:
            found.APPLE_SILICON = False
            self.assertIsNotNone(found.fit_context(w, None, 32768, 32768))     # the old budget let it through
            found.APPLE_SILICON = True
            self.assertIsNone(found.fit_context(w, None, 32768, 32768))        # now advice and gate agree
            self.assertIsNotNone(found.fit_context(5680522464 / (1 << 20), None, 32768, 32768))
        finally:
            found.APPLE_SILICON = old


class ShimRunnerPid(unittest.TestCase):
    """The PATH shim lets exactly the session runner's child through by pid (macOS ps cut the name at ~79 columns)."""

    def run_shim(self, env):
        import subprocess
        d = Path(tempfile.mkdtemp(prefix="test-shim-"))
        real = d / "real"
        real.mkdir()
        (real / "opencode").write_text("#!/bin/sh\necho real-ran\n")
        (real / "opencode").chmod(0o755)
        shims = KIT / "core" / "turtle" / "shims"
        # parent = this python (not run_session.py): refused unless its pid is the runner pid
        return subprocess.run(["bash", "-c", f'exec "{shims}/opencode"'], capture_output=True, text=True,
                              env={"PATH": f"{shims}:{real}:/usr/bin:/bin", **env})

    def test_runner_pid_lets_the_child_through_and_others_are_refused(self):
        r = self.run_shim({"ORGANISM_TURN": "t/x"})
        self.assertEqual(r.returncode, 97)
        r = self.run_shim({"ORGANISM_TURN": "t/x", "ORGANISM_RUNNER_PID": str(os.getpid())})
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "real-ran"))
        r = self.run_shim({"ORGANISM_TURN": "t/x", "ORGANISM_RUNNER_PID": "1"})
        self.assertEqual(r.returncode, 97)


if __name__ == "__main__":
    unittest.main()
