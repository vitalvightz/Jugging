"""OpenAI Responses API (no SDK) with a spending ledger that enforces the monthly cap before every call."""
import json
import os
import random
import time
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.request import Request, urlopen

URL = "https://api.openai.com/v1/responses"


class BudgetExceeded(Exception):
    """Spending this call could pass the cap. Research stops; standards never drop."""


class Ledger:
    """Actual spend per call in sourcing.db (USD, computed from the usage OpenAI returns)."""

    def __init__(self, db, config, clock=None):
        self.db, self.config = db, config
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.cap = config["monthly_cap_gbp"] * config["usd_per_gbp"]

    def month(self, kind=None):
        start = self.clock().strftime("%Y-%m-01")
        sql = "SELECT COALESCE(SUM(usd), 0) FROM spend WHERE at >= ?" + (" AND kind = ?" if kind else "")
        return self.db.execute(sql, (start, kind) if kind else (start,)).fetchone()[0]

    def check(self, worst_case, web_search=False):
        if self.month() + worst_case > self.cap:
            raise BudgetExceeded(f"monthly cap ${self.cap:.2f} reached (${self.month():.4f} spent)")
        if web_search and self.month("web_search") + worst_case > self.cap * self.config["web_search_share"]:
            raise BudgetExceeded("web search share of the monthly cap reached")

    def record(self, kind, usd, detail):
        self.db.execute("INSERT INTO spend VALUES (?,?,?,?)",
                        (self.clock().isoformat(timespec="seconds"), kind, usd, json.dumps(detail)))


class OpenAI:
    def __init__(self, config, ledger, post=None, key=None):
        self.config, self.ledger = config, ledger
        self.key = key or os.environ.get("OPENAI_API_KEY", "")
        self.post = post or self._post
        self.calls = 0

    def _post(self, body):
        if not self.key:
            raise RuntimeError("OPENAI_API_KEY is not set")
        data = json.dumps(body).encode()
        headers = {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"}
        for attempt in range(4):
            try:
                with urlopen(Request(URL, data=data, headers=headers, method="POST"), timeout=240) as response:
                    return json.load(response)
            except HTTPError as exc:
                if exc.code not in (429, 500, 502, 503, 504) or attempt == 3:
                    raise
                time.sleep(float(exc.headers.get("Retry-After") or 2 ** attempt) + random.uniform(0, 1))

    def cost(self, usage, searches):
        p = self.config["prices"]
        cached = (usage.get("input_tokens_details") or {}).get("cached_tokens", 0)
        fresh = usage.get("input_tokens", 0) - cached
        return (fresh * p["input"] + cached * p["cached_input"] + usage.get("output_tokens", 0) * p["output"]) / 1e6 \
            + searches * p["web_search_call"]

    def ask(self, instructions, prompt, name, schema, web_search=False):
        """Return (parsed JSON, URLs the search returned). Raises BudgetExceeded before spending."""
        p, c = self.config["prices"], self.config
        worst = (len(instructions) + len(prompt)) / 3 * p["input"] / 1e6 + c["max_output_tokens"] * p["output"] / 1e6
        if web_search:
            worst += 3 * p["web_search_call"] + 20_000 * p["input"] / 1e6
        self.ledger.check(worst, web_search)
        body = {"model": c["model"], "instructions": instructions, "input": prompt,
                "reasoning": {"effort": c["reasoning_effort"]}, "max_output_tokens": c["max_output_tokens"],
                "text": {"format": {"type": "json_schema", "name": name, "schema": schema, "strict": True}}}
        if web_search:
            body["tools"] = [{"type": "web_search", "user_location": {"type": "approximate"}}]
            body["include"] = ["web_search_call.action.sources"]
        self.calls += 1
        response = self.post(body)
        searches = sum(1 for o in response.get("output", []) if o.get("type") == "web_search_call")
        usd = self.cost(response.get("usage") or {}, searches)
        self.ledger.record("web_search" if web_search else "analysis", usd,
                           {"name": name, "usage": response.get("usage"), "searches": searches})
        return parse(response)


def parse(response):
    if response.get("status") not in (None, "completed"):
        raise RuntimeError(f"OpenAI response {response.get('status')}: {response.get('incomplete_details')}")
    text, urls = "", set()
    for item in response.get("output", []):
        if item.get("type") == "web_search_call":
            urls.update(s["url"] for s in (item.get("action") or {}).get("sources") or [] if s.get("url"))
        if item.get("type") == "message":
            for part in item.get("content", []):
                if part.get("type") == "output_text":
                    text += part.get("text", "")
                    urls.update(a["url"] for a in part.get("annotations") or []
                                if a.get("type") == "url_citation" and a.get("url"))
    return json.loads(text), urls
