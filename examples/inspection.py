#!/usr/bin/env python3
"""Fail-safe candy inspection with persistent alerts; priority changes are opt-in."""
import argparse
import hashlib
import os
import tempfile
from pathlib import Path
import fnmatch
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from notifications import NoRedirect, notify

CPA_URL = os.environ.get("CPA_URL", "")
MANAGEMENT_KEY = os.environ.get("CPA_MANAGEMENT_KEY", "")
MODEL = os.environ.get("CPA_MODEL", "gpt-6.1-sol")
EFFORT = os.environ.get("CPA_EFFORT", "low")
INCLUDE = [x.strip() for x in os.environ.get("CPA_INCLUDE", "codex-*").split(",") if x.strip()]
EXCLUDE = [x.strip() for x in os.environ.get("CPA_EXCLUDE", "").split(",") if x.strip()]
SKIP_FREE = True                     # 跳过已识别的 Free 订阅；订阅未知时仍测试
ADJUST_PRIORITY = os.environ.get("CPA_ADJUST_PRIORITY", "false").lower() == "true"
DEGRADED_PRIORITY = 0                # 降智账号的 priority
NORMAL_PRIORITY = 99                 # 正常账号的 priority
RECOVERY_DELAY_SECONDS = 240         # 降智账号首测答对后，复测前等待的秒数
STATE_PATH = Path(os.environ.get("CPA_INSPECTION_STATE", str(Path(__file__).with_name("inspection-state.json"))))
BATCH_SIZE = 6
OPENER = urllib.request.build_opener(NoRedirect())
MAX_WAIT_MINUTES = 30                # 每轮测试完成的等待上限（分钟）

PLUGIN = "/plugins/cpa-codex-candy-eval"


def api(method, path, body=None):
    request = urllib.request.Request(
        CPA_URL.rstrip("/") + "/v0/management" + path,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + MANAGEMENT_KEY, "Content-Type": "application/json"},
    )
    try:
        with OPENER.open(request, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"CPA 请求失败（HTTP {error.code}）") from None
    except urllib.error.URLError:
        raise RuntimeError("CPA 连接失败") from None


def account_key(c):
    return hashlib.sha256(json.dumps([MODEL, EFFORT, c["id"]]).encode()).hexdigest()


def label(c):
    if os.environ.get("CPA_NOTIFY_NAMES", "false").lower() == "true":
        return c["name"]
    return "账号 #" + account_key(c)[:12]


def read_observed():
    try:
        with STATE_PATH.open(encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict) or any(v not in ("normal", "degraded") for v in data.values()):
        raise ValueError("invalid inspection state")
    return data


def save_observed(observed):
    # Atomic replacement; only the current user's process may read the snapshot.
    with tempfile.NamedTemporaryFile("w", dir=STATE_PATH.parent, encoding="utf-8", delete=False) as f:
        tmp = f.name
        try:
            json.dump(observed, f)
            f.flush()
            os.fsync(f.fileno())
            f.close()
            os.replace(tmp, STATE_PATH)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)


def state():
    return {c["id"]: c for c in api("GET", PLUGIN + "/state")["credentials"]}


def is_free(c):
    return SKIP_FREE and str(c.get("plan_type", "")).strip().lower() == "free"


def available(c):
    return c is not None and not c.get("disabled") and not c.get("unavailable") and not c.get("running")


def matches(c, patterns):
    return any(fnmatch.fnmatchcase(c.get(key, ""), pattern)
               for key in ("name", "email") for pattern in patterns)


def run_candy(accounts, runs):
    answers = {}
    for offset in range(0, len(accounts), BATCH_SIZE):
        answers.update(run_candy_batch(accounts[offset:offset+BATCH_SIZE], runs))
    return answers


def run_candy_batch(accounts, runs):
    """按凭证 ID 测试，只返回本轮完整、有效的答题结果。"""
    before = state()
    eligible = [c for c in accounts if available(before.get(c["id"])) and not is_free(before[c["id"]])]
    answers = {c["id"]: None for c in accounts}
    if not eligible:
        return answers
    known = {c["id"]: {r["id"] for r in before[c["id"]]["candies"]} for c in eligible}
    options = {"model": MODEL.strip(), "effort": EFFORT.strip(), "runs": runs}
    run = api("POST", PLUGIN + "/candy/run", {**options, "credential_ids": [c["id"] for c in eligible]})
    phase = "首测" if runs == 1 else "复测"
    print(f"  {phase}：{run['started']} 个账号，每个账号 {runs} 次")

    deadline = time.monotonic() + MAX_WAIT_MINUTES * 60
    while True:
        time.sleep(15)
        after = state()
        if not any((after.get(c["id"], {}).get("running") or {}).get("test") == "candy" for c in eligible):
            break
        if time.monotonic() > deadline:
            raise RuntimeError(f"等待{phase}完成超时")

    for c in eligible:
        records = [r for r in after.get(c["id"], {}).get("candies", [])
                   if r["id"] not in known[c["id"]]
                   and r.get("model") == options["model"] and r.get("effort") == options["effort"]]
        if len(records) == runs and all(r["status"] in ("correct", "wrong") for r in records):
            answers[c["id"]] = [r["status"] == "correct" for r in records]
    return answers


def inspect(accounts, observed):
    first = run_candy(accounts, 1)
    decisions = {}
    groups = {"degraded": [], "normal": []}
    for c in accounts:
        answers = first[c["id"]]
        reason = "无有效结论" if answers is None else ("首测答对" if answers[0] else "首测答错")
        decisions[c["id"]] = (reason, None)
        if answers is None:
            continue
        previous = observed.get(account_key(c))
        if previous is None:
            previous = ("degraded" if ADJUST_PRIORITY and c["source"] == "auth_files"
                        and c["priority"] == DEGRADED_PRIORITY else "normal")
        if previous == "degraded" and answers[0]:
            groups["normal"].append(c)
        elif previous == "normal" and not answers[0]:
            groups["degraded"].append(c)
        elif account_key(c) not in observed:
            observed[account_key(c)] = previous

    for target, group in groups.items():
        if not group:
            continue
        correct = target == "normal"
        if correct:
            print(f"  恢复确认：{len(group)} 个账号，等待 {RECOVERY_DELAY_SECONDS} 秒后复测")
            time.sleep(RECOVERY_DELAY_SECONDS)
        repeated = run_candy(group, 2)
        for c in group:
            answers = repeated[c["id"]]
            if answers is None:
                decisions[c["id"]] = ("复测无有效结论", None)
            elif answers == [correct, correct]:
                decisions[c["id"]] = ("三次均答对" if correct else "三次均答错", target)
            else:
                decisions[c["id"]] = ("三次答题结果不一致", None)
    return decisions


def main():
    parsed = urllib.parse.urlsplit(CPA_URL)
    if (not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment
            or not MANAGEMENT_KEY or (parsed.scheme != "https" and not
                (parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost", "::1")))):
        raise ValueError("CPA_URL must be HTTPS or loopback HTTP; CPA_MANAGEMENT_KEY is required")
    observed = read_observed()
    scoped = [c for c in state().values()
              if (not INCLUDE or matches(c, INCLUDE)) and not matches(c, EXCLUDE)]
    accounts = [c for c in scoped if available(c) and not is_free(c)]
    free_count = sum(is_free(c) for c in scoped)
    print(f"{time.strftime('%F %T')} 糖果巡检 · {MODEL}：{len(accounts)} 个账号，跳过 {free_count} 个 Free 账号")
    decisions = inspect(accounts, observed)
    all_delivered = True
    for target, priority, old_priority, title in (
        ("degraded", DEGRADED_PRIORITY, NORMAL_PRIORITY, "连续三次答错"),
        ("normal", NORMAL_PRIORITY, DEGRADED_PRIORITY, "连续三次答对（恢复）"),
    ):
        changed = [c for c in accounts if decisions[c["id"]][1] == target]
        if not changed:
            continue
        lines = []
        current = state() if ADJUST_PRIORITY else {}
        for c in changed:
            status = "仅检测，未修改 priority"
            if (ADJUST_PRIORITY and c["source"] == "auth_files" and
                    c["priority"] == old_priority and available(current.get(c["id"])) and
                    not is_free(current[c["id"]]) and current[c["id"]]["name"] == c["name"] and
                    current[c["id"]]["priority"] == old_priority):
                api("PATCH", "/auth-files/fields", {"name": c["name"], "priority": priority})
                status = f"priority {old_priority} → {priority}"
            lines.append(f"- {label(c)}：{status}")
        delivered = notify("CPA 巡检：" + title, f"模型：{MODEL} ({EFFORT})\n" + "\n".join(lines))
        if delivered:
            for c in changed:
                observed[account_key(c)] = target
        else:
            all_delivered = False
    for c in accounts:
        print(f"  {label(c)}：{decisions[c['id']][0]}")
    save_observed(observed)
    return all_delivered


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--test-notification", action="store_true", help="发送无账号信息的测试通知，不访问 CPA")
    args = parser.parse_args()
    try:
        ok = notify("CPA 巡检：通知测试", "测试成功不代表 CPA 已连接或模型已验证。") if args.test_notification else main()
    except Exception as exc:
        print(f"巡检失败（{type(exc).__name__}）；未输出敏感错误详情。")
        raise SystemExit(1) from None
    raise SystemExit(0 if ok else 1)
