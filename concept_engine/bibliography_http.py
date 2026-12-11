"""Bounded provider retries and integrity-checked, short-lived checkpoints.

Only successful JSON responses are cached. Checkpoints retain their acquisition
time and never become new network observations when they are reused. Error
diagnostics contain neither request credentials nor untrusted response text.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

USER_AGENT = "KEUM-Bibliography-Audit/1.1 (research; github.com/kotenev/keum-3d-vr)"
MAX_CHECKPOINT_AGE = 6 * 60 * 60
RETRYABLE_STATUS = frozenset((408, 429, 500, 502, 503, 504))
SAFE_REASONS = frozenset(("requests_per_second", "broad_boolean_query", "wide_or_filter",
    "semantic_search", "first_dollar", "daily_budget", "usage_lookup_failed",
    "key_not_activated", "invalid_api_key", "not_enough_credits"))
SECRET_PARAMETERS = frozenset(("api_key", "api-key", "access_token", "token", "key"))
CROSSREF_FIELDS = ("DOI", "URL", "title", "subtitle", "author", "editor", "issued",
    "published", "published-print", "published-online", "publisher", "type", "container-title",
    "ISBN", "ISSN", "volume", "issue", "page", "article-number", "language", "link", "license")
CROSSREF_REPRESENTATION = "crossref-bibliographic-fields.v1"


def response_projection(url, data):
    """Keep the exact fields consumed by discovery; never persist abstracts.

    Crossref's select parameter cannot currently select ``language`` although
    that field is returned and already used in retained bibliographic metadata.
    The query/ranking therefore stay unchanged; the representation is explicitly
    projected locally and receives its own hash alongside the network hash.
    """
    parts = urllib.parse.urlsplit(url)
    query = urllib.parse.parse_qs(parts.query)
    if (parts.netloc == "api.crossref.org" and parts.path == "/works" and
            "query.bibliographic" in query and isinstance(data, dict) and
            isinstance(data.get("message"), dict) and isinstance(data["message"].get("items"), list)):
        output = {key: copy.deepcopy(data[key]) for key in ("status", "message-type", "message-version") if key in data}
        output["message"] = {key: copy.deepcopy(data["message"][key])
                             for key in ("total-results", "items-per-page", "query") if key in data["message"]}
        output["message"]["items"] = [
            {key: copy.deepcopy(row[key]) for key in CROSSREF_FIELDS if key in row}
            if isinstance(row, dict) else copy.deepcopy(row) for row in data["message"]["items"]]
        return output, CROSSREF_REPRESENTATION
    return data, "provider-json"


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def is_digest(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def public_url(url):
    parts = urllib.parse.urlsplit(url)
    if parts.username or parts.password:
        raise ValueError("Credentials in provider URL authority are not supported")
    query = [(key, value) for key, value in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
             if key.lower() not in SECRET_PARAMETERS]
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path,
                                   urllib.parse.urlencode(sorted(query)), ""))


def finite_number(value):
    try:
        number = float(value)
        return number if math.isfinite(number) and number >= 0 else None
    except (ValueError, TypeError, OverflowError):
        return None


def retry_after(value, now=None):
    """Interpret both HTTP delay-seconds and HTTP-date, without an upper clamp."""
    number = finite_number(value)
    if number is not None:
        return number
    if not isinstance(value, str):
        return None
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        return max(0.0, date.timestamp() - (time.time() if now is None else now))
    except (ValueError, TypeError, OverflowError):
        return None


def _http_error(error):
    # Never echo the body or exception URL: both may contain an API key.
    try:
        body = json.loads(error.read(8192))
        if not isinstance(body, dict):
            body = {}
    except (ValueError, OSError):
        body = {}
    reason = body.get("reason")
    if not isinstance(reason, str) or reason not in SAFE_REASONS:
        value = body.get("error")
        reason = value if isinstance(value, str) and value in SAFE_REASONS else None
    headers = error.headers or {}
    waits = [value for value in (retry_after(headers.get("Retry-After")),
                                 finite_number(body.get("retryAfter"))) if value is not None]
    return {"http_status": error.code, "reason": reason,
            "retry_after_seconds": max(waits) if waits else None,
            "reset_after_seconds": finite_number(headers.get("X-RateLimit-Reset")),
            "daily_remaining": finite_number(headers.get("X-RateLimit-Remaining")),
            "retryable": error.code in RETRYABLE_STATUS and reason not in
                         ("daily_budget", "not_enough_credits")}


def get_json(url, timeout=18, retries=4, *, max_elapsed=180, observer=None):
    """Return JSON or a safe structured error; never retry before Retry-After.

    A server-requested delay longer than the remaining budget is deferred, not
    shortened. Daily-budget exhaustion and permanent errors are not retried.
    ``observer`` receives one receipt including every failed network attempt.
    """
    if (finite_number(timeout) in (None, 0) or type(retries) is not int or retries < 0
            or finite_number(max_elapsed) in (None, 0)):
        raise ValueError("HTTP timeout/budget must be positive and retries non-negative")
    request_url = public_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    started = time.monotonic()
    history = []
    last = {"http_status": None, "reason": None, "retryable": True}
    stop = "retry_attempts_exhausted"
    for attempt in range(retries + 1):
        remaining = max_elapsed - (time.monotonic() - started)
        if remaining <= 0:
            stop = "retry_budget_exhausted"
            break
        try:
            with urllib.request.urlopen(req, timeout=min(timeout, remaining)) as response:
                data = json.load(response)
                # Reject NaN/Infinity and non-JSON values before recording them.
                response_digest = digest(data)
                receipt = {"url": request_url, "http_status": getattr(response, "status", 200), "source": "network",
                           "fetched_at_unix": time.time(), "response_sha256": response_digest,
                           "network_attempts": attempt + 1, "attempt_errors": history}
                if observer:
                    observer(receipt)
                return data
        except urllib.error.HTTPError as error:
            last = _http_error(error)
            last["error_type"] = "http_error"
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            last = {"http_status": None, "reason": None, "retryable": True,
                    "error_type": "timeout" if isinstance(error, TimeoutError) else "network_error"}
        except (ValueError, TypeError):
            last = {"http_status": None, "reason": None, "retryable": True,
                    "error_type": "invalid_json"}
        last["recorded_at_unix"] = time.time()
        history.append(copy.deepcopy(last))
        if not last["retryable"]:
            stop = "daily_budget_exhausted" if last.get("reason") in ("daily_budget", "not_enough_credits") else "non_retryable_error"
            break
        if attempt == retries:
            break
        requested = last.get("retry_after_seconds") or 0.0
        delay = max(requested, min(60.0, 2.0 ** (attempt + 1)))
        delay += random.uniform(0, min(1.0, delay * 0.1))
        if delay >= max_elapsed - (time.monotonic() - started):
            stop = "retry_budget_exhausted"
            break
        history[-1]["wait_seconds"] = delay
        # A long server delay must not become one uninterruptible sleep.
        while delay > 0:
            interval = min(60.0, delay)
            time.sleep(interval)
            delay -= interval
    detail = {**last, "url": request_url, "source": "network_error",
              "network_attempts": len(history), "attempt_errors": history, "stop_reason": stop,
              "recorded_at_unix": time.time()}
    if observer:
        observer(detail)
    status = last.get("http_status")
    return {"_error": "HTTP Error " + str(status) if status else last.get("error_type", stop),
            "_http": detail}


class JsonSession:
    """Resume exact public queries for at most six hours, preserving provenance."""

    def __init__(self, directory=None, *, max_age=MAX_CHECKPOINT_AGE, max_seconds=1800,
                 timeout=30, retries=4, request_budget=180):
        if (finite_number(max_age) in (None, 0) or max_age > MAX_CHECKPOINT_AGE
                or finite_number(max_seconds) in (None, 0)):
            raise ValueError("Checkpoint age must be 0..21600 seconds and budget positive")
        self.directory = Path(directory) if directory is not None else None
        self.max_age = max_age
        self.deadline = time.monotonic() + max_seconds
        self.timeout, self.retries, self.request_budget = timeout, retries, request_budget
        self.receipts = []
        self.blocked_origins = {}

    def _cache_path(self, url):
        return self.directory / (hashlib.sha256(url.encode("utf-8")).hexdigest() + ".json")

    def _load(self, url):
        if self.directory is None:
            return None
        try:
            entry = json.loads(self._cache_path(url).read_text(encoding="utf-8"))
            if not isinstance(entry, dict) or not isinstance(entry.get("receipt"), dict):
                return None
            receipt = entry["receipt"]
            data = entry["response"]
            acquired = finite_number(receipt.get("fetched_at_unix"))
            age = time.time() - acquired if acquired is not None else -1
            projected, representation = response_projection(url, data)
            if (entry.get("schema") != "keum.bibliography.http-checkpoint.v2" or
                    receipt.get("url") != url or receipt.get("http_status") != 200 or
                    not 0 <= age <= self.max_age or receipt.get("response_sha256") != digest(data) or
                    not is_digest(receipt.get("network_response_sha256")) or
                    receipt.get("representation") != representation or projected != data or
                    isinstance(data, dict) and "_error" in data):
                return None
            return data, {**receipt, "source": "checkpoint", "checkpoint_age_seconds": age,
                          "checkpoint_max_age_seconds": self.max_age,
                          "network_attempts": 0, "attempt_errors": [],
                          "original_network_attempts": receipt.get("network_attempts")}
        except (OSError, ValueError, TypeError, KeyError):
            return None

    def _save(self, data, receipt):
        if self.directory is None or isinstance(data, dict) and "_error" in data:
            return
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self._cache_path(receipt["url"])
        temporary = path.with_suffix(".tmp")
        document = {"schema": "keum.bibliography.http-checkpoint.v2", "receipt": receipt, "response": data}
        temporary.write_text(canonical_json(document) + "\n", encoding="utf-8")
        os.replace(temporary, path)

    def get_json(self, url, timeout=None):
        clean_url = public_url(url)
        cached = self._load(clean_url)
        if cached is not None:
            data, receipt = cached
            self.receipts.append(receipt)
            return data
        origin = urllib.parse.urlsplit(url).netloc
        remaining = self.deadline - time.monotonic()
        if origin in self.blocked_origins or remaining <= 0:
            cause = self.blocked_origins.get(origin, {})
            detail = {"url": clean_url, "source": "deferred", "network_attempts": 0,
                      "recorded_at_unix": time.time(),
                      "http_status": cause.get("http_status"), "retryable": True,
                      "reason": cause.get("reason"), "retry_after_seconds": cause.get("retry_after_seconds"),
                      "stop_reason": "provider_circuit_open" if cause else "run_budget_exhausted"}
            self.receipts.append(detail)
            return {"_error": detail["stop_reason"], "_http": detail}
        observed = []
        data = get_json(url, timeout=timeout or self.timeout, retries=self.retries,
                        max_elapsed=min(self.request_budget, remaining), observer=observed.append)
        receipt = observed[-1]
        self.receipts.append(receipt)
        if isinstance(data, dict) and "_error" in data:
            # Avoid 48 repeated bursts during an outage. Deferred requests remain
            # explicit failures; the next invocation resumes after the outage.
            if receipt.get("http_status") in (429, 503) or receipt.get("stop_reason") == "retry_budget_exhausted":
                self.blocked_origins[origin] = receipt
        else:
            data, representation = response_projection(clean_url, data)
            receipt["network_response_sha256"] = receipt["response_sha256"]
            receipt["response_sha256"] = digest(data)
            receipt["representation"] = representation
            self._save(data, receipt)
        return data

    def reject_last_response(self):
        """A 200 response rejected by the provider parser must not poison resume."""
        if not self.receipts:
            return
        receipt = self.receipts[-1]
        receipt["payload_validation"] = "rejected"
        if self.directory is not None:
            self._cache_path(receipt["url"]).unlink(missing_ok=True)

    def summary(self):
        return {"network_attempts": sum(r.get("network_attempts", 0) for r in self.receipts),
                "network_successes": sum(r.get("source") == "network" for r in self.receipts),
                "checkpoint_hits": sum(r.get("source") == "checkpoint" for r in self.receipts),
                "deferred_calls": sum(r.get("source") == "deferred" for r in self.receipts),
                "checkpoint_max_age_seconds": self.max_age}
