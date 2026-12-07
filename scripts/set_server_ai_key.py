"""Put an API key (Anthropic by default, or Tavily for the scheduled search) into the Agent37 server's .env.

Run it yourself, in your own PowerShell, from the project root (never inside an AI assistant session):

    .\\.venv\\Scripts\\python.exe scripts\\set_server_ai_key.py
    .\\.venv\\Scripts\\python.exe scripts\\set_server_ai_key.py --name TAVILY_API_KEY

- The key is typed (or pasted) without being shown, checked for the right shape, and sent over SSH
  stdin inside a small program that the server runs with python3. It is never shown, never written
  to a file on this computer, and never appears on a command line (so not in any process list).
- On the server it replaces the line of ~/mir/.env that has the key's name (or adds one), keeps the file
  readable by its owner only (600) and prints only the line's name, never the value.
- Use a key made only for the server (for Anthropic, in a workspace with a monthly spend limit).
- Afterwards restart the server program (see the deployment notes) so a changed key is used.
- The SSH target comes from MIR_SSH_HOST in the local .env (for example root@your-server.example).

    --name N   which key: ANTHROPIC_API_KEY (default) or TAVILY_API_KEY.
    --remove   take the key off the server (the English button then says the key is missing).
"""

from __future__ import annotations

import argparse
import getpass
import os
import re
import subprocess
import sys
from pathlib import Path

SSH = r"C:\Windows\System32\OpenSSH\ssh.exe"
KEY_PREFIX = "sk-" + "ant-"                  # built at run time: no key-like text in this file
TAVILY_PREFIX = "tv" + "ly-"                 # also built at run time (the bundle key scan reads this file)
KEY_PREFIXES = {"ANTHROPIC_API_KEY": KEY_PREFIX, "TAVILY_API_KEY": TAVILY_PREFIX}
DEFAULT_NAME = "ANTHROPIC_API_KEY"
KEY_SHAPES = {name: re.compile(re.escape(prefix) + r"[A-Za-z0-9_\-]{20,300}")
              for name, prefix in KEY_PREFIXES.items()}
KEY_SHAPE = KEY_SHAPES[DEFAULT_NAME]

# Runs on the server as user node (python3 reads it from stdin). __NAME__ and __VALUE__ are replaced by
# the repr of the key's name and of the key (or None to remove the line). Prints only names and counts,
# never the value.
REMOTE_PROGRAM = r'''
import os, re, sys
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")
NAME = __NAME__
VALUE = __VALUE__
path = os.path.expanduser("~/mir/.env")
if not os.path.isfile(path):
    sys.exit("找不到 ~/mir/.env，沒有改任何東西")
with open(path, encoding="utf-8") as f:
    lines = f.read().splitlines()
old_line = re.compile(r"\s*(export\s+)?" + NAME + r"\s*=")
kept = [x for x in lines if not old_line.match(x)]
removed = len(lines) - len(kept)
if VALUE is not None:
    kept.append(NAME + "=" + VALUE)
tmp = path + ".tmp-set-key"
fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w", encoding="utf-8") as f:
    f.write("\n".join(kept) + "\n")
    f.flush()
    os.fsync(f.fileno())
os.chmod(tmp, 0o600)
os.replace(tmp, path)
if VALUE is None:
    print("已移除 " + NAME + "（" + str(removed) + " 行）")
else:
    print("已寫入 " + NAME + "（內容不顯示；取代舊的 " + str(removed) + " 行），.env 權限 600")
'''


def remote_program(key: str | None, name: str = DEFAULT_NAME) -> str:
    if name not in KEY_PREFIXES:
        raise ValueError(f"不認得的 key 名稱：{name}")
    return REMOTE_PROGRAM.replace("__NAME__", repr(name), 1).replace("__VALUE__", repr(key), 1)


def masked(text: str) -> str:
    """Whatever comes back from the server is printed only with key-like text masked (both kinds of key)."""
    text = text or ""
    for prefix in KEY_PREFIXES.values():
        text = re.sub(re.escape(prefix) + r"[A-Za-z0-9_\-]+", "***", text)
    return text


def valid_key(key: str, name: str = DEFAULT_NAME) -> bool:
    return KEY_SHAPES[name].fullmatch(key) is not None


def env_value(env_file: Path, name: str) -> str:
    """One value of the local .env. Read into memory only."""
    for line in env_file.read_text(encoding="utf-8").splitlines():
        if line.startswith(name + "="):
            return line.split("=", 1)[1].strip().strip("'\"")
    return ""


def agent37_key(env_file: Path) -> str:
    """The local AGENT37_API_KEY (for the SSH tunnel)."""
    return env_value(env_file, "AGENT37_API_KEY")


def send(program: str, tunnel_key: str, host: str, *, run=subprocess.run) -> subprocess.CompletedProcess:
    return run([SSH, "-o", "BatchMode=yes", "-o", "LogLevel=ERROR", host,
                "su - node -s /bin/sh -c 'python3 -'"],
               input=program, capture_output=True, text=True, encoding="utf-8", errors="replace",
               env={**os.environ, "AGENT37_API_KEY": tunnel_key}, timeout=120)


def main(argv: list[str] | None = None, *, ask=getpass.getpass, run=subprocess.run,
         env_file: Path = Path(".env")) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Put an API key into the server's .env.")
    parser.add_argument("--name", choices=sorted(KEY_PREFIXES), default=DEFAULT_NAME,
                        help="which key (default ANTHROPIC_API_KEY)")
    parser.add_argument("--remove", action="store_true", help="take the key off the server")
    args = parser.parse_args(argv)
    if not env_file.exists():
        print("找不到 .env：請先 cd 到專案根目錄再執行。", file=sys.stderr)
        return 1
    tunnel_key = agent37_key(env_file)
    if not tunnel_key:
        print(".env 裡沒有 AGENT37_API_KEY（連伺服器要用）。", file=sys.stderr)
        return 1
    host = env_value(env_file, "MIR_SSH_HOST")
    if not host:
        print(".env 裡沒有 MIR_SSH_HOST（伺服器的 SSH 位址，例如 root@主機名）。沒有送出任何東西。", file=sys.stderr)
        return 1
    key = None
    if not args.remove:
        kind = "Tavily" if args.name == "TAVILY_API_KEY" else "Anthropic"
        key = ask(f"貼上伺服器專用的 {kind} API key（畫面不會顯示），按 Enter：").strip()
        if not valid_key(key, args.name):
            print(f"格式不對：應該是 {KEY_PREFIXES[args.name]} 開頭、中間沒有空白。沒有送出任何東西。",
                  file=sys.stderr)
            return 1
    print("送到伺服器中……")
    try:
        result = send(remote_program(key, args.name), tunnel_key, host, run=run)
    except subprocess.TimeoutExpired:
        print("等伺服器超過 120 秒，沒有回應。伺服器可能在睡覺或連線中斷：等一下再跑一次"
              "（再跑一次是安全的，舊的那行會被取代）。", file=sys.stderr)
        return 1
    finally:
        key = None
    print(masked(result.stdout).strip())
    if result.returncode != 0:
        print("失敗：" + masked(result.stderr or "").strip()[-500:], file=sys.stderr)
        return 1
    if args.name == "TAVILY_API_KEY":
        print("完成。請照部署說明重新啟動伺服器程式，讓排程與設定頁讀到新的 Tavily key。")
    else:
        print("完成。第一次放 key 不用重新啟動；換 key 或拿掉 key 時，照部署說明重新啟動伺服器程式。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
