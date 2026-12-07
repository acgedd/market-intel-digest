"""scripts/set_server_ai_key.py: no network; the server program runs locally on a temporary home."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import set_server_ai_key as tool  # noqa: E402

FAKE_KEY = tool.KEY_PREFIX + "test" + "x" * 40          # built at run time, never a real key
FAKE_TAVILY = "tv" + "ly-" + "test" + "y" * 40          # built at run time as well
TAVILY = "TAVILY_API_KEY"


def run_remote(home: Path, key: str | None, name: str = "ANTHROPIC_API_KEY") -> subprocess.CompletedProcess:
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home)}
    return subprocess.run([sys.executable, "-"], input=tool.remote_program(key, name), capture_output=True,
                          text=True, encoding="utf-8", env=env, timeout=60)


@pytest.fixture
def home(tmp_path) -> Path:
    (tmp_path / "mir").mkdir()
    (tmp_path / "mir" / ".env").write_text("MIR_ADMIN_USER=client\nANTHROPIC_API_KEY=old\nCOOKIE_SECURE=true\n",
                                           encoding="utf-8")
    return tmp_path


def env_lines(home: Path) -> list[str]:
    return (home / "mir" / ".env").read_text(encoding="utf-8").splitlines()


def test_replaces_the_key_line_and_keeps_the_rest(home):
    r = run_remote(home, FAKE_KEY)
    assert r.returncode == 0, r.stderr
    assert env_lines(home) == ["MIR_ADMIN_USER=client", "COOKIE_SECURE=true", f"ANTHROPIC_API_KEY={FAKE_KEY}"]
    assert FAKE_KEY not in r.stdout and "已寫入 ANTHROPIC_API_KEY" in r.stdout
    if os.name != "nt":
        assert (home / "mir" / ".env").stat().st_mode & 0o777 == 0o600
    assert not (home / "mir" / ".env.tmp-set-key").exists()


def test_adds_the_line_when_missing_and_removes_it(home):
    (home / "mir" / ".env").write_text("MIR_ADMIN_USER=client\n", encoding="utf-8")
    assert run_remote(home, FAKE_KEY).returncode == 0
    assert env_lines(home)[-1] == f"ANTHROPIC_API_KEY={FAKE_KEY}"
    r = run_remote(home, None)
    assert r.returncode == 0 and "已移除" in r.stdout
    assert env_lines(home) == ["MIR_ADMIN_USER=client"]


def test_no_env_file_changes_nothing(tmp_path):
    r = run_remote(tmp_path, FAKE_KEY)
    assert r.returncode != 0 and "沒有改任何東西" in r.stderr
    assert not (tmp_path / "mir").exists()


def test_key_with_quotes_cannot_break_out_of_the_program():
    assert not tool.valid_key(FAKE_KEY + "'\nimport os")        # refused before sending
    program = tool.remote_program("a'b\"c")                     # repr keeps it a plain string
    assert "VALUE = 'a\\'b\"c'" in program


def local_env(tmp_path) -> Path:
    env = tmp_path / ".env"
    env.write_text("AGENT37_API_KEY=tunnel-value\nMIR_SSH_HOST=root@server.invalid\n", encoding="utf-8")
    return env


def test_main_sends_a_valid_key_and_never_prints_it(tmp_path, capsys):
    sent = []

    def fake_run(cmd, **kw):
        sent.append((cmd, kw))
        return SimpleNamespace(returncode=0, stdout="已寫入 ANTHROPIC_API_KEY（內容不顯示）", stderr="")
    assert tool.main([], ask=lambda _prompt: FAKE_KEY + "  ", run=fake_run, env_file=local_env(tmp_path)) == 0
    cmd, kw = sent[0]
    assert FAKE_KEY not in " ".join(cmd)                        # not on the command line
    assert repr(FAKE_KEY) in kw["input"]                        # only in the program sent over stdin
    assert kw["env"]["AGENT37_API_KEY"] == "tunnel-value"
    assert "root@server.invalid" in cmd                         # host from MIR_SSH_HOST, not in the code
    out = capsys.readouterr()
    assert FAKE_KEY not in out.out + out.err


def test_main_refuses_a_wrong_key_and_sends_nothing(tmp_path, capsys):
    sent = []
    code = tool.main([], ask=lambda _p: "not a key", run=lambda *a, **k: sent.append(1),
                     env_file=local_env(tmp_path))
    assert code == 1 and sent == [] and "沒有送出任何東西" in capsys.readouterr().err


def test_main_remove_sends_none(tmp_path):
    sent = []

    def fake_run(cmd, **kw):
        sent.append(kw["input"])
        return SimpleNamespace(returncode=0, stdout="已移除", stderr="")
    assert tool.main(["--remove"], ask=lambda _p: pytest.fail("no key is asked for"), run=fake_run,
                     env_file=local_env(tmp_path)) == 0
    assert "VALUE = None" in sent[0]


def test_main_needs_the_tunnel_key(tmp_path):
    env = tmp_path / ".env"
    env.write_text("OTHER=1\n", encoding="utf-8")
    assert tool.main([], ask=lambda _p: FAKE_KEY, run=lambda *a, **k: pytest.fail("sent"), env_file=env) == 1


def test_main_needs_the_ssh_host(tmp_path, capsys):
    env = tmp_path / ".env"
    env.write_text("AGENT37_API_KEY=tunnel-value\n", encoding="utf-8")
    assert tool.main([], ask=lambda _p: pytest.fail("no key is asked for"),
                     run=lambda *a, **k: pytest.fail("sent"), env_file=env) == 1
    assert "MIR_SSH_HOST" in capsys.readouterr().err


def test_export_and_spaced_lines_are_replaced_too(home):
    (home / "mir" / ".env").write_text("A=1\nexport ANTHROPIC_API_KEY=old\nANTHROPIC_API_KEY = older\n",
                                       encoding="utf-8")
    assert run_remote(home, FAKE_KEY).returncode == 0
    assert env_lines(home) == ["A=1", f"ANTHROPIC_API_KEY={FAKE_KEY}"]


def test_server_output_is_masked_and_a_timeout_is_explained(tmp_path, capsys):
    def leaky(cmd, **kw):
        return SimpleNamespace(returncode=1, stdout="echo " + FAKE_KEY, stderr="bad " + FAKE_KEY)
    assert tool.main([], ask=lambda _p: FAKE_KEY, run=leaky, env_file=local_env(tmp_path)) == 1
    out = capsys.readouterr()
    assert FAKE_KEY not in out.out + out.err and "***" in out.out

    def slow(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 120)
    assert tool.main([], ask=lambda _p: FAKE_KEY, run=slow, env_file=local_env(tmp_path)) == 1
    assert "120 秒" in capsys.readouterr().err


# ---------- --name TAVILY_API_KEY (s23: the scheduled search runs on the server) ----------

def test_set_key_tavily_name(home):
    """The remote program replaces the TAVILY_API_KEY line only; the Anthropic line stays as it was."""
    (home / "mir" / ".env").write_text(f"A=1\nANTHROPIC_API_KEY=keep\n{TAVILY}=old\n", encoding="utf-8")
    r = run_remote(home, FAKE_TAVILY, TAVILY)
    assert r.returncode == 0, r.stderr
    assert env_lines(home) == ["A=1", "ANTHROPIC_API_KEY=keep", f"{TAVILY}={FAKE_TAVILY}"]
    assert FAKE_TAVILY not in r.stdout and f"已寫入 {TAVILY}" in r.stdout
    removed = run_remote(home, None, TAVILY)
    assert removed.returncode == 0 and f"已移除 {TAVILY}" in removed.stdout
    assert env_lines(home) == ["A=1", "ANTHROPIC_API_KEY=keep"]


def test_the_default_name_is_still_the_anthropic_key(tmp_path):
    sent = []

    def fake_run(cmd, **kw):
        sent.append(kw["input"])
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")
    assert tool.main([], ask=lambda _p: FAKE_KEY, run=fake_run, env_file=local_env(tmp_path)) == 0
    assert "NAME = 'ANTHROPIC_API_KEY'" in sent[0] and repr(FAKE_KEY) in sent[0]


def test_main_with_the_tavily_name_sends_the_tavily_program_and_never_prints_the_key(tmp_path, capsys):
    sent = []

    def fake_run(cmd, **kw):
        sent.append((cmd, kw))
        return SimpleNamespace(returncode=0, stdout=f"已寫入 {TAVILY}（內容不顯示）", stderr="")
    assert tool.main(["--name", TAVILY], ask=lambda _p: FAKE_TAVILY + " ", run=fake_run,
                     env_file=local_env(tmp_path)) == 0
    cmd, kw = sent[0]
    assert FAKE_TAVILY not in " ".join(cmd)
    assert f"NAME = '{TAVILY}'" in kw["input"] and repr(FAKE_TAVILY) in kw["input"]
    out = capsys.readouterr()
    assert FAKE_TAVILY not in out.out + out.err and "重新啟動" in out.out


@pytest.mark.parametrize("name, wrong", [(TAVILY, FAKE_KEY), ("ANTHROPIC_API_KEY", FAKE_TAVILY),
                                         (TAVILY, "tv" + "ly-short"), (TAVILY, "not a key")])
def test_a_key_of_the_wrong_shape_for_the_name_is_not_sent(name, wrong, tmp_path, capsys):
    sent = []
    code = tool.main(["--name", name], ask=lambda _p: wrong, run=lambda *a, **k: sent.append(1),
                     env_file=local_env(tmp_path))
    assert code == 1 and sent == [] and "沒有送出任何東西" in capsys.readouterr().err
    assert not tool.valid_key(wrong, name)


def test_remove_with_a_name_sends_none_for_that_name(tmp_path):
    sent = []

    def fake_run(cmd, **kw):
        sent.append(kw["input"])
        return SimpleNamespace(returncode=0, stdout="已移除", stderr="")
    assert tool.main(["--remove", "--name", TAVILY], ask=lambda _p: pytest.fail("no key is asked for"),
                     run=fake_run, env_file=local_env(tmp_path)) == 0
    assert f"NAME = '{TAVILY}'" in sent[0] and "VALUE = None" in sent[0]


def test_an_unknown_name_is_refused(tmp_path):
    with pytest.raises(SystemExit):                                   # argparse refuses it
        tool.main(["--name", "OTHER_KEY"], ask=lambda _p: FAKE_KEY, run=lambda *a, **k: pytest.fail("sent"),
                  env_file=local_env(tmp_path))
    with pytest.raises(ValueError):
        tool.remote_program(FAKE_KEY, "OTHER_KEY")


def test_server_output_masks_the_tavily_key_too():
    assert tool.masked(f"echo {FAKE_TAVILY} and {FAKE_KEY}") == "echo *** and ***"
    assert FAKE_TAVILY not in tool.masked(FAKE_TAVILY)
