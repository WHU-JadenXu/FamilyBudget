#!/usr/bin/env python3
"""FamilyBudget · 一次性演练。仅校验两行固定样本并查重，无入账操作。

Python 3.8+，只用标准库。以 UTF-8 JSON 经匿名管道传入，并关闭写端。
顶层仅含 case、rows 和 ticket。rows 是按图片顺序排列的两个数组，字段依次为
日期、时分、商户、方向、金额（两位小数）、大类、小类，均为字符串。
不要把凭证写入文件、命令行、环境变量或日志。仅在校验脚本 SHA-256 后运行。
"""
import json
import re
import sys
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

URL = "https://ehsuayzplakzhkkspoel.supabase.co/rest/v1/rpc/fb_record_ticket"
# Public project identifier, the same publishable key as the blank iOS shortcut.
PUBLISHABLE_KEY = "sb_publishable_BuyMLETatd3rI3T5HVV38A_45yQQO6a"
CASE = "FB-P1-7296"
SAMPLE = [
    ["2001-02-03", "12:06", "纸船面馆", "支出", "17.26", "餐饮", "午餐"],
    ["2001-02-03", "12:06", "松果食堂", "支出", "17.26", "餐饮", "午餐"],
]
MAX_INPUT = 2048
MAX_RESPONSE = 32768


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Stop(Exception):
    """Contains a fixed error label only."""


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def read_payload(stream):
    if stream.isatty():
        raise Stop("pipe_required")
    raw = stream.read(MAX_INPUT + 1)
    if len(raw) > MAX_INPUT:
        raise Stop("input_too_large")
    obj = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys)
    if not isinstance(obj, dict) or set(obj) != {"case", "rows", "ticket"}:
        raise Stop("invalid_fields")
    if obj["case"] != CASE or obj["rows"] != SAMPLE:
        raise Stop("sample_mismatch")
    token = obj["ticket"]
    if not isinstance(token, str) or not re.fullmatch(r"ft1_[0-9a-f]{32}", token):
        raise Stop("invalid_ticket")
    return token


def fixtures():
    return [
        dict(date=day, time=clock, merchant=merchant, type="expense",
             amount=amount, major=major, minor=minor)
        for day, clock, merchant, _, amount, major, minor in SAMPLE
    ]


def query(ticket, *, preview=False):
    # The caller can only choose between these two fixed request bodies.
    body = {"ticket": ticket, "op": "check", "items": []}
    if preview:
        body = {"ticket": ticket, "op": "preview", "items": fixtures()}
    req = Request(URL, method="POST", data=json.dumps(body).encode("ascii"), headers={
        "apikey": PUBLISHABLE_KEY, "Content-Type": "application/json",
        "Accept": "application/json", "Cache-Control": "no-store",
    })
    # Default HTTPS certificate validation, no cookies, redirects or retries.
    with build_opener(NoRedirect()).open(req, timeout=15) as res:
        if (res.status != 200 or res.geturl() != URL
                or res.headers.get_content_type() != "application/json"):
            raise Stop("unexpected_response")
        raw = res.read(MAX_RESPONSE + 1)
    if len(raw) > MAX_RESPONSE:
        raise Stop("response_too_large")
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys)
    if not isinstance(data, dict):
        raise Stop("unexpected_response")
    for label in ("denied", "used", "rate_limited", "invalid", "not_bookable"):
        if data.get("status") == label:
            raise Stop(label)
    return data


def check_ready(data):
    person = data.get("person")
    if data.get("status") != "ready" or not isinstance(person, str) or not person.strip():
        raise Stop("not_ready")
    # PostgreSQL output may have anywhere from zero to six fractional digits.
    text = data["expires"]
    fmt = "%Y-%m-%dT%H:%M:%S" + (".%f" if "." in text else "") + "%z"
    if datetime.strptime(text, fmt) <= datetime.now(timezone.utc):
        raise Stop("expired")
    allowed = data["categories"]["expense"]["餐饮"]
    if not isinstance(allowed, list) or "午餐" not in allowed:
        raise Stop("category_mismatch")


def run(stream):
    stage = "input"
    try:
        token = read_payload(stream)
        stage = "check"
        check_ready(query(token))
        stage = "preview"
        data = query(token, preview=True)
        if data.get("status") != "preview" or data.get("written") is not False:
            raise Stop("unverified_result")
        if data.get("rows") != ["new", "duplicate"]:
            raise Stop("unexpected_deduplication")
        return {"status": "pass", "check": "ready", "preview": ["new", "duplicate"],
                "written": False}
    except Stop as exc:
        reason = exc.args[0]
    except HTTPError as exc:
        reason = "http_" + str(exc.code)
        exc.close()
    except (URLError, TimeoutError, OSError):
        reason = "network_error"
    except Exception:
        # Never echo exception text, input, raw replies or member information.
        reason = "invalid_input" if stage == "input" else "unexpected_response"
    return {"status": "stop", "stage": stage, "reason": reason}


if __name__ == "__main__":
    if len(sys.argv) != 1:
        sys.exit("Use stdin only. No arguments accepted.")
    result = run(sys.stdin.buffer)
    print(json.dumps(result, separators=(",", ":")))
    sys.exit(0 if result["status"] == "pass" else 1)
