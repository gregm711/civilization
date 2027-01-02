"""Use signed-in CLIs to read quota windows. No token files or browser cookies."""

import datetime as dt
import json
import re
import selectors
import subprocess
import tempfile
import time
from zoneinfo import ZoneInfo

from .models import GROK_MODELS, clean_env


def environment(profile):
    env = clean_env()
    path = profile.get("directory")
    if path:
        key = {
            "codex": "CODEX_HOME",
            "claude": "CLAUDE_CONFIG_DIR",
            "gemini": "HOME",
            "grok": "GROK_HOME",
        }[profile["provider"]]
        if key == "HOME":
            env.pop("XDG_CONFIG_HOME", None)
        env[key] = path
    return env


def command(profile, *cmd, timeout=45):
    with tempfile.TemporaryDirectory(prefix="meter-") as cwd:
        p = subprocess.run(
            cmd,
            cwd=cwd,
            env=environment(profile),
            capture_output=True,
            text=True,
            check=True,
            timeout=timeout,
        )
        return p.stdout or p.stderr


def rpc(profile, limits=True, *, catalog=False):
    requests = [
        dict(
            method="initialize",
            id=0,
            params=dict(clientInfo=dict(name="civilization", version="1.0")),
        ),
        dict(method="initialized"),
        dict(method="account/read", id=1, params={"refreshToken": False}),
    ]
    if limits:
        requests.append(dict(method="account/rateLimits/read", id=2, params={}))
    if catalog:
        requests.append(
            dict(method="model/list", id=3, params=dict(includeHidden=False, limit=100))
        )
    with tempfile.TemporaryDirectory(prefix="meter-") as cwd:
        p = subprocess.Popen(
            ["codex", "app-server", "--listen", "stdio://"],
            env=environment(profile),
            cwd=cwd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=0,
        )
        results = {}
        deadline = time.monotonic() + 30
        try:
            with selectors.DefaultSelector() as sel:
                sel.register(p.stdout, selectors.EVENT_READ)
                for msg in requests:
                    p.stdin.write(
                        (json.dumps({"jsonrpc": "2.0", **msg}) + "\n").encode()
                    )
                    if "id" not in msg:
                        continue
                    while True:
                        if not sel.select(max(0, deadline - time.monotonic())):
                            raise TimeoutError
                        reply = json.loads(p.stdout.readline())
                        if reply.get("id") == msg["id"]:
                            results[msg["id"]] = reply["result"]
                            break
        finally:
            p.terminate()
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
            p.stdin.close()
            p.stdout.close()
    return results


def who(profile, info=None):
    """Identity only exists in process memory until keyed locally by the ledger."""
    seat = profile["provider"]
    if seat == "codex":
        result = info or rpc(profile)
        a = result[1]["account"]
        if (
            a.get("type") != "chatgpt"
            or not a.get("email")
            or not result[2]["accountId"]
        ):
            raise ValueError("ChatGPT login required")
        return a["email"].strip().lower() + "|" + result[2]["accountId"], a["planType"]
    if seat == "claude":
        a = json.loads(command(profile, "claude", "auth", "status", "--json"))
        if not (
            a.get("loggedIn")
            and a.get("email")
            and a.get("authMethod") == "claude.ai"
            and a.get("subscriptionType")
            and a.get("apiProvider") == "firstParty"
            and not a.get("apiKeySource")
        ):
            raise ValueError("subscription required")
        return a["email"].strip().lower() + "|" + (a.get("orgId") or ""), a[
            "subscriptionType"
        ]
    if seat == "grok":
        a = json.loads(command(profile, "grok", "whoami", "--format", "json"))
        user = a.get("userInfo") or {}
        uid = user.get("userId")
        if (
            a.get("status") != "authenticated"
            or a.get("isAuthenticated") is not True
            or a.get("hasAccessToken") is not True
            or a.get("hasRefreshToken") is not True
            or type(uid) not in (str, int)
            or not str(uid).strip()
        ):
            raise ValueError("Grok subscription login required")
        return str(uid).strip(), "Grok"
    msg = command(profile, "agy", "login", "--status")
    found = re.search(r"Signed in as (\S+@\S+) \(Google OAuth\)", msg)
    if not found:
        raise ValueError("Google OAuth required")
    return found[1].lower(), "Google OAuth"


def window(name, remaining, reset, applies=True):
    if not 0 <= remaining <= 100:
        raise ValueError("unexpected quota")
    return dict(name=name, left=round(remaining, 4), reset=reset, applies=applies)


def codex_windows(result):
    data = result["rateLimits"]
    blocked = result.get("ordinaryUsageAllowed") is False or bool(
        data.get("spendControlReached") or data.get("rateLimitReachedType")
    )
    windows = []
    for k in ("primary", "secondary"):
        a = data.get(k)
        if a:
            minutes = a["windowDurationMins"]
            label = {10080: "weekly", 300: "5h", 1440: "daily"}.get(
                minutes, f"{minutes} min"
            )
            windows.append(window(label, 100 - a["usedPercent"], a.get("resetsAt")))
    individual = data.get("individualLimit")
    if individual and individual.get("remainingPercent") is not None:
        windows.append(
            window(
                "individual", individual["remainingPercent"], individual.get("resetsAt")
            )
        )
    return windows, blocked


def reset_epoch(value, now):
    """Resolve Claude's local display times, including year boundaries."""
    if not value:
        return None
    try:
        m = re.fullmatch(
            r"(?:(\w{3}) (\d{1,2}) (?:at )?)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)? \(([^)]+)\)",
            value.strip(),
            re.I,
        )
        if not m:
            return None
        month, day, h, minute, ampm, tz = m.groups()
        local = dt.datetime.fromtimestamp(now, ZoneInfo(tz))
        hour = int(h) if not ampm else int(h) % 12 + 12 * (ampm.lower() == "pm")
        target = local.replace(
            hour=hour, minute=int(minute or 0), second=0, microsecond=0
        )
        if month:
            target = target.replace(
                month=dt.datetime.strptime(month, "%b").month, day=int(day)
            )
            if target < local - dt.timedelta(days=180):
                target = target.replace(year=local.year + 1)
        elif target < local:
            target += dt.timedelta(days=1)
        return int(target.timestamp())
    except (KeyError, ValueError):
        return None


def claude_windows(text, now):
    windows = []
    if "using your subscription" not in text.lower():
        raise ValueError("unverified subscription usage")
    for line in text.splitlines():
        if not re.match(r"^Current (session|week|day|month)\b", line, re.I):
            continue
        match = re.match(
            r"^Current (session|week|day|month)(?: \(([^)]+)\))?:\s*([\d.]+)% used",
            line,
            re.I,
        )
        if not match:
            raise ValueError("unexpected usage line")
        period, model, value = match.groups()
        model = (model or "all models").lower()
        if not re.fullmatch(r"[a-z0-9 ._-]{1,36}", model):
            raise ValueError("unexpected model label")
        reset = re.search(r"resets ([^·]+)", line, re.I)
        label = period.lower() + " " + model
        windows.append(
            window(
                label,
                100 - float(value),
                reset_epoch(reset[1], now) if reset else None,
                not any(m in model for m in ("fable", "sonnet", "haiku")),
            )
        )
    if not any(w["name"].endswith("all models") for w in windows):
        raise ValueError("missing general limit")
    return windows, False


def agy_windows(data):
    if data.get("num_turns") != 0 or data["command"]["name"] != "usage":
        raise ValueError("unexpected AGY result")
    windows = []
    for group in data["command"]["data"]["groups"]:
        active = group["name"] == "Gemini Models"
        for item in group["buckets"]:
            stamp = item.get("reset_time")
            reset = (
                int(dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp())
                if stamp
                else None
            )
            name = group["name"] + " " + item["window"]
            windows.append(
                window(name, item["remaining_fraction"] * 100, reset, active)
            )
    if not {"Gemini Models weekly", "Gemini Models 5h"} <= {w["name"] for w in windows}:
        raise ValueError("missing Gemini window")
    return windows, False


def grok_model(output):
    listed = set(
        re.findall(r"^\s*[-*] (grok-[^\s]+)(?: \(default\))?[ \t]*$", output, re.M)
    )
    for model in GROK_MODELS:
        if model in listed:
            return model
    raise ValueError("no eligible Grok 5 model")


def grok_usage(profile):
    data = json.loads(command(profile, "grok", "usage", "--json"))
    used = data.get("usedPercent")
    if (
        data.get("status") != "ok"
        or data.get("partialFailure") is not None
        or data.get("period") != "weekly"
        or not isinstance(data.get("plan"), str)
        or not data["plan"].strip()
        or type(used) not in (float, int)
    ):
        raise ValueError("unverified Grok usage")
    reset = dt.datetime.fromisoformat(data["resetsAt"].replace("Z", "+00:00"))
    if reset.tzinfo is None or reset.timestamp() <= time.time():
        raise ValueError("invalid Grok reset")
    # Only the included quota counts, even if overage billing is enabled.
    return data["plan"], window("weekly", 100 - used, int(reset.timestamp()))


def codex_model(catalog):
    """The account's visible recommended model. Never run a lightweight default silently."""
    visible = [r for r in catalog["data"] if not r.get("hidden")]
    defaults = [r for r in visible if r.get("isDefault") is True]
    if len(defaults) == 1:
        base = defaults[0]
        upgrade = base.get("upgrade")
        target = next((r for r in visible if upgrade and r.get("id") == upgrade), None)
        for row in (target, base):
            if not row:
                continue
            model = row["model"]
            if re.fullmatch(r"gpt-[0-9][a-z0-9.-]{0,60}", model) and not re.search(
                r"-(mini|nano|lite|spark|fast)(-|$)", model
            ):
                return model
    raise ValueError("unknown Codex selection")


def opus_model(output):
    for row in output:
        if row.get("type") == "system" and row.get("subtype") == "init":
            model = row.get("model", "")
            if re.fullmatch(r"claude-opus-[0-9][a-z0-9.-]{0,50}", model):
                return model
    raise ValueError("unresolved Opus alias")


def gemini_model(output):
    # AGY prints the picker in display order without a quality or default flag.
    for line in output.splitlines():
        model, sep, _ = line.partition("\t")
        if (
            sep
            and re.fullmatch(r"gemini-[a-z0-9][a-z0-9.-]{0,54}-high", model)
            and not re.search(
                r"-(orchestrator|flash|lite|helium|mini|nano)(-|$)", model
            )
        ):
            return model
    raise ValueError("no eligible Gemini High model")


def inspect(profile):
    seat = profile["provider"]
    if seat == "codex":
        result = rpc(profile, catalog=True)
        model = codex_model(result[3])
        identity, plan = who(profile, result)
        windows, blocked = codex_windows(result[2])
    else:
        identity, plan = who(profile)
        if seat == "grok":
            model = grok_model(command(profile, "grok", "models"))
            plan, weekly = grok_usage(profile)
            windows, blocked = [weekly], weekly["left"] <= 0
        elif seat == "claude":
            output = json.loads(
                command(
                    profile,
                    "claude",
                    "--restricted",
                    "--strict-mcp-config",
                    "--tools",
                    "",
                    "--no-session-persistence",
                    "--model",
                    "opus",
                    "--verbose",
                    "--output-format",
                    "json",
                    "-p",
                    "/usage",
                    timeout=90,
                )
            )
            final = output[-1] if isinstance(output, list) else output
            if (
                final.get("num_turns") != 0
                or final.get("is_error")
                or final.get("total_cost_usd") != 0
            ):
                raise ValueError("not a local command")
            model = opus_model(output)
            windows, blocked = claude_windows(final["result"], time.time())
        else:
            base = ["agy", *(["--no-server"] if profile.get("directory") else [])]
            model = gemini_model(command(profile, *base, "models"))
            windows, blocked = agy_windows(
                json.loads(command(profile, *base, "usage", "--json"))
            )
    if not any(w["applies"] for w in windows):
        raise ValueError("missing quota")
    return identity, dict(
        stamp=int(time.time()), plan=plan, windows=windows, blocked=blocked, model=model
    )
