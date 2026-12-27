"""Exercise the real installer and boot code with a private device tree."""
from pathlib import Path
import os
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[2]
BASH = (
    Path(os.environ.get("ProgramFiles", ".")) / "Git/bin/bash.exe"
    if os.name == "nt"
    else shutil.which("bash")
)
pytestmark = pytest.mark.skipif(not BASH or not Path(BASH).is_file(), reason="bash")
TARGET = "etc/aes67-player/fc21"
DRIVER = "MergingRavennaALSA"
KO = f"state/fc21/driver/{DRIVER}.ko"
UNIT = "81-aes67-fc21.conf"


@pytest.fixture
def appliance(tmp_path):
    def write(name, body):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body.encode())
        path.chmod(0o755)

    # No real systemd, ALSA or module access, even on Linux running as root.
    for file in ["deploy/install/fc21.sh", "lab/patches/fc21-boot.sh"]:
        s = (ROOT / file).read_text(encoding="utf-8")
        for tree in ("etc", "proc", "sys"):
            s = s.replace(f"/{tree}/", f"$BOX/{tree}/")
        s = s.replace("export PATH=", "export PATH=$BOX/bin:")
        s = s.replace("$EUID == 0", "1 == 1")
        if os.name == "nt":
            # Git Bash cannot set POSIX directory modes on NTFS.
            s = s.replace("mkdir -p -m 0755", "mkdir -p").replace("mkdir -m 0700", "mkdir")
        write(file, s)
    write("lab/patches/" + UNIT, (ROOT / "lab/patches" / UNIT).read_text())
    write("state/install.env", "PLAYER_VERSION=demo")
    write(KO, "driver")
    write("bin/uname", "#!/bin/sh\necho test-kernel")
    write("bin/readlink", "#!/bin/sh\necho card2")
    write("bin/sync", "#!/bin/sh\nexit 0")
    write("bin/systemd-analyze", '#!/bin/sh\nexit "${FAIL_VERIFY:-0}"')
    write(
        "bin/systemctl",
        f'#!/bin/sh\necho "/bin/sh $BOX/{TARGET}/boot.sh load"',
    )
    write(
        "bin/modinfo",
        f"""#!/bin/sh
case "$2" in
  vermagic) echo "test-kernel SMP" ;;
  version) echo "bondagit-2.0-fc2.1${{LAB:-}}" ;;
  name) echo {DRIVER} ;;
  srcversion) echo AABBCC ;;
esac""",
    )
    write(
        "bin/nm",
        '#!/bin/sh\necho "D __param_transport_state"\necho "${EXTRA:-}"',
    )
    for name in ("insmod", "modprobe"):
        write("bin/" + name, '#!/bin/sh\ntouch "$BOX/touched"\nexit 99')

    def invoke(op, **env):
        result = subprocess.run(
            [str(BASH), "-c", 'export BOX="$PWD"; bash deploy/install/fc21.sh "$1"', "-", op],
            cwd=tmp_path,
            env={**os.environ, "WINDOW_CONFIRMED": "yes", "CARD": "2", **env},
            capture_output=True,
        )
        print(result.stderr.decode("utf8", "replace")[-900:])
        return result.returncode

    return invoke, write


def test_fc21_stage_check_and_disable(tmp_path, appliance):
    run, write = appliance
    assert run("verify") == 0
    assert run("install") == 0
    assert run("install") == 0
    assert run("check") != 0
    for name, value in [
        ("version", "bondagit-2.0-fc2.1"),
        ("srcversion", "AABBCC"),
        ("parameters/transport_state", "0"),
    ]:
        write(f"sys/module/{DRIVER}/{name}", value)
    assert run("check") == 0
    assert run("check", CARD="3") != 0
    assert run("disable") == 0
    assert run("check") != 0
    assert run("install") == 0
    write(TARGET + "/fc21.ko", "corrupted")
    assert run("check") != 0
    assert run("disable") == 0
    assert run("install") != 0
    assert not (tmp_path / TARGET / "enabled").exists()
    assert not (tmp_path / "touched").exists()


def test_fc21_failures(tmp_path, appliance):
    run, write = appliance
    assert run("verify", LAB="-lab") != 0
    assert run("verify", EXTRA="D __param_test_gap_ms") != 0
    assert run("install", WINDOW_CONFIRMED="no") != 0
    assert run("install", FAIL_VERIFY="1") != 0
    assert not (tmp_path / TARGET).exists()
    assert not list((tmp_path / "etc").rglob(UNIT))
    write("etc/aes67-player/fc1/enabled", "keep")
    assert run("install") != 0
    assert (tmp_path / "etc/aes67-player/fc1/enabled").read_text() == "keep"
    assert not (tmp_path / "touched").exists()
