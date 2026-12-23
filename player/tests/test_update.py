import json
import subprocess
import tarfile
import shutil
import pytest
from player import update


def test_image_checks_native_analyser(monkeypatch):
    """The pre-switch check must run before accepting even a valid UI."""
    from pathlib import Path
    import wave

    manifest = Path("player/ui2.sha256").read_text()
    monkeypatch.setenv("ANALYSE", "/bin/analyse")
    result = dict(frames=48000, lufs=-23, peak=0.1, truePeak=0.101, lra=0)
    calls = []

    def analyse(args, timeout):
        assert args[0] == "/bin/analyse" and args[2] == "mix" and timeout == 10
        with wave.open(str(args[1])) as f:
            assert f.getframerate() == f.getnframes() == 48000
        calls.append(args[1])
        return json.dumps(result).encode()

    def container(*args):
        assert "--read-only" in args and "--tmpfs" in args
        assert args[args.index("--network") + 1] == "none"
        exec(args[-1], {"__name__": "__main__"})
        return manifest.strip()

    monkeypatch.setattr(update, "output", container)
    monkeypatch.setattr(subprocess, "check_output", analyse)
    assert update.image_manifest("test") == manifest
    assert len(calls) == 1 and not calls[0].exists()
    result["truePeak"] = 0
    with pytest.raises(ValueError, match="ANALYSER_REFERENCE"):
        update.image_manifest("test")


def test_pack_and_refuse_bad_inputs(tmp_path, monkeypatch):
    work = tmp_path / "stage"
    work.mkdir()
    for name in update.FILES:
        (work / name).write_bytes(b"test")
    key = tmp_path / "private"
    public = tmp_path / "public"
    subprocess.run(
        [
            "openssl",
            "genpkey",
            "-algorithm",
            "RSA",
            "-pkeyopt",
            "rsa_keygen_bits:2048",
            "-out",
            key,
        ],
        check=True,
    )
    subprocess.run(
        ["openssl", "pkey", "-in", key, "-pubout", "-out", public], check=True
    )
    package = tmp_path / "update.tar"
    details = dict(
        version="v2-test",
        platform={"machine": "arm64"},
        images=["sha256:" + "a" * 64] * 2,
    )
    update.pack(work, package, key, details)

    def check(path):
        target = tmp_path / ("test-" + str(len(list(tmp_path.iterdir()))))
        target.mkdir()
        return update.unpack(path, target, public)

    monkeypatch.setattr(update, "platform_info", lambda: details["platform"])
    assert check(package)["images"] == details["images"]
    monkeypatch.setattr(update, "platform_info", lambda: {"machine": "test"})
    with pytest.raises(ValueError, match="INCOMPATIBLE"):
        check(package)
    for name in ("images.tar", "manifest.sig"):
        with tarfile.open(package) as src:
            pos = src.getmember(name).offset_data
        data = bytearray(package.read_bytes())
        data[pos] ^= 1
        broken = tmp_path / name
        broken.write_bytes(data)
        with pytest.raises((ValueError, subprocess.CalledProcessError)):
            check(broken)
    with tarfile.open(package, "a") as tar:
        tar.add(public, arcname="../unexpected")
    with pytest.raises(ValueError, match="MEMBER"):
        check(package)


@pytest.mark.parametrize("fail", [True, False])
def test_rollback_preserves_both_generations(monkeypatch, tmp_path, fail):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PLAYER_VERSION", "old")
    home = update.HOME
    home.mkdir(parents=True)
    (home / "data").mkdir()
    (home / "data/body").write_text("old")
    update.SETTINGS.write_text("PLAYER_VERSION=old\nPLAYER_AGENT=1\n")
    calls = []

    def start(version, *args):
        calls.append((version, (home / "data/body").read_text()))
        if version == "new":
            (home / "data/body").write_text("changed")
            if fail:
                raise ValueError("HEALTH")

    def swap(a, b):
        temp = a.with_name("staging")
        a.rename(temp)
        b.rename(a)
        temp.rename(b)

    def output(*command):
        if "inspect" in command:
            return "a\nb"
        return ""

    monkeypatch.setattr(update, "start", start)
    monkeypatch.setattr(update, "window", lambda: None)
    monkeypatch.setattr(update, "installed_profile", lambda **kw: False)
    monkeypatch.setattr(update, "image_manifest", lambda *args: "verified")
    (tmp_path / "ui2.sha256").write_text("verified")
    monkeypatch.setattr(update, "output", output)
    monkeypatch.setattr(
        update, "image_ids", lambda v: ["a", "b"] if v == "old" else ["c", "d"]
    )
    monkeypatch.setattr(update, "compose", lambda *args: None)
    monkeypatch.setattr(update.subprocess, "run", lambda *args, **kwargs: None)
    monkeypatch.setattr(update, "owner", lambda *args: None)
    monkeypatch.setattr(update, "exchange", swap)
    monkeypatch.setattr(update.os, "sync", lambda: None, raising=False)
    monkeypatch.setattr(update.snapshot, "inspect", lambda path: dict(schema=2))
    monkeypatch.setattr(
        update.snapshot, "create", lambda src, dst, **kwargs: shutil.copytree(src, dst)
    )
    monkeypatch.setenv("PLAYER_UID", "1000")
    monkeypatch.setenv("PLAYER_GID", "1000")
    folder = home.parent / "update-1"
    doc = dict(version="new", images=["c", "d"])
    (tmp_path / "manifest.json").write_text(json.dumps(doc))
    if fail:
        with pytest.raises(ValueError, match="HEALTH"):
            update.install(tmp_path, folder, doc)
    else:
        update.install(tmp_path, folder, doc)
        assert update.SETTINGS.read_text().startswith("PLAYER_VERSION=new")
        (folder / "committed.json").rename(update.PENDING)
        update.revert()
    assert calls == [("new", "old"), ("old", "old")]
    assert update.SETTINGS.read_text() == "PLAYER_VERSION=old\nPLAYER_AGENT=1\n"
    assert (folder / "copy/data/body").read_text() == "changed"
    assert not update.PENDING.exists()
