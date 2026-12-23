"""Standalone HTTPS demonstration for the Null adapter, no device access."""

import argparse, http.client, json, os, secrets, shutil, socket, ssl, subprocess, sys, tempfile, time
from pathlib import Path


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def run(root, port, check):
    binary = Path(
        os.getenv(
            "RUNTIME", "state/build/runtime" + (".exe" if os.name == "nt" else "")
        )
    ).resolve()
    if not binary.is_file():
        sys.exit("Сначала соберите Runtime или укажите RUNTIME")
    openssl = shutil.which("openssl") or "C:/Program Files/Git/usr/bin/openssl.exe"
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    (root / "media").mkdir(exist_ok=True)
    cert, key = root / "cert.pem", root / "server.key"
    if not cert.exists() or not key.exists():
        subprocess.run(
            [
                openssl,
                "req",
                "-x509",
                "-newkey",
                "rsa:3072",
                "-days",
                "365",
                "-nodes",
                "-subj",
                "/CN=localhost",
                "-addext",
                "subjectAltName=DNS:localhost,IP:127.0.0.1",
                "-keyout",
                key,
                "-out",
                cert,
            ],
            check=True,
            stderr=subprocess.DEVNULL,
        )
        key.chmod(0o600)
    origin = f"https://127.0.0.1:{port}"
    env = dict(
        os.environ,
        PLAYER_HOME=str(root),
        PLAYER_PORT=str(free_port()),
        PLAYER_KEY=secrets.token_hex(32),
        PLAYER_ORIGIN=origin,
        PLAYER_DEMO="1",
        PLAYER_V2="1",
        PLAYER_TOKENS="0",
    )
    analyser = binary.with_name("analyse")
    if analyser.exists():
        env["ANALYSE"] = str(analyser)
    password = secrets.token_urlsafe(20)
    if not (root / "admin.hash").exists():
        env["PLAYER_PASSWORD"] = password
        if not check:
            print("Начальный пароль администратора", password, flush=True)
    engine = subprocess.Popen([binary, "null"], env=env, cwd=root)
    backend = None
    try:
        backend = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "player.web:create",
                "--factory",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--ssl-keyfile",
                key,
                "--ssl-certfile",
                cert,
                "--no-access-log",
                "--no-proxy-headers",
            ],
            env=env,
        )
        context = ssl.create_default_context(cafile=str(cert))

        def request(method, path, payload=None, **headers):
            c = http.client.HTTPSConnection(
                "127.0.0.1", port, timeout=5, context=context
            )
            c.request(
                method,
                path,
                json.dumps(payload) if payload else None,
                {"Origin": origin, "Content-Type": "application/json", **headers},
            )
            r = c.getresponse()
            data = r.read()
            c.close()
            if r.status != 200:
                raise RuntimeError(path, r.status)
            return r, data

        for _ in range(100):
            if engine.poll() != None or backend.poll() != None:
                raise RuntimeError("Служба не запустилась")
            try:
                request("GET", "/")
                break
            except ConnectionRefusedError:
                time.sleep(0.1)
        else:
            raise TimeoutError("HTTPS")
        if check:
            r, _ = request("POST", "/api/v2/auth/login", dict(password=password))
            headers = dict(Cookie=r.getheader("set-cookie").split(";")[0])

            def status():
                return json.loads(request("GET", "/api/v2/state", **headers)[1])

            first = status()
            time.sleep(0.1)
            second = status()
            if not (
                first["ptp"] == "disabled"
                and second["frame"] > first["frame"]
                and len(second["outputs"]) == 8
            ):
                raise RuntimeError("Null")
            print("PASS HTTPS, session, IPC, 8 outputs, Null")
            return
        print(origin, "· Null · Остановка Ctrl+C", flush=True)
        while engine.poll() is None and backend.poll() is None:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        for p in (backend, engine):
            if p is not None and p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("--check", action="store_true")
    args.add_argument("--port", type=int, default=8443)
    options = args.parse_args()
    if options.check:
        with tempfile.TemporaryDirectory() as folder:
            run(Path(folder), free_port(), True)
    else:
        run(Path("state/demo-v2").resolve(), options.port, False)
