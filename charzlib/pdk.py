"""The ONE place that knows which PDK this repo is built against and where it lives.

Pinned to the same open_pdks commit as gf180mcu-project-template and bldc_driver, so cells and
signoff numbers carry across. Inside the containers the PDK is mounted at /pdk (PDK_ROOT=/pdk);
on the host, PDK_ROOT comes from the environment or the repo's .env file.
"""
import os
from pathlib import Path

PDK = "gf180mcuD"
PDK_COMMIT = "792ef67037d74c8c51811eab3ce23cf793491296"
REPO = Path(__file__).resolve().parents[1]


def pdk_root() -> str:
    env = os.environ.get("PDK_ROOT")
    if env:
        return env
    f = REPO / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("PDK_ROOT="):
                return line.split("=", 1)[1].strip()
    raise RuntimeError("PDK_ROOT is not set: copy .env.example to .env and point it at the PDK")


def pdk_dir() -> str:
    return os.path.join(pdk_root(), PDK)


def klayout_tech() -> str:
    return os.path.join(pdk_dir(), "libs.tech", "klayout", "tech")


def ngspice_models() -> str:
    return os.path.join(pdk_dir(), "libs.tech", "ngspice")
