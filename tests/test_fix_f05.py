"""F-05: secret files (.env, .env.tmp, the first-run seed) are created 0600 before any byte is written.

Everything runs on tmp_path. `_init_home` is exercised by pointing ctb.config.HOME / ENV_PATH at tmp (never the
real .env or ~). Mode assertions are POSIX-only; save_env semantics are checked on every OS.
"""

from __future__ import annotations

import inspect
import os
import stat
from pathlib import Path

import pytest

from ctb import config

posix_only = pytest.mark.skipif(os.name != "posix", reason="POSIX file modes / symlinks")
KEYS = ("CTB_F05_KEY", "CTB_F05_OTHER", "CTB_F05_NEW", "KAIROS_API_KEY", "BYBIT_DEMO_API_SECRET")
SEED_HEAD = "# Calibrain Harness settings and keys. Edited from the app (KEYS / CONFIG).\n"


def _mode(p: Path) -> int:
    return stat.S_IMODE(os.lstat(p).st_mode)


@pytest.fixture(autouse=True)
def _restore_env(monkeypatch):
    """save_env updates os.environ; make sure every key it may touch is restored after the test."""
    for k in KEYS:
        monkeypatch.setenv(k, "placeholder")
        monkeypatch.delenv(k)


@pytest.fixture
def umask0():
    old = os.umask(0)
    try:
        yield
    finally:
        os.umask(old)


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "app-home"
    monkeypatch.setattr(config, "HOME", h)
    monkeypatch.setattr(config, "ENV_PATH", h / ".env")
    return h


def _spy_open(mp, root: Path, before=None):
    """Record (path, flags, mode) for os.open calls under root; optional hook runs before the real open."""
    calls: list[tuple[str, int, int]] = []
    real = os.open

    def spy(path, flags, mode=0o777, *a, **kw):
        if str(path).startswith(str(root)):
            calls.append((str(path), flags, mode))
            if before:
                before(Path(path))
        return real(path, flags, mode, *a, **kw)

    mp.setattr(config.os, "open", spy)
    return calls


def _spy_fdopen_modes(mp):
    """Mode of the file at the moment it is wrapped for writing (before any byte is written)."""
    modes: list[int] = []
    real = os.fdopen

    def spy(fd, *a, **kw):
        modes.append(stat.S_IMODE(os.fstat(fd).st_mode))
        return real(fd, *a, **kw)

    mp.setattr(config.os, "fdopen", spy)
    return modes


# ================================================================= save_env: modes
@posix_only
def test_umask0_new_env_is_0600(tmp_path, umask0):
    env = tmp_path / ".env"
    config.save_env({"KAIROS_API_KEY": "k"}, path=env)
    assert _mode(env) == 0o600
    assert not (tmp_path / ".env.tmp").exists()


@posix_only
def test_umask0_existing_0644_env_becomes_0600(tmp_path, umask0):
    env = tmp_path / ".env"
    env.write_text("CTB_F05_KEY=old\n", encoding="utf-8")
    os.chmod(env, 0o644)
    config.save_env({"CTB_F05_KEY": "new"}, path=env)
    assert _mode(env) == 0o600
    assert env.read_text(encoding="utf-8") == "CTB_F05_KEY=new\n"


@posix_only
def test_tmp_is_0600_before_first_byte_is_written(tmp_path, umask0, monkeypatch):
    env = tmp_path / ".env"
    with monkeypatch.context() as mp:
        modes = _spy_fdopen_modes(mp)
        config.save_env({"KAIROS_API_KEY": "k"}, path=env)
    assert modes == [0o600]


def test_os_open_called_with_mode_0600_and_excl(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    with monkeypatch.context() as mp:
        calls = _spy_open(mp, tmp_path)
        config.save_env({"CTB_F05_KEY": "v"}, path=env)
    tmp_calls = [c for c in calls if c[0] == str(tmp_path / ".env.tmp")]
    assert len(tmp_calls) == 1, calls
    _, flags, mode = tmp_calls[0]
    assert mode == 0o600
    need = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    assert flags & need == need
    assert not flags & os.O_TRUNC
    assert not flags & os.O_APPEND


@posix_only
def test_stale_0644_tmp_is_not_reused(tmp_path, umask0):
    env = tmp_path / ".env"
    env.write_text("CTB_F05_KEY=old\n", encoding="utf-8")
    os.chmod(env, 0o600)
    stale = tmp_path / ".env.tmp"
    stale.write_text("STALE_SECRET=leaked-from-earlier-run\n" * 50, encoding="utf-8")
    os.chmod(stale, 0o644)
    config.save_env({"CTB_F05_KEY": "new"}, path=env)
    text = env.read_text(encoding="utf-8")
    assert "STALE" not in text and "leaked" not in text
    assert text == "CTB_F05_KEY=new\n"
    assert _mode(env) == 0o600
    assert not stale.exists()


@posix_only
def test_symlink_at_tmp_is_replaced_not_followed(tmp_path, umask0):
    env = tmp_path / ".env"
    env.write_text("CTB_F05_KEY=old\n", encoding="utf-8")
    victim = tmp_path / "victim.txt"
    victim.write_text("do not overwrite\n", encoding="utf-8")
    os.chmod(victim, 0o644)
    (tmp_path / ".env.tmp").symlink_to(victim)
    config.save_env({"KAIROS_API_KEY": "k"}, path=env)
    assert victim.read_text(encoding="utf-8") == "do not overwrite\n"
    assert _mode(victim) == 0o644
    assert not env.is_symlink() and env.is_file()
    assert _mode(env) == 0o600
    assert "KAIROS_API_KEY=k" in env.read_text(encoding="utf-8")
    assert not os.path.lexists(tmp_path / ".env.tmp")


@posix_only
def test_dangling_symlink_at_tmp_does_not_create_target(tmp_path):
    env = tmp_path / ".env"
    target = tmp_path / "elsewhere" / "planted"
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / ".env.tmp").symlink_to(target)
    config.save_env({"KAIROS_API_KEY": "k"}, path=env)
    assert not target.exists()
    assert env.is_file() and not env.is_symlink()
    assert _mode(env) == 0o600


def test_tmp_created_between_unlink_and_open_fails_closed(tmp_path, monkeypatch):
    """O_EXCL race: a file appearing at .env.tmp after the unlink makes save_env fail, never write through it."""
    env = tmp_path / ".env"
    env.write_text("# keep\nCTB_F05_KEY=old\n", encoding="utf-8")
    tmp = tmp_path / ".env.tmp"

    def plant(p: Path):
        if p == tmp:
            tmp.write_text("RIVAL=1\n", encoding="utf-8")

    with monkeypatch.context() as mp:
        _spy_open(mp, tmp_path, before=plant)
        with pytest.raises(FileExistsError):
            config.save_env({"CTB_F05_KEY": "new"}, path=env)
    assert env.read_text(encoding="utf-8") == "# keep\nCTB_F05_KEY=old\n"
    assert tmp.read_text(encoding="utf-8") == "RIVAL=1\n"  # rival content untouched, our secret not in it
    assert os.environ.get("CTB_F05_KEY") is None


# ================================================================= save_env: failure leaves the original intact
class _FailingWriter:
    def __init__(self, f):
        self.f = f

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.f.close()
        return False

    def write(self, s):
        self.f.write(s[:5])
        raise OSError(28, "No space left on device")


def test_write_failure_mid_way_leaves_original_intact(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    original = "# comment\nCTB_F05_KEY=old\nCTB_F05_OTHER=x\n"
    env.write_text(original, encoding="utf-8")
    if os.name == "posix":
        os.chmod(env, 0o600)
    real = os.fdopen
    with monkeypatch.context() as mp:
        mp.setattr(config.os, "fdopen", lambda fd, *a, **kw: _FailingWriter(real(fd, *a, **kw)))
        with pytest.raises(OSError):
            config.save_env({"CTB_F05_KEY": "new"}, path=env)
    assert env.read_text(encoding="utf-8") == original
    assert os.environ.get("CTB_F05_KEY") is None
    tmp = tmp_path / ".env.tmp"
    if os.name == "posix":
        assert _mode(env) == 0o600
        if tmp.exists():
            assert _mode(tmp) == 0o600
    # the next save recovers from the half-written tmp
    config.save_env({"CTB_F05_KEY": "new"}, path=env)
    assert env.read_text(encoding="utf-8") == "# comment\nCTB_F05_KEY=new\nCTB_F05_OTHER=x\n"


def test_replace_failure_leaves_original_intact(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    original = "CTB_F05_KEY=old\n"
    env.write_text(original, encoding="utf-8")

    def boom(self, target):
        raise OSError(13, "Permission denied")

    with monkeypatch.context() as mp:
        mp.setattr(Path, "replace", boom)
        with pytest.raises(OSError):
            config.save_env({"CTB_F05_KEY": "new"}, path=env)
    assert env.read_text(encoding="utf-8") == original
    assert os.environ.get("CTB_F05_KEY") is None


# ================================================================= save_env: semantics unchanged
def test_upsert_in_place_keeps_comments_and_order(tmp_path):
    env = tmp_path / ".env"
    env.write_text("# header\n\nCTB_F05_KEY=old\n# CTB_F05_KEY=commented\nCTB_F05_OTHER=keep\n  # indented\n",
                   encoding="utf-8")
    config.save_env({"CTB_F05_KEY": "new", "CTB_F05_NEW": "added"}, path=env)
    assert env.read_text(encoding="utf-8") == (
        "# header\n\nCTB_F05_KEY=new\n# CTB_F05_KEY=commented\nCTB_F05_OTHER=keep\n  # indented\nCTB_F05_NEW=added\n")
    assert os.environ["CTB_F05_KEY"] == "new" and os.environ["CTB_F05_NEW"] == "added"


def test_duplicate_keys_collapse_to_first_position(tmp_path):
    env = tmp_path / ".env"
    env.write_text("CTB_F05_KEY=a\nCTB_F05_OTHER=b\nCTB_F05_KEY=c\n", encoding="utf-8")
    config.save_env({"CTB_F05_KEY": "z"}, path=env)
    assert env.read_text(encoding="utf-8") == "CTB_F05_KEY=z\nCTB_F05_OTHER=b\n"


def test_creates_file_when_missing(tmp_path):
    env = tmp_path / ".env"
    config.save_env({"CTB_F05_KEY": "v"}, path=env)
    assert env.read_text(encoding="utf-8") == "CTB_F05_KEY=v\n"


def test_utf8_value_round_trips(tmp_path):
    env = tmp_path / ".env"
    config.save_env({"CTB_F05_KEY": "café-€"}, path=env)
    assert env.read_text(encoding="utf-8") == "CTB_F05_KEY=café-€\n"


@pytest.mark.parametrize("bad", ["a\nINJECTED=1", "a\rb", "\n"])
def test_newline_value_raises_and_creates_no_tmp(tmp_path, monkeypatch, bad):
    env = tmp_path / ".env"
    env.write_text("CTB_F05_KEY=old\n", encoding="utf-8")
    with monkeypatch.context() as mp:
        calls = _spy_open(mp, tmp_path)
        with pytest.raises(ValueError):
            config.save_env({"CTB_F05_OTHER": "fine", "CTB_F05_KEY": bad}, path=env)
    assert calls == []
    assert not os.path.lexists(tmp_path / ".env.tmp")
    assert env.read_text(encoding="utf-8") == "CTB_F05_KEY=old\n"
    assert os.environ.get("CTB_F05_OTHER") is None


@pytest.mark.parametrize("key", ["BAD-KEY", "A B", "X=Y", ""])
def test_invalid_key_raises(tmp_path, key):
    with pytest.raises(ValueError):
        config.save_env({key: "v"}, path=tmp_path / ".env")
    assert not (tmp_path / ".env").exists()
    assert not os.path.lexists(tmp_path / ".env.tmp")


# ================================================================= _init_home seed
@posix_only
def test_seed_fresh_home_umask0(home, umask0):
    config._init_home()
    env = home / ".env"
    assert _mode(home) == 0o700
    assert _mode(env) == 0o600
    text = env.read_text(encoding="utf-8")
    assert text == SEED_HEAD + "CTB_VENUE=demo\n"


@posix_only
def test_seed_is_0600_from_creation(home, umask0, monkeypatch):
    with monkeypatch.context() as mp:
        calls = _spy_open(mp, home)
        modes = _spy_fdopen_modes(mp)
        config._init_home()
    seed = [c for c in calls if c[0] == str(home / ".env")]
    assert len(seed) == 1
    _, flags, mode = seed[0]
    assert mode == 0o600
    assert flags & (os.O_CREAT | os.O_EXCL | os.O_WRONLY) == os.O_CREAT | os.O_EXCL | os.O_WRONLY
    assert modes == [0o600]


@posix_only
def test_seed_existing_0644_env_kept_and_tightened(home, umask0):
    home.mkdir()
    env = home / ".env"
    env.write_text("KAIROS_API_KEY=k\nCTB_VENUE=testnet\n", encoding="utf-8")
    os.chmod(env, 0o644)
    os.chmod(home, 0o755)
    config._init_home()
    assert env.read_text(encoding="utf-8") == "KAIROS_API_KEY=k\nCTB_VENUE=testnet\n"
    assert _mode(env) == 0o600
    assert _mode(home) == 0o700


def test_seed_is_idempotent(home):
    config._init_home()
    first = (home / ".env").read_text(encoding="utf-8")
    config._init_home()
    assert (home / ".env").read_text(encoding="utf-8") == first


def test_seed_o_excl_race_is_tolerated(home, monkeypatch):
    """Another process creates .env between the exists() check and os.open: no error, its content wins."""
    env = home / ".env"

    def plant(p: Path):
        if p == env and not env.exists():
            env.write_text("CTB_VENUE=testnet\n# other process\n", encoding="utf-8")
            if os.name == "posix":
                os.chmod(env, 0o644)

    with monkeypatch.context() as mp:
        _spy_open(mp, home, before=plant)
        config._init_home()  # must not raise FileExistsError
    assert env.read_text(encoding="utf-8") == "CTB_VENUE=testnet\n# other process\n"
    if os.name == "posix":
        assert _mode(env) == 0o600


@posix_only
def test_seed_dangling_symlink_is_not_followed(home, tmp_path):
    home.mkdir()
    target = tmp_path / "victim-dir" / "planted.env"
    (tmp_path / "victim-dir").mkdir()
    (home / ".env").symlink_to(target)
    config._init_home()  # FileExistsError from O_EXCL on the link is tolerated
    assert not target.exists()


def test_seed_skipped_when_home_is_source_tree(tmp_path, monkeypatch):
    fake_env = tmp_path / "never" / ".env"
    monkeypatch.setattr(config, "HOME", config.ROOT)
    monkeypatch.setattr(config, "ENV_PATH", fake_env)  # even a regression only touches tmp, never the real .env
    with monkeypatch.context() as mp:
        calls = _spy_open(mp, tmp_path)
        config._init_home()
    assert calls == []
    assert not fake_env.exists()


# ================================================================= static
def test_no_plain_write_text_or_fchmod_for_secret_files():
    for fn in (config.save_env, config._init_home):
        src = inspect.getsource(fn)
        assert "write_text" not in src, fn.__name__
        assert "fchmod" not in src, fn.__name__  # missing on Windows with Python 3.12
        assert "O_EXCL" in src and "0o600" in src, fn.__name__
