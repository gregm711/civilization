"""Subscription CLI transports. Only send curated, non-sensitive packets."""

import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

# Keep the original offline comparisons and unconfigured councils reproducible.
SEATS = ("codex", "claude", "gemini")
PROVIDERS = (*SEATS, "grok")
BINS = dict(zip(PROVIDERS, ("codex", "claude", "agy", "grok")))
GROK_MODELS = ("grok-5", "grok-5-beta")
# Policy labels for offline planning. Only a resolved CLI ID goes to inference.
MODELS = {
    "codex": "catalog-default",
    "claude": "opus",
    "gemini": "catalog-high",
    "grok": "grok-5",
}


def roster(snapshot):
    """Opt in through the ledger. Historical replays use the original three."""
    if snapshot and any(
        p["provider"] == "grok" and p.get("enabled", True)
        for p in snapshot["profiles"]
    ):
        return PROVIDERS
    return SEATS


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
    if seat == "grok":
        from . import meters

        meters.who({"provider": seat})
        return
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
        lines = [
            line.split("\t")
            for line in info.splitlines()
            if line.startswith("Gemini Models\t")
        ]
        valid = bool(lines) and all(
            len(row) >= 3 and float(row[2].rstrip("%")) > 0 for row in lines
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


def claude_result(out, model):
    """Accept a result object or Claude Code's verbose event stream."""
    response = json.loads(out)
    if isinstance(response, list):
        results = [
            r for r in response if isinstance(r, dict) and r.get("type") == "result"
        ]
        if len(results) != 1:
            raise ValueError("expected one Claude result")
        response = results[0]
    if not isinstance(response, dict) or not isinstance(response.get("result"), str):
        raise ValueError("missing Claude result")
    reported = sorted(response.get("modelUsage", {}))
    if response.get("is_error") or (reported and model not in reported):
        raise RuntimeError("Claude failed or changed the requested model")
    return response["result"], reported


def grok_result(out, model):
    response = json.loads(out)
    if not isinstance(response, dict) or not isinstance(response.get("result"), str):
        raise ValueError("missing Grok result")
    usage = response.get("modelUsage")
    if (
        response.get("subtype") != "success"
        or response.get("is_error") is not False
        or response.get("stopReason") != "end_turn"
        or response.get("num_turns") != 1
        or not isinstance(usage, dict)
        or list(usage) != [model]
        or not isinstance(usage[model], dict)
        or usage[model].get("modelCalls") != 1
    ):
        raise RuntimeError(
            "Grok failed, made extra calls or changed the requested model"
        )
    return response["result"], [model]


def search_events(output):
    """Keep only completed native web tool actions from Codex JSON Lines."""
    for line in output.splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        item = event.get("item", {})
        if event.get("type") == "item.completed" and item.get("type") == "web_search":
            yield {k: item[k] for k in ("query", "action") if k in item}


class Subscription:
    def __init__(self, models=None, profiles=None, *, web=False, on_search=None):
        if type(web) is not bool or (on_search is not None and not callable(on_search)):
            raise TypeError("expected a boolean web flag and optional search observer")
        self.web = web
        self.on_search = on_search
        self.capabilities = (
            {
                "codex": {
                    "web": "Read-only live public web search. Use public queries only."
                }
            }
            if web
            else {}
        )
        self.profiles = profiles or {}
        self.models = models or {
            seat: p["model"] for seat, p in self.profiles.items() if p.get("model")
        }
        self.calls = []

    def __call__(self, seat, prompt, *, research=None):
        public_web = self.web and seat == "codex"
        if public_web and research is not None:
            raise ValueError("public web and private research cannot share a call")
        with tempfile.TemporaryDirectory(prefix="civ-") as directory:
            target = Path(directory) / "final"
            if seat not in self.models:
                from . import meters

                if self.profiles:
                    raise RuntimeError("refresh subscriptions to resolve model")
                # Standalone CLI sessions without a profile file.
                _, reading = meters.inspect({"provider": seat})
                if seat == "grok" and reading["blocked"]:
                    raise RuntimeError("Grok subscription exhausted")
                self.models[seat] = reading["model"]
            model = self.models[seat]
            if seat == "grok" and model not in GROK_MODELS:
                raise ValueError("expected a Grok 5 model ID")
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
                    "--output-format",
                    "json",
                    "--model",
                    model,
                    "-p",
                ],
                "grok": [
                    "grok",
                    "--model",
                    model,
                    # An empty allowlist can mean unrestricted. Remove its only entry.
                    "--tools",
                    "read_file",
                    "--disallowed-tools",
                    "read_file",
                    "--no-memory",
                    "--no-subagents",
                    "--disable-web-search",
                    "--permission-mode",
                    "dontAsk",
                    "--max-turns",
                    "1",
                    "--output-format",
                    "json",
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
            if public_web:
                cmd[2:2] = [
                    "--no-read-memories",
                    "--disable",
                    "apps",
                    "--disable",
                    "plugins",
                    "--disable",
                    "shell_tool",
                    "--disable",
                    "unified_exec",
                    "--web-search",
                    "live",
                    "--json",
                ]
            if research is not None:
                from . import desk

                if seat != "codex":
                    raise ValueError("research requires Codex")
                audit = Path(directory) / "samples.jsonl"
                cmd[2:2] = desk.flags(research, audit)
                prompt = prompt.replace(
                    "No files, tools, network or messages.", desk.NOTICE, 1
                )
            profile = self.profiles.get(seat)
            env = clean_env()
            if profile:
                from .meters import environment

                if profile["provider"] != seat:
                    raise ValueError("mismatched provider")
                env = environment(profile)
                if seat == "gemini" and profile.get("directory"):
                    cmd.insert(1, "--no-server")
            start = time.monotonic()
            p = subprocess.Popen(
                cmd,
                cwd=directory,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
            try:
                out, err = p.communicate(
                    "" if seat == "gemini" else prompt,
                    timeout=1200 if public_web else 180,
                )
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.communicate()
                raise RuntimeError(f"{seat} timeout") from None
            if public_web and self.on_search:
                self.on_search(seat, prompt, list(search_events(out)))
            if p.returncode:
                raise RuntimeError(f"{seat} exit {p.returncode}")
            reported = []
            if seat == "codex":
                out = target.read_text()
            elif seat == "claude":
                out, reported = claude_result(out, model)
            elif seat == "grok":
                out, reported = grok_result(out, model)
            self.calls.append(
                dict(
                    seat=seat,
                    profile=profile["alias"] if profile else None,
                    model=model,
                    reported_models=reported,
                    seconds=round(time.monotonic() - start, 2),
                    input_chars=len(prompt),
                    output_chars=len(out),
                    samples=[
                        json.loads(line) for line in audit.read_text().splitlines()
                    ]
                    if research is not None and audit.exists()
                    else [],
                )
            )
            return parse(out)
