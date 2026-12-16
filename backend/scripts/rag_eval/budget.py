"""Persist a reservation before EVERY outbound attempt, including SDK retries."""

import hashlib
import json
import math
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from pathlib import Path

import httpx


class BudgetStopped(RuntimeError):
    pass


_request_context: ContextVar[dict | None] = ContextVar("rag_eval_budget_request", default=None)


def confirmed_allocation(allocation: dict) -> tuple[dict, Decimal]:
    try:
        limits = {name: Decimal(str(allocation[name])) for name in ("baseline", "candidate")}
        total = Decimal(str(allocation["total"]))
        at = datetime.fromisoformat(allocation["confirmed_at"])
        if (
            not allocation.get("confirmed_by")
            or not allocation.get("authorization")
            or at.tzinfo is None
            or at > datetime.now(UTC)
            or not total.is_finite()
            or total <= 0
            or any(not v.is_finite() or not 0 < v <= total for v in limits.values())
            or (total != 10 and not allocation.get("previous_ledger_sha256"))
        ):
            raise ValueError("Invalid confirmed budget allocation")
        return limits, total
    except (KeyError, TypeError, InvalidOperation) as exc:
        raise ValueError("Invalid confirmed budget allocation") from exc


@contextmanager
def request_context(
    case_id: str | None, phase: str, *, source_id: str | None = None
) -> Iterator[None]:
    value = {"case_id": case_id, "phase": phase}
    if source_id is not None:
        value["source_id"] = source_id
    token = _request_context.set(value)
    try:
        yield
    finally:
        _request_context.reset(token)


class Ledger:
    def __init__(
        self,
        path: Path,
        quote: dict,
        limit: float,
        *,
        batch: str | None = None,
        run_id: str | None = None,
    ):
        if (
            quote.get("currency") != "CNY"
            or quote.get("verified") is not True
            or not isinstance(quote.get("source_urls"), list)
            or not quote.get("source_urls")
            or any(
                not isinstance(url, str) or not url.startswith("https://")
                for url in quote["source_urls"]
            )
        ):
            raise ValueError("Verified CNY prices, source URLs and request bounds are required")
        token_bound = quote.get("token_bound", {})
        if not isinstance(token_bound, dict):
            raise ValueError("Verified token-bound metadata is required")
        try:
            multiplier = Decimal(str(token_bound.get("max_tokens_per_utf8_byte", "NaN")))
        except InvalidOperation as exc:
            raise ValueError("Invalid UTF-8 token-bound multiplier") from exc
        framing = token_bound.get("framing_tokens")
        if (
            token_bound.get("method") != "utf8_bytes_plus_framing"
            or token_bound.get("verified") is not True
            or not multiplier.is_finite()
            or multiplier < 1
            or multiplier > 8
            or type(framing) is not int
            or not 0 <= framing <= 4096
        ):
            raise ValueError("A vendor-verified input-token upper-bound method is required")
        models = quote.get("models")
        if not isinstance(models, dict) or not models:
            raise ValueError("Verified prices for every requested model are required")
        for name, rates in models.items():
            if not isinstance(name, str) or not isinstance(rates, dict):
                raise ValueError("Malformed model price entry")
            if type(rates.get("input_token_cap")) is not int or rates["input_token_cap"] < 1:
                raise ValueError(f"Invalid verified input token cap for model {name}")
            try:
                price_values = (
                    Decimal(str(rates["input_per_million"])),
                    Decimal(str(rates["output_per_million"])),
                )
            except (KeyError, InvalidOperation) as exc:
                raise ValueError(f"Invalid verified prices for model {name}") from exc
            if any(not value.is_finite() or value < 0 for value in price_values):
                raise ValueError(f"Invalid verified prices for model {name}")
        verified_on = date.fromisoformat(quote["verified_on"])
        if not 0 <= (datetime.now(timezone(timedelta(hours=8))).date() - verified_on).days <= 7:
            raise ValueError("Recheck prices: verification must be within seven days")
        if batch not in {None, "baseline", "candidate"}:
            raise ValueError("Budget batch must be baseline or candidate")
        self.batch_limits = None
        self.total_limit = Decimal(10) if batch else Decimal(str(limit))
        allocation = quote.get("budget_allocation")
        if allocation is not None:
            self.batch_limits, self.total_limit = confirmed_allocation(allocation)
        ceiling = self.batch_limits[batch] if self.batch_limits and batch else Decimal(5)
        if not math.isfinite(limit) or not 0 < Decimal(str(limit)) <= ceiling:
            raise ValueError("Batch budget exceeds the confirmed allocation")
        self.path, self.quote, self.limit = path, quote, Decimal(str(limit))
        self.stored_limit = (
            self.batch_limits["baseline"] if self.batch_limits and batch else self.limit
        )
        if self.batch_limits and batch and self.limit != ceiling:
            raise ValueError("Use the exact confirmed batch allocation")
        self.batch = batch
        self.run_id = run_id
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.entries = (
            json.loads(path.read_text(encoding="utf-8"))["entries"] if path.exists() else []
        )
        self.allocation_revisions = []
        if path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            if (
                saved["quote"] != quote
                or Decimal(str(saved["limit_cny"])) != self.stored_limit
                or saved.get("shared", False) != bool(batch)
            ):
                raise ValueError("Resume requires unchanged quote and budget")
            self.allocation_revisions = saved.get("allocation_revisions", [])

    @contextmanager
    def locked(self):
        # Atomic fail-closed interprocess lock, including independent run directories.
        lock = self.path.with_suffix(self.path.suffix + ".lock")
        try:
            stream = lock.open("x")
        except FileExistsError:
            raise BudgetStopped("Budget ledger is busy or has an unreconciled lock")
        try:
            with stream:
                if self.path.exists():
                    saved = json.loads(self.path.read_text(encoding="utf-8"))
                    if (
                        saved["quote"] != self.quote
                        or saved["limit_cny"] != str(self.stored_limit)
                        or saved.get("shared", False) != bool(self.batch)
                        or Decimal(saved.get("total_limit_cny", str(self.total_limit)))
                        != self.total_limit
                    ):
                        raise BudgetStopped("Shared ledger metadata changed")
                    self.entries = saved["entries"]
                    self.allocation_revisions = saved.get("allocation_revisions", [])
                for entry in self.entries:
                    amount = Decimal(entry["occupied_cny"])
                    if not amount.is_finite() or amount < 0:
                        raise BudgetStopped("Invalid occupied budget")
                yield
        finally:
            lock.unlink()

    def persist(self):
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(
                {
                    "quote": self.quote,
                    "limit_cny": str(self.stored_limit),
                    **(
                        {"batch_limits_cny": {k: str(v) for k, v in self.batch_limits.items()}}
                        if self.batch_limits and self.batch
                        else {}
                    ),
                    "shared": bool(self.batch),
                    "total_limit_cny": str(self.total_limit),
                    **(
                        {"allocation_revisions": self.allocation_revisions}
                        if self.allocation_revisions
                        else {}
                    ),
                    "entries": self.entries,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        temporary.replace(self.path)

    def revise_allocation(self, allocation: dict, evidence_dir: Path) -> None:
        """Explicit migration; never resets entries, prices or unknown reservations."""
        import copy

        limits, total = confirmed_allocation(allocation)
        if not self.batch or not self.path.is_file():
            raise ValueError("Revision requires an existing shared ledger")
        with self.locked():
            before_bytes = self.path.read_bytes()
            previous_hash = hashlib.sha256(before_bytes).hexdigest()
            if allocation.get("previous_ledger_sha256") != previous_hash:
                raise ValueError("Budget revision does not reference the current ledger")
            used = sum(Decimal(e["occupied_cny"]) for e in self.entries)
            if total < used or any(
                limits[name]
                < sum(Decimal(e["occupied_cny"]) for e in self.entries if e.get("batch") == name)
                for name in limits
            ):
                raise ValueError("Revision cannot discard occupied reservations")
            evidence_dir.mkdir(parents=True, exist_ok=True)
            with (evidence_dir / "budget-before-revision.json").open("xb") as stream:
                stream.write(before_bytes)
            old_quote = copy.deepcopy(self.quote)
            self.quote = {**self.quote, "budget_allocation": copy.deepcopy(allocation)}
            self.batch_limits, self.total_limit = limits, total
            self.limit, self.stored_limit = limits[self.batch], limits["baseline"]
            self.allocation_revisions.append(
                {
                    "previous_ledger_sha256": previous_hash,
                    "previous_quote": old_quote,
                    "allocation": copy.deepcopy(allocation),
                }
            )
            self.persist()
            with (evidence_dir / "budget-after-revision.json").open("xb") as stream:
                stream.write(self.path.read_bytes())

    def reserve(self, body: dict, request_meta: dict | None = None) -> int:
        with self.locked():
            return self._reserve(body, request_meta)

    def _reserve(self, body: dict, request_meta: dict | None = None) -> int:
        if any(
            e["status"] in {"usage_exceeded_bound", "usage_invalid"}
            or (
                e["status"] == "budget_stopped" and (not self.batch or e.get("batch") == self.batch)
            )
            for e in self.entries
        ):
            raise BudgetStopped("Budget ledger is stopped; reconcile before another batch")
        model = body.get("model")
        rates = self.quote["models"].get(model)
        if rates is None:
            self.stop("No verified price for requested/fallback model")
        cap_value = rates.get("input_token_cap")
        if type(cap_value) is not int or cap_value <= 0:
            raise ValueError("Input token cap must be a positive verified integer")
        cap = cap_value
        serialized = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
        bound = self.quote["token_bound"]
        input_bound = (
            int(
                (
                    Decimal(len(serialized)) * Decimal(str(bound["max_tokens_per_utf8_byte"]))
                ).to_integral_value(rounding=ROUND_CEILING)
            )
            + bound["framing_tokens"]
        )
        if cap <= 0 or input_bound > cap:
            self.stop("Request exceeds verified input reservation bound")
        output_value = body.get("max_tokens", 0)
        if type(output_value) is not int:
            raise ValueError("Output token bound must be an integer")
        output = output_value
        if "messages" in body and output <= 0:
            self.stop("Output bound is required")
        input_rate, output_rate = (
            Decimal(str(rates["input_per_million"])),
            Decimal(str(rates["output_per_million"])),
        )
        if (
            input_rate < 0
            or output_rate < 0
            or not input_rate.is_finite()
            or not output_rate.is_finite()
        ):
            raise ValueError("Invalid price")
        reserve = (input_bound * input_rate + output * output_rate) / 1_000_000
        used = sum(
            Decimal(e["occupied_cny"])
            for e in self.entries
            if not self.batch or e.get("batch") == self.batch
        )
        total = sum(Decimal(e["occupied_cny"]) for e in self.entries)
        if used + reserve > self.limit or (self.batch and total + reserve > self.total_limit):
            self.stop("Batch budget exhausted; unknown usage reservations remain occupied")
        self.entries.append(
            {
                "model": model,
                "batch": self.batch,
                "run_id": self.run_id,
                **(
                    request_meta
                    or _request_context.get()
                    or {"case_id": None, "phase": "unattributed"}
                ),
                "attempt": len(self.entries) + 1,
                "request_sha256": hashlib.sha256(serialized).hexdigest(),
                "reserved_cny": str(reserve),
                "occupied_cny": str(reserve),
                "usage": None,
                "status": "reserved",
                "input_cap": cap,
                "input_bound": input_bound,
                "output_cap": output,
            }
        )
        self.persist()
        return len(self.entries) - 1

    def stop(self, reason):
        self.entries.append(
            {"status": "budget_stopped", "batch": self.batch, "occupied_cny": "0", "reason": reason}
        )
        self.persist()
        raise BudgetStopped(reason)

    def settle(self, index: int, usage: dict | None):
        with self.locked():
            self._settle(index, usage)

    def _settle(self, index: int, usage: dict | None):
        entry = self.entries[index]
        if not usage:
            entry["status"] = "usage_unknown"
        else:
            prompt = usage.get("prompt_tokens", usage.get("total_tokens"))
            completion = usage.get("completion_tokens", 0)
            if (
                type(prompt) is not int
                or type(completion) is not int
                or prompt < 0
                or completion < 0
            ):
                entry["status"] = "usage_invalid"
                self.persist()
                raise BudgetStopped("Provider usage is invalid; manual reconciliation required")
            elif prompt > entry["input_bound"] or completion > entry["output_cap"]:
                entry["status"] = "usage_exceeded_bound"
                self.persist()
                raise BudgetStopped(
                    "Provider usage exceeded reserved bounds; manual reconciliation required"
                )
            else:
                rates = self.quote["models"][entry["model"]]
                cost = (
                    prompt * Decimal(str(rates["input_per_million"]))
                    + completion * Decimal(str(rates["output_per_million"]))
                ) / 1_000_000
                entry.update(usage=usage, occupied_cny=str(cost), status="settled")
        self.persist()


class MeteredStream(httpx.AsyncByteStream):
    def __init__(self, stream, ledger, index, is_sse):
        self.stream, self.ledger, self.index, self.is_sse = stream, ledger, index, is_sse
        self.parts = []
        self.closed = False

    async def __aiter__(self):
        async for part in self.stream:
            self.parts.append(part)
            yield part

    async def aclose(self):
        if self.closed:
            return
        self.closed = True
        try:
            await self.stream.aclose()
        finally:
            usage = None
            raw = b"".join(self.parts).decode("utf-8", errors="replace")
            for line in raw.splitlines() if self.is_sse else [raw]:
                try:
                    payload = json.loads(line[6:] if line.startswith("data: ") else line)
                    usage = payload.get("usage") or usage
                except (ValueError, AttributeError):
                    continue
            self.ledger.settle(self.index, usage)


class BudgetTransport(httpx.AsyncBaseTransport):
    def __init__(self, ledger: Ledger, inner=None):
        self.ledger, self.inner = ledger, inner or httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request):
        body = json.loads(request.content)
        context = dict(_request_context.get() or {"case_id": None, "phase": "unattributed"})
        context["provider_host"] = request.url.host
        if request.url.path.rstrip("/").endswith("/embeddings"):
            context["phase"] = (
                "index_embedding" if context.get("phase") == "index_embedding" else "embedding"
            )
        index = self.ledger.reserve(body, context)
        try:
            response = await self.inner.handle_async_request(request)
        except BaseException:
            self.ledger.settle(index, None)
            raise
        if response.is_stream_consumed:
            try:
                usage = response.json().get("usage")
            except (ValueError, AttributeError):
                usage = None
            self.ledger.settle(index, usage)
        else:
            response.stream = MeteredStream(
                response.stream, self.ledger, index, bool(body.get("stream"))
            )
        return response

    async def aclose(self):
        await self.inner.aclose()
