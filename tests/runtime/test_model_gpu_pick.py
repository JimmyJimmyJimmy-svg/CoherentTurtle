"""model.recommend with a separate graphics card (owner 2026-12-26: model choice for the 16 GB-VRAM median; Turtle
binder 2026-12-21: quality first). The card never talks Turtle into a smaller model than system memory allows; it says
whether the choice runs fully on the card. Macs (shared memory) and machines without a card are unchanged."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "core" / "model"), str(ROOT / "core" / "turtle"), str(ROOT / "lib")]
import model  # noqa: E402

fails = 0


def check(ok, what):
    global fails
    print(("  ok   " if ok else "  FAIL ") + what)
    fails += not ok


def pick(ram, vram=None, unified=False):
    g = [{"name": "Apple GPU", "unified": True}] if unified else ([{"name": "card", "vram_mb": vram}] if vram else [])
    return model.recommend({"ram_mb": ram, "gpus": g})


base32 = model._recommend_ram({"ram_mb": 32768, "gpus": []})
med = pick(32768, 16376)
check(med["model"]["id"] == base32["model"]["id"], f"16 GB card + 32 GB: never smaller than by memory ({med['model']['id']})")
check(med.get("on_card") is False and "processor" in med["why"], "16 GB card + 32 GB: says part runs on the processor")
small = pick(16384, 8188)
check(small["model"]["size"] >= model._recommend_ram({"ram_mb": 16384, "gpus": []})["model"]["size"],
      f"8 GB card + 16 GB: not smaller than by memory ({small['model']['id']})")
eq = pick(16384, 16376)
check(eq.get("vram_mb") == 16376 and "graphics card" in eq["why"], f"16 GB card + 16 GB: decided with the card ({eq['why']})")
cpu = pick(16384)
check("vram_mb" not in cpu and cpu == model._recommend_ram({"ram_mb": 16384, "gpus": []}), "no card: unchanged")
mac = pick(32768, unified=True)
check("vram_mb" not in mac and mac == model._recommend_ram({"ram_mb": 32768, "gpus": [{"name": "Apple GPU", "unified": True}]}),
      "Mac shared memory: unchanged")
check(model.gpu_budget_mb(16384) == 15073 and model.gpu_budget_mb(8192) == 8192 - 1024, "card budget leaves the desktop's share")
print(f"{7 - fails}/7 passed")
sys.exit(1 if fails else 0)
