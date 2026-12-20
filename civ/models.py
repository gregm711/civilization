"""Subscription CLI transports. Only send curated, non-sensitive packets."""

import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

SEATS = ("codex", "claude", "gemini")
BINS = dict(zip(SEATS, ("codex", "claude", "agy")))
MODELS = {"codex": "gpt-6.3-astra", "claude": "opus", "gemini": "gemini-4-neon-high"}


def clean_env():
    return {
        k: v
        for k, v in os.environ.items()
        if k
        in {
            "HOME",
            "PATH",
            "TMPDIR",
            "LANG",
            "USER",
            "LOGNAME",
            "SHELL",
            "LC_ALL",
            "XDG_CONFIG_HOME",
        }
    }


def verify(seat):
    if not shutil.which(BINS[seat]):
        raise RuntimeError(f"{seat} missing")
    cmd = {
        "codex": ["codex", "login", "status"],
        "claude": ["claude", "auth", "status", "--json"],
        "gemini": ["agy", "usage"],
    }[seat]
    p = subprocess.run(cmd, env=clean_env(), capture_output=True, text=True, timeout=35)
    info = p.stdout + p.stderr
    if seat == "claude":
        auth = json.loads(p.stdout)
        valid = (
            auth.get("loggedIn")
            and auth.get("authMethod") == "claude.ai"
            and auth.get("subscriptionType")
        )
    elif seat == "codex":
        valid = "Logged in using ChatGPT" in info
    else:
        valid = (
            "Gemini Models" in info and "Limit Remaining" in info and "\t0%" not in info
        )
    if p.returncode or not valid:
        raise RuntimeError(f"{seat} subscription check failed")


def parse(text):
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0]
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("Expected an object")
    return data


class Subscription:
    def __init__(self, models=None):
        self.models = models or MODELS.copy()
        self.calls = []

    def __call__(self, seat, prompt):
        with tempfile.TemporaryDirectory(prefix="civ-") as directory:
            target = Path(directory) / "final"
            model = self.models[seat]
            cmd = {
                "codex": [
                    "codex",
                    "exec",
                    "--ignore-user-config",
                    "--skip-git-repo-check",
                    "--ephemeral",
                    "--no-subagents",
                    "--sandbox",
                    "read-only",
                    "-c",
                    'model_reasoning_effort="low"',
                    "-m",
                    model,
                    "-o",
                    str(target),
                    "-",
                ],
                "claude": [
                    "claude",
                    "--restricted",
                    "--strict-mcp-config",
                    "--tools",
                    "",
                    "--effort",
                    "low",
                    "--no-session-persistence",
                    "--model",
                    model,
                    "-p",
                ],
                "gemini": [
                    "agy",
                    "--sandbox",
                    "--disable-slash-commands",
                    "--mode",
                    "plan",
                    "--model",
                    model,
                    "--print-timeout",
                    "160s",
                    "-p",
                    prompt,
                ],
            }[seat]
            start = time.monotonic()
            p = subprocess.Popen(
                cmd,
                cwd=directory,
                env=clean_env(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
            try:
                out, err = p.communicate(
                    "" if seat == "gemini" else prompt, timeout=180
                )
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.communicate()
                raise RuntimeError(f"{seat} timeout") from None
            if p.returncode:
                raise RuntimeError(f"{seat} exit {p.returncode}")
            if seat == "codex":
                out = target.read_text()
            self.calls.append(
                dict(
                    seat=seat,
                    model=model,
                    seconds=round(time.monotonic() - start, 2),
                    input_chars=len(prompt),
                    output_chars=len(out),
                )
            )
            return parse(out)
