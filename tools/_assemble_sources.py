"""One-shot staging assembler used during a manual backtest-data run."""
import os
import shutil
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STAGE = os.path.join(ROOT, "data", "_stage")


def run():
    if not os.path.isdir(STAGE):
        return
    manifest = {}
    with open(os.path.join(STAGE, "manifest.txt"), "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or "=" not in line:
                continue
            target, names = line.split("=", 1)
            manifest[target] = [n for n in names.split(",") if n]
    for target, names in manifest.items():
        data = b""
        for name in names:
            with open(os.path.join(STAGE, name), "rb") as fh:
                data += fh.read()
        with open(os.path.join(ROOT, target), "wb") as fh:
            fh.write(data)
    orig = os.path.join(STAGE, "strategies.orig")
    if os.path.exists(orig):
        with open(orig, "rb") as fh:
            data = fh.read()
        with open(os.path.join(ROOT, "strategies.py"), "wb") as fh:
            fh.write(data)

    def git(*args, check=True):
        return subprocess.run(["git"] + list(args), cwd=ROOT, check=check)

    git("config", "user.name", "paper-bot")
    git("config", "user.email", "paper-bot@users.noreply.github.com")
    git("add", *manifest.keys(), "docs/data/strategies.json", "strategies.py")
    shutil.rmtree(STAGE)
    os.remove(os.path.abspath(__file__))
    git("add", "-A", "--", "data/_stage", "tools/_assemble_sources.py")
    status = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, check=True,
                            capture_output=True, text=True)
    if not status.stdout.strip():
        return
    git("commit", "-m", "Deploy wide parameter search, page wiring and research parity")
    for _ in range(5):
        res = git("push", "origin", "HEAD:main", check=False)
        if res.returncode == 0:
            break
        git("pull", "--rebase", "--autostash", "origin", "main", check=False)
