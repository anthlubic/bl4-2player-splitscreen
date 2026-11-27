# Dev bridge script: remove the hooks trace_start.py added and print how often each traced function ran.
import sys

from unrealsdk.hooks import Type, remove_hook

dev = sys.modules["bl4ss_dev"]
for path in getattr(dev, "TRACE_HOOKS", []):
    remove_hook(path, Type.PRE, "bl4ss_trace")
counts = globals().get("_trace_counts", {})
print(f"removed {len(getattr(dev, 'TRACE_HOOKS', []))} hooks")
for path, n in sorted(counts.items(), key=lambda kv: -kv[1])[:60]:
    print(f"{n:7} {path}")
dev.TRACE_HOOKS = []
