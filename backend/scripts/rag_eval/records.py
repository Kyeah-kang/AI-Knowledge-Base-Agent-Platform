"""Translate actual service observations and SSE frames into evaluator records."""

import json
import re

SAFE_ERROR_CODE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


def safe_error_code(value) -> str | int:
    if type(value) is int and 400 <= value <= 599:
        return value
    if isinstance(value, str) and SAFE_ERROR_CODE.fullmatch(value):
        return value
    return "stream_error"


def parse_sse(text: str) -> dict:
    events, errors, citations = [], [], []
    tokens, refusal = [], None
    done = False
    for block in text.replace("\r\n", "\n").split("\n\n"):
        event = "message"
        data = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].lstrip())
        if not data:
            continue
        try:
            payload = json.loads("\n".join(data))
            if not isinstance(payload, dict):
                raise ValueError("Non-object SSE payload")
        except (ValueError, TypeError):
            errors.append({"code": "sse_parse_error"})
            continue
        stored_payload = payload
        if event == "error" or payload.get("error"):
            # Error detail may carry provider URLs, request fragments, or credentials.
            # Keep only a small stable code for deterministic diagnosis.
            stored_payload = {"code": safe_error_code(payload.get("code", "stream_error"))}
        events.append({"event": event, "data": stored_payload})
        if event == "rag":
            candidate = payload.get("citations", [])
            if not isinstance(candidate, list) or any(
                not isinstance(c, dict) or type(c.get("citation_id")) is not int for c in candidate
            ):
                errors.append({"code": "sse_schema_error"})
            else:
                citations = candidate
        if event == "refusal":
            refusal = payload
        if event == "error" or payload.get("error"):
            errors.append({"code": safe_error_code(payload.get("code", "stream_error"))})
        if payload.get("token"):
            if isinstance(payload["token"], str):
                tokens.append(payload["token"])
            else:
                errors.append({"code": "sse_schema_error"})
        done = done or payload.get("done") is True
    return {
        "answer": "".join(tokens) if not refusal else refusal.get("message", ""),
        "emitted_text": "".join(tokens),
        "events": events,
        "errors": errors,
        "refusal": refusal,
        "done": done,
        "citations": citations,
    }


def enrich(rows: list[dict], source_map: dict[int, dict]) -> list[dict]:
    return [
        {
            **row,
            "source": source_map.get(row.get("document_id"), {}).get(
                "source", row.get("document_name", "unknown")
            ),
            "version": str(
                row.get("document_version")
                or source_map.get(row.get("document_id"), {}).get("version", "1")
            ),
        }
        for row in rows
    ]


def actual_visible_context(
    messages: list[dict], prompt_event: dict, citations: list[dict]
) -> list[dict]:
    """Inspect only text present in the actual model input, including citation summaries."""
    system_text = "\n".join(m.get("content", "") for m in messages if m.get("role") == "system")
    guarded = prompt_event.get("guarded", "")
    rows = []
    if guarded and guarded in system_text:
        matches = list(re.finditer(r"\[文档片段 (\d+)\]", guarded))
        for index, marker in enumerate(matches):
            citation_id = int(marker[1])
            citation = next((c for c in citations if c.get("citation_id") == citation_id), None)
            if citation is None:
                continue
            end = matches[index + 1].start() if index + 1 < len(matches) else len(guarded)
            body = guarded[marker.end() : end]
            rows.append({**citation, "content": body, "channel": "knowledge"})
    for citation in citations:
        snippet = citation.get("snippet", "")
        if snippet and snippet in system_text:
            rows.append({**citation, "content": snippet, "channel": "citation_summary"})
    return rows


def build_record(
    case_id: str,
    sse_text: str,
    observations: list[dict],
    indexed: list[dict],
    source_map: dict[int, dict],
    *,
    http_status: int = 200,
) -> dict:
    record = parse_sse(sse_text)
    stages = {}
    final = {}
    prompt = {}
    messages = []
    for event in observations:
        stage = event["stage"]
        if "rows" in event:
            stages["final" if stage == "retrieval_final" else stage] = enrich(
                event["rows"], source_map
            )
        if stage == "retrieval_final":
            final = event
        elif stage == "system_prompt":
            prompt = event
        elif stage == "model_input":
            messages = event["messages"]
    model_tokens = "".join(
        event.get("text", "") for event in observations if event["stage"] == "model_token"
    )
    if not record["done"] and model_tokens:
        record["answer"] = model_tokens
        record["emitted_text"] = model_tokens
    citations = enrich(record["citations"], source_map)
    if not citations:
        observed = next(
            (event.get("rows", []) for event in observations if event["stage"] == "citations"),
            [],
        )
        citations = enrich(observed, source_map)
    visible = actual_visible_context(messages, prompt, citations)
    if http_status != 200:
        record["errors"].append({"code": http_status})
    names = {e["stage"] for e in observations}
    access_ok = "access_denied" in names or "access_scope" in names
    retrieval_ok = (
        "access_denied" in names
        or any(e["stage"] == "access_scope" and not e.get("document_ids") for e in observations)
        or "retrieval_final" in names
    )
    model_not_expected = "access_denied" in names or any(
        e["stage"] == "access_scope" and not e.get("document_ids") for e in observations
    )
    model_ok = (
        model_not_expected
        or final.get("has_evidence") is False
        or (
            final.get("has_evidence") is True
            and {"model_input", "system_prompt", "model_usage"} <= names
        )
    )
    return {
        **record,
        "id": case_id,
        "status": "completed" if record["done"] else "incomplete",
        "http_status": http_status,
        "stages": stages,
        "messages": messages,
        "visible_context": visible,
        "citations": citations,
        "indexed": indexed,
        "has_evidence": final.get("has_evidence"),
        "rejection_reason": final.get("rejection_reason"),
        "observations": observations,
        "observation_complete": access_ok and retrieval_ok and model_ok,
    }
