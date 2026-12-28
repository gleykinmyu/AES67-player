"""Run the verified ARM64 build in memory via an existing OpenSSH connection."""
import argparse
import hashlib
import re
import shlex
import subprocess
from pathlib import Path

MODULES = ("discover", "inventory", "cycles", "events", "ptp", "conmon", "compat",
           "metadata", "polling", "panel", "watch", "check")
ELF_SHA = "37e47fc3e792092d7d5d98df369b892f492f49dc7958eb4b581b5ad940b3af80"

BOOT = """
import hashlib,os,resource,sys,types
resource.setrlimit(resource.RLIMIT_CORE,(0,0))
if not os.getuid():
    raise SystemExit("Run as a normal user")
def read():
    n,h = sys.stdin.buffer.readline().split()
    n = int(n)
    if not 0 < n < 4000000:
        raise ValueError("length")
    data = sys.stdin.buffer.read(n)
    if len(data) != n or hashlib.sha256(data).hexdigest().encode() != h:
        raise ValueError("transfer")
    return data
fd = os.memfd_create("dante-monitor")
with os.fdopen(os.dup(fd),"wb") as file:
    file.write(read())
for name in MODULES:
    mod = types.ModuleType(name)
    sys.modules[name] = mod
    exec(compile(read(),name+".py","exec"),mod.__dict__)
binary = "/proc/self/fd/"+str(fd)
sys.modules["check"].check(binary,(fd,))
sys.modules["watch"].run(binary,SECONDS,(fd,),html=read(),active=True)
"""


def payload(root):
    binary = (root / "monitor").read_bytes()
    if hashlib.sha256(binary).hexdigest() != ELF_SHA:
        raise ValueError("Контрольная сумма ARM64 не совпала")
    files = [binary, *((root / (name + ".py")).read_bytes() for name in MODULES),
             (root / "index.html").read_bytes().replace(
                 b'<script src="matrix.js"></script>',
                 b'<script>' + (root / "matrix.js").read_bytes() + b'</script>')]
    return b"".join(f"{len(data)} {hashlib.sha256(data).hexdigest()}\n".encode()+data
                    for data in files)


def main():
    parser = argparse.ArgumentParser(description="Временный монитор Dante на второй Pi")
    parser.add_argument("target", nargs="?")
    parser.add_argument("--seconds", type=int, default=900)
    args = parser.parse_args()
    target = args.target or input("Вторая Pi, пользователь@адрес или SSH-псевдоним: ").strip()
    if not re.fullmatch(r"[\w.][\w.@-]*", target) or not 30 <= args.seconds <= 86400:
        parser.error("Проверьте адрес и продолжительность (30–86400 с)")
    code = BOOT.replace("MODULES", repr(MODULES)).replace("SECONDS", str(args.seconds))
    remote = ('cd "$HOME/netaudio-0.6.6" && exec timeout -k 2 ' + str(args.seconds + 65)
              + " venv/bin/python -IBu -c " + shlex.quote(code))
    cmd = ["ssh", "-T", "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=15",
           "-L", "127.0.0.1:9876:127.0.0.1:9876", target, remote]
    data = payload(Path(__file__).resolve().parent)
    print("После появления loopback_port откройте http://127.0.0.1:9876", flush=True)
    raise SystemExit(subprocess.run(cmd, input=data).returncode)


if __name__ == "__main__":
    main()
