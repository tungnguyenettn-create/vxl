"""PlatformIO pre-build script: write fresh src/build_ver.h on every build."""
import datetime
import os
import subprocess

Import("env")  # noqa: F821

proj = env["PROJECT_DIR"]  # noqa: F821
sha = "nogit"
try:
    sha = subprocess.check_output(
        ["git", "rev-parse", "--short", "HEAD"], cwd=proj, stderr=subprocess.DEVNULL
    ).decode("utf-8").strip()
except Exception:
    pass

ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
ver = f"{ts}-{sha}"
out = os.path.join(proj, "src", "build_ver.h")
with open(out, "w", encoding="utf-8") as f:
    f.write(f'#pragma once\n#define BENCH_FW_VER "{ver}"\n')
print(f"[pio_fw_ver] BENCH_FW_VER = {ver}")
