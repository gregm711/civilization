"""Read-only collectors. Never persist provider responses or pass credentials to a worker."""

import collections
import datetime as dt
import json
import subprocess
import urllib.parse
import urllib.request

from .models import clean_env, verify


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def read(url, token, name="Authorization", query=None, body=None):
    if query:
        url += "?" + urllib.parse.urlencode(query)
    request = urllib.request.Request(
        url,
        headers={
            name: token,
            "User-Agent": "Civilization/1.0",
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
        data=json.dumps(body).encode() if body is not None else None,
    )
    with urllib.request.build_opener(NoRedirect).open(request, timeout=25) as response:
        return json.load(response)


def row(name, observed, unit, *, limit=None, used=None, note="", reset=None):
    return dict(
        name=name,
        observed=observed,
        unit=unit,
        limit=limit,
        used=used,
        note=note,
        reset=reset,
    )


def ceiling(accounts, campaigns):
    """Max flow from unique active mailboxes through campaign caps, ignoring schedules."""
    capacity = collections.defaultdict(collections.Counter)

    def link(u, v, n):
        capacity[u][v] = n
        capacity[v][u] = 0

    for address, n in accounts.items():
        link("source", ("mail", address), n)
    for c in campaigns:
        target = ("campaign", c["id"])
        if (
            type(c.get("daily_limit")) is not int
            or c["daily_limit"] <= 0
            or not c.get("email_list")
        ):
            return None
        link(target, "end", c["daily_limit"])
        for a in c["email_list"]:
            if a in accounts:
                link(("mail", a), target, accounts[a])
    total = 0
    while True:
        parents = {"source": None}
        queue = collections.deque(parents)
        while queue and "end" not in parents:
            u = queue.popleft()
            for v, n in capacity[u].items():
                if n > 0 and v not in parents:
                    parents[v] = u
                    queue.append(v)
        if "end" not in parents:
            return total
        v = "end"
        edges = []
        while parents[v] is not None:
            edges.append((parents[v], v))
            v = parents[v]
        flow = min(capacity[u][v] for u, v in edges)
        total += flow
        for u, v in edges:
            capacity[u][v] -= flow
            capacity[v][u] += flow


def mail_board(accounts, campaigns, analytics, owner):
    def index(items, k):
        out = {a[k]: a for a in items}
        if len(out) != len(items):
            raise ValueError("duplicate provider rows")
        return out

    all_boxes = index(accounts, "email")
    boxes = {
        e: a["daily_limit"]
        for e, a in all_boxes.items()
        if a["status"] == 1
        and not a.get("setup_pending")
        and isinstance(a.get("daily_limit"), int)
        and a["daily_limit"] > 0
    }
    campaigns = index(campaigns, "id")
    groups = {k: owner(k, c["name"]) for k, c in campaigns.items()}
    live = [c for c in campaigns.values() if c["status"] == 1]
    assigned = collections.defaultdict(list)
    for c in live:
        for e in set(c.get("email_list") or []):
            assigned[e].append(c)
    active = set(assigned) & set(boxes)
    linked = {e for c in campaigns.values() for e in c.get("email_list") or []}
    rows = [
        row(
            "mailboxes",
            len(boxes),
            "active capped inboxes",
            limit=len(all_boxes),
            note="All accounts in limit. Inactive, pending or uncapped excluded from observed.",
        ),
        row(
            "attached",
            len(active),
            "active inboxes in running campaigns",
            note=f"{len(set(boxes) - active)} outside active campaigns, {len(set(boxes) - linked)} never linked in current campaign list. Neither is cleared for reuse.",
        ),
        row(
            "mail_cap",
            sum(boxes.values()),
            "configured sends/day",
            note="Sum across distinct active capped inboxes",
        ),
        row(
            "campaign_cap",
            ceiling(boxes, live),
            "possible sends/day",
            note=f"{len(live)} active campaigns. Shared inboxes counted once. Ignores timing, ramp and demand.",
        ),
        row(
            "shared",
            sum(len(assigned[e]) > 1 for e in active),
            "inboxes in multiple active campaigns",
            note=f"{len(set(assigned) - set(boxes))} referenced addresses unavailable or unknown",
        ),
    ]
    bygroup = collections.Counter()
    if analytics is not None:
        for a in analytics:
            k = a["campaign_id"]
            bygroup[groups.get(k, owner(k, a["campaign_name"]))] += a[
                "emails_sent_count"
            ]
        rows.append(
            row(
                "mail_sent",
                sum(bygroup.values()),
                "sends in prior 7 UTC dates",
                note="Campaign analytics including now inactive campaigns",
            )
        )
    for g in sorted(set(groups.values()) | set(bygroup)):
        subset = [c for c in live if groups[c["id"]] == g]
        addresses = {e for c in subset for e in c.get("email_list") or [] if e in boxes}
        if subset or bygroup[g]:
            rows.append(
                row(
                    "mail_" + g,
                    bygroup[g] if analytics is not None else None,
                    "sends in prior 7 UTC dates",
                    note=f"{len(subset)} active campaigns / {len(addresses)} active inboxes / isolated daily ceiling {ceiling(boxes, subset)}. Groups may overlap.",
                )
            )
    details = []
    for e, a in sorted(all_boxes.items()):
        details.append(
            dict(
                inbox=e,
                status=a["status"],
                daily_limit=a.get("daily_limit"),
                warmup=a.get("stat_warmup_score"),
                groups=sorted({groups[c["id"]] for c in assigned[e]}),
                campaigns=[c["name"] for c in assigned[e]],
                previous=sorted(
                    {
                        groups[c["id"]]
                        for c in campaigns.values()
                        if c["status"] != 1 and e in (c.get("email_list") or [])
                    }
                ),
            )
        )
    return rows, details


def instantly(key, owner):
    def get(path, **query):
        return read(
            "https://api.instantly.ai/api/v2/" + path, "Bearer " + key, query=query
        )

    def pages(path):
        rows = []
        cursors = set()
        params = {"limit": 100}
        for _ in range(100):
            response = get(path, **params)
            rows.extend(response["items"])
            cursor = response.get("next_starting_after")
            if not cursor:
                return rows
            if cursor in cursors or not response["items"]:
                raise ValueError("incomplete pagination")
            cursors.add(cursor)
            params["starting_after"] = cursor
        raise ValueError("page cap")

    plans = get("workspace-billing/plan-details")["subscriptions"]
    p = plans["outreach"]
    q = plans["credits"]
    rows = [
        row(
            "upload_slots",
            max(0, p["total_lead_limit"] - p["current_lead_count"]),
            "open lead slots",
            limit=p["total_lead_limit"],
            used=p["current_lead_count"],
            note="Workspace stock shared by all projects",
        ),
        row(
            "enrichment",
            q["available_credits"],
            "Instantly credits",
            limit=q["total_credits"],
        ),
    ]
    today = dt.datetime.now(dt.timezone.utc).date()
    try:
        analytics = get(
            "campaigns/analytics",
            start_date=str(today - dt.timedelta(days=7)),
            end_date=str(today - dt.timedelta(days=1)),
        )
    except Exception:
        analytics = None
        rows.append(row("mail_sent", None, "sends", note="analytics unavailable"))
    extra, details = mail_board(pages("accounts"), pages("campaigns"), analytics, owner)
    return rows + extra, details


def apollo(key):
    a = read(
        "https://api.apollo.io/api/v1/usage_stats/credit_usage_stats",
        key,
        "X-Api-Key",
        body={},
    )
    return [
        row(
            k,
            v.get("left_over"),
            "team credits remaining",
            limit=v.get("limit"),
            used=v.get("consumed"),
            reset=a["current_credit_cycle"]["end_date"],
            note="Shared team cycle. No attribution to projects.",
        )
        for k, v in a["credit_usage_stats"].items()
        if v.get("limit") or v.get("consumed") or k == "export_credit"
    ], []


def fullenrich(key):
    return [
        row(
            "balance",
            read("https://app.fullenrich.com/api/v2/account/credits", "Bearer " + key)[
                "balance"
            ],
            "credits",
        )
    ], []


def quo(key):
    a = read("https://api.openphone.com/v1/phone-numbers", key)
    if a.get("nextPageToken"):
        raise ValueError("partial numbers")
    return [
        row(
            "lines",
            len({x["id"] for x in a["data"]}),
            "phone lines",
            note="Inventory only. No SMS or voice allowance inferred.",
        )
    ], []


def heyreach(key, owner):
    def pages(path, **params):
        rows = []
        for _ in range(100):
            r = read(
                "https://api.heyreach.io/api/public/" + path + "/GetAll",
                key,
                "X-API-KEY",
                body=dict(params, offset=len(rows), limit=100),
            )
            rows.extend(r["items"])
            if len(rows) == r["totalCount"]:
                return rows
            if not r["items"]:
                break
        raise ValueError("partial response")

    accounts = pages("li_account")
    running = pages("campaign", statuses=["IN_PROGRESS"])
    rows = []
    details = []
    for i, a in enumerate(sorted(accounts, key=lambda v: v["id"]), 1):
        campaigns = [
            c for c in running if a["id"] in (c.get("campaignAccountIds") or [])
        ]
        owners = collections.Counter(owner(str(c["id"]), c["name"]) for c in campaigns)
        limits = a["accountLimits"]
        limit = limits.get(
            "connectioRequestLimit", limits.get("connectionRequestLimit")
        )
        rows.append(
            row(
                "seat_" + str(i),
                limit,
                "configured invitations/day",
                note=f"Active {a['isActive']}, authenticated {a['authIsValid']}, cooldown {a.get('connectionRequestCooldown')}. Active campaign count {a['activeCampaigns']}. Groups {dict(owners)}",
            )
        )
        details.append(
            dict(
                seat=i,
                operator=a["firstName"],
                campaigns=[c["name"] for c in campaigns],
            )
        )
    return rows, details


def cli(*args):
    out = subprocess.run(
        args, env=clean_env(), capture_output=True, text=True, check=True, timeout=40
    )
    return out.stdout


def github():
    r = json.loads(cli("gh", "api", "rate_limit"))["resources"]["core"]
    return [
        row(
            "core",
            r["remaining"],
            "API requests remaining",
            limit=r["limit"],
            used=r["used"],
            reset=dt.datetime.fromtimestamp(r["reset"], dt.timezone.utc).isoformat(),
        )
    ], []


def supabase():
    counts = collections.Counter(
        r["status"]
        for r in json.loads(cli("supabase", "projects", "list", "-o", "json"))
    )
    return [
        row(
            "projects", sum(counts.values()), "visible projects", note=str(dict(counts))
        )
    ], []


def gemini():
    info = cli("agy", "usage")
    rows = []
    for line in info.splitlines():
        if line.startswith("Gemini Models"):
            _, window, value, reset = line.split("\t")
            rows.append(
                row(
                    "weekly" if "Weekly" in window else "short",
                    int(value.strip("%")),
                    "percent remaining",
                    limit=100,
                    reset=reset,
                    note=window,
                )
            )
    if not rows:
        raise ValueError("unknown usage output")
    return rows, []


def login(seat):
    verify(seat)
    return [
        row(
            "subscription", 1, "signed-in seat", note="Remaining provider quota unknown"
        )
    ], []


def codex():
    """Ask the local CLI for account windows, without starting a turn."""
    import selectors
    import time

    verify("codex")
    messages = [
        dict(
            method="initialize",
            id=0,
            params=dict(clientInfo=dict(name="civilization", version="1.0")),
        ),
        dict(method="initialized"),
        dict(method="account/rateLimits/read", id=1, params={}),
    ]
    p = subprocess.Popen(
        ["codex", "app-server", "--listen", "stdio://"],
        env=clean_env(),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        bufsize=0,
    )
    results = {}
    deadline = time.monotonic() + 20
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(p.stdout, selectors.EVENT_READ)
            for msg in messages:
                p.stdin.write((json.dumps({"jsonrpc": "2.0", **msg}) + "\n").encode())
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
    rates = results[1]["rateLimits"]
    rows = []
    for k in ("primary", "secondary"):
        info = rates.get(k)
        if info:
            rows.append(
                row(
                    k,
                    100 - info["usedPercent"],
                    "percent remaining",
                    limit=100,
                    used=info["usedPercent"],
                    reset=dt.datetime.fromtimestamp(
                        info["resetsAt"], dt.timezone.utc
                    ).isoformat(),
                    note=str(info["windowDurationMins"]) + " minute window",
                )
            )
    if not rows:
        raise ValueError("unknown usage output")
    return rows, []


def account_activity(key, details):
    today = dt.datetime.now(dt.timezone.utc).date()
    for start in range(0, len(details), 8):
        batch = details[start : start + 8]
        dates = dict(
            start_date=str(today - dt.timedelta(days=7)),
            end_date=str(today - dt.timedelta(days=1)),
        )
        try:
            rows = read(
                "https://api.instantly.ai/api/v2/accounts/analytics/daily",
                "Bearer " + key,
                query=dict(dates, emails=",".join(d["inbox"] for d in batch)),
            )
            if not isinstance(rows, list) or any(
                r["email_account"] not in {d["inbox"] for d in batch} for r in rows
            ):
                raise ValueError()
            for d in batch:
                matches = [r for r in rows if r["email_account"] == d["inbox"]]
                d.update(
                    {
                        field: sum(r[field] for r in matches) if matches else None
                        for field in ("sent", "bounced")
                    }
                )
        except Exception:
            for d in batch:
                d.update(sent=None, bounced=None)
