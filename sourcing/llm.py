"""OpenAI Responses API (no SDK) with a spending ledger that enforces the monthly cap before every call."""
import json
import os
import random
import time
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.request import Request, urlopen

URL = "https://api.openai.com/v1/responses"


class Incomplete(RuntimeError):
    """The model ran out of output tokens. Paid for, but unusable: the caller retries smaller."""


class BudgetExceeded(Exception):
    """Spending this call could pass the cap. Research stops; standards never drop."""


class Ledger:
    """Actual spend per call in sourcing.db (USD, computed from the usage OpenAI returns)."""

    def __init__(self, db, config, clock=None):
        self.db, self.config = db, config
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.cap = config["monthly_cap_gbp"] * config["usd_per_gbp"]

    def month(self):
        start = self.clock().strftime("%Y-%m-01")
        return self.db.execute("SELECT COALESCE(SUM(usd), 0) FROM spend WHERE at >= ?", (start,)).fetchone()[0]

    def check(self, worst_case):
        if self.month() + worst_case > self.cap:
            raise BudgetExceeded(f"monthly cap ${self.cap:.2f} reached (${self.month():.4f} spent)")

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

    def cost(self, usage):
        p = self.config["prices"]
        cached = (usage.get("input_tokens_details") or {}).get("cached_tokens", 0)
        fresh = usage.get("input_tokens", 0) - cached
        return (fresh * p["input"] + cached * p["cached_input"] + usage.get("output_tokens", 0) * p["output"]) / 1e6

    def ask(self, instructions, prompt, name, schema):
        """Return the parsed JSON. Raises BudgetExceeded before spending."""
        p, c = self.config["prices"], self.config
        worst = (len(instructions) + len(prompt)) / 3 * p["input"] / 1e6 + c["max_output_tokens"] * p["output"] / 1e6
        self.ledger.check(worst)
        body = {"model": c["model"], "instructions": instructions, "input": prompt,
                "reasoning": {"effort": c["reasoning_effort"]}, "max_output_tokens": c["max_output_tokens"],
                "text": {"format": {"type": "json_schema", "name": name, "schema": schema, "strict": True}}}
        self.calls += 1
        response = self.post(body)
        usd = self.cost(response.get("usage") or {})
        self.ledger.record("analysis", usd, {"name": name, "usage": response.get("usage")})
        return parse(response)


def parse(response):
    if (response.get("incomplete_details") or {}).get("reason") == "max_output_tokens":
        raise Incomplete("max_output_tokens")
    if response.get("status") not in (None, "completed"):
        raise RuntimeError(f"OpenAI response {response.get('status')}: {response.get('incomplete_details')}")
    text = "".join(part.get("text", "") for item in response.get("output", []) if item.get("type") == "message"
                   for part in item.get("content", []) if part.get("type") == "output_text")
    return json.loads(text)
