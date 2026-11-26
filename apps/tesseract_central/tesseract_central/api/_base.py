"""Shared API plumbing: correlation ids, JSON params, rate limiting, caps on inputs."""
from __future__ import annotations

import functools
import json

import frappe

from tesseract_central.utils import config
from tesseract_central.utils.common import TCRateLimited, TCValidationError, cache, throw

MAX_JSON_BYTES = 64 * 1024


def parse_json(value, name="payload", default=None):
    if value in (None, ""):
        return default
    if isinstance(value, (dict, list)):
        return value
    if len(value) > MAX_JSON_BYTES:
        throw(TCValidationError, f"{name} is too large.", field=name)
    try:
        return json.loads(value)
    except ValueError:
        throw(TCValidationError, f"{name} must be valid JSON.", field=name)


def rate_limit(bucket: str):
    """Fixed-window limiter keyed by user. Disabled in tests; fails open if Redis is unavailable."""
    if frappe.flags.in_test:
        return
    try:
        limit, seconds = config.rate_limit(bucket)
        c = cache()
        key = c.make_key(f"tc_rl:{bucket}:{frappe.session.user}")
        n = c.incr(key)
        if n == 1:
            c.expire(key, seconds)
        if n > limit:
            throw(TCRateLimited, "Too many requests. Please slow down.", retry_after=seconds)
    except TCRateLimited:
        raise
    except Exception:  # pragma: no cover
        return


def endpoint(methods=("GET", "POST"), *, bucket: str | None = None):
    """whitelist + correlation id + per-user rate limit (limits come from TC Settings). Mutations must pass methods=("POST",)."""

    def deco(fn):
        @frappe.whitelist(methods=list(methods))
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            frappe.local.tc_correlation_id = frappe.generate_hash(length=12)
            rate_limit(bucket or fn.__name__)
            return fn(*args, **kwargs)

        return wrapper

    return deco
