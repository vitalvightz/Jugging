"""OpenAI Responses API calls with web search and strict JSON output (no SDK dependency)."""
import json
import os
import random
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

URL = "https://api.openai.com/v1/responses"


class BudgetExceeded(Exception):
    """The run's OpenAI call budget is spent."""


class OpenAI:
    """One Responses call per `ask`. Tests replace `post` with a fake."""

    def __init__(self, model, budget, post=None, key=None):
        self.model, self.budget, self.calls = model, budget, 0
        self.key = key or os.environ.get("OPENAI_API_KEY", "")
        self.post = post or self._post

    def _post(self, body):
        if not self.key:
            raise RuntimeError("OPENAI_API_KEY is not set")
        data = json.dumps(body).encode()
        headers = {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"}
        for attempt in range(4):
            try:
                with urlopen(Request(URL, data=data, headers=headers, method="POST"), timeout=180) as response:
                    return json.load(response)
            except HTTPError as exc:
                if exc.code not in (429, 500, 502, 503, 504) or attempt == 3:
                    raise
                time.sleep(float(exc.headers.get("Retry-After") or 2 ** attempt) + random.uniform(0, 1))

    def ask(self, instructions, prompt, schema_name, schema, country=None):
        """Return (parsed JSON, set of URLs the web search actually returned or cited)."""
        if self.calls >= self.budget:
            raise BudgetExceeded(f"{self.calls} OpenAI calls used")
        self.calls += 1
        location = {"type": "approximate"}
        if country:
            location["country"] = country
        body = {
            "model": self.model,
            "instructions": instructions,
            "input": prompt,
            "tools": [{"type": "web_search", "user_location": location}],
            "include": ["web_search_call.action.sources"],
            "text": {"format": {"type": "json_schema", "name": schema_name, "schema": schema, "strict": True}},
        }
        return parse(self.post(body))


def parse(response):
    text, urls = "", set()
    for item in response.get("output", []):
        if item.get("type") == "web_search_call":
            for source in (item.get("action") or {}).get("sources") or []:
                if source.get("url"):
                    urls.add(source["url"])
        if item.get("type") == "message":
            for part in item.get("content", []):
                if part.get("type") == "output_text":
                    text += part.get("text", "")
                    for note in part.get("annotations") or []:
                        if note.get("type") == "url_citation" and note.get("url"):
                            urls.add(note["url"])
    if response.get("status") not in (None, "completed"):
        raise RuntimeError(f"OpenAI response {response.get('status')}: {response.get('incomplete_details')}")
    return json.loads(text), urls
