# RDA M3 Subset — Extraction + Interview + Confirm-then-Execute Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a conversational endpoint that turns free-text analysis requests into a structured, provenance-tracked `ScientificContext`, asks only for missing/unconfirmed fields across turns, and executes the existing skill engine after an explicit in-conversation confirmation.

**Architecture:** Three pure-ish agent modules (`llm.py` provider abstraction, `extract.py` LLM/rule extraction, `context.py` upsert/readiness/proposal, `interview.py` questions/affirmation/guards) plus a shared `execution/service.py` extracted from `/execute`. A single `POST /tasks/{id}/chat` orchestrates the state machine transactionally. SQLAlchemy models already exist; no schema migration is needed.

**Tech Stack:** FastAPI, Pydantic v2, SQLAlchemy 2.0 (sync, SQLite), stdlib `urllib` for the OpenAI-compatible LLM call, pytest + httpx TestClient, real host `Rscript` for end-to-end tests.

**Approved spec:** `docs/superpowers/specs/2026-11-30-rda-m3-design.md`

**Commit policy:** the repository is currently uncommitted by user instruction. Each task ends with an *optional* commit step that MUST be skipped unless the user has explicitly authorized commits in this session/conversation.

---

## File Structure

| File | Action | Responsibility |
|------|--------|----------------|
| `backend/app/agent/__init__.py` | create | Package marker |
| `backend/app/agent/llm.py` | create | `LLMProvider` protocol, `LLMError`, `DisabledProvider`, `OpenAICompatProvider`, `get_llm_provider` |
| `backend/app/agent/extract.py` | create | `FieldPatch`, `ExtractionResult`, strict-JSON LLM extraction, deterministic `rule_extract`, `select_skill` |
| `backend/app/agent/context.py` | create | `ScientificContext`/`ContextRevision` upsert, `required_keys`, `Readiness`, `compute_readiness`, `build_proposal` |
| `backend/app/agent/interview.py` | create | Affirmative-word detection, `next_question`, `guard_active`, `guard_confirm`, `InvalidStateError` |
| `backend/app/execution/service.py` | create | `execute_and_record` shared by `/execute` and chat; `ExecutionOutcome`, `read_summary` |
| `backend/app/execution/paths.py` | modify | Add `path_is_allowed` and reuse it inside `ensure_allowed_files` |
| `backend/app/skills/contract.py` | modify | Extract `check_param_value` so single values can be validated |
| `backend/app/core/config.py` | modify | Add `llm_timeout_sec` |
| `backend/app/api/v1/schemas.py` | modify | Add `ChatRequest`, `ProposalOut`, `ChatResponse` |
| `backend/app/api/v1/chat.py` | create | `POST /api/v1/tasks/{task_id}/chat` orchestration |
| `backend/app/api/v1/execute.py` | modify | Delegate to `execute_and_record` (behavior unchanged) |
| `backend/app/api/v1/router.py` | modify | Register chat router |
| `.env.example` | modify | Document `RDA_LLM_TIMEOUT_SEC` |
| `README.md` | modify | Document the chat flow + honesty boundaries |
| `backend/tests/test_agent_llm.py` | create | Provider unit tests |
| `backend/tests/test_agent_extract.py` | create | Rule/LLM extraction unit tests |
| `backend/tests/test_agent_context.py` | create | Context upsert/readiness/proposal unit tests |
| `backend/tests/test_agent_interview.py` | create | Affirmation/question/guard unit tests |
| `backend/tests/test_paths_allowlist.py` | create | `path_is_allowed` unit tests |
| `backend/tests/test_api_chat.py` | create | Endpoint integration tests (fake provider + real R) |

Run every command from `/root/r_agent/RDA/backend` unless stated otherwise.

---

### Task 1: LLM provider abstraction + timeout config

**Files:**
- Create: `app/agent/__init__.py`
- Create: `app/agent/llm.py`
- Modify: `app/core/config.py`
- Modify: `.env.example`
- Test: `tests/test_agent_llm.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_agent_llm.py`:

```python
import json

import pytest

from app.agent.llm import (
    DisabledProvider,
    LLMError,
    OpenAICompatProvider,
    get_llm_provider,
)
from app.core.config import Settings


def test_disabled_provider_always_raises():
    with pytest.raises(LLMError):
        DisabledProvider().complete_json("system", "user")


def test_disabled_settings_yield_no_provider():
    assert get_llm_provider(Settings(env="test", llm_provider="disabled")) is None


def test_provider_requires_base_url_and_model():
    assert get_llm_provider(Settings(env="test", llm_provider="openai")) is None
    settings = Settings(
        env="test",
        llm_provider="openai",
        llm_base_url="http://llm.local/v1",
        llm_model="deepseek-chat",
        llm_api_key="secret",
        llm_timeout_sec=12.5,
    )
    provider = get_llm_provider(settings)
    assert isinstance(provider, OpenAICompatProvider)
    assert provider.timeout == 12.5


def test_timeout_defaults_to_60():
    assert Settings(env="test").llm_timeout_sec == 60.0


def test_openai_compat_request_shape(monkeypatch):
    captured = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return json.dumps(
                {"choices": [{"message": {"content": "{\"skill\": null}"}}]}
            ).encode("utf-8")

    def fake_urlopen(req, timeout=None):
        captured["url"] = req.full_url
        captured["body"] = req.data
        captured["headers"] = {k.lower(): v for k, v in req.header_items()}
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

    provider = OpenAICompatProvider(
        base_url="http://llm.local/v1/", model="m", api_key="k", timeout=5
    )
    out = provider.complete_json("SYS", "USR")

    assert out == '{"skill": null}'
    assert captured["url"] == "http://llm.local/v1/chat/completions"
    assert captured["timeout"] == 5
    body = json.loads(captured["body"])
    assert body["model"] == "m"
    assert body["temperature"] == 0
    assert body["messages"][0] == {"role": "system", "content": "SYS"}
    assert body["messages"][1] == {"role": "user", "content": "USR"}
    assert captured["headers"]["authorization"] == "Bearer k"


def test_openai_compat_wraps_transport_errors(monkeypatch):
    import urllib.error

    def fake_urlopen(req, timeout=None):
        raise urllib.error.URLError("boom")

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    provider = OpenAICompatProvider(base_url="http://x/v1", model="m", api_key="")
    with pytest.raises(LLMError):
        provider.complete_json("s", "u")
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_agent_llm.py -v`
Expected: collection error — `ModuleNotFoundError: No module named 'app.agent'`.

- [ ] **Step 3: Create the package and provider module**

Create `app/agent/__init__.py`:

```python
"""Conversational agent layer: LLM providers, extraction, context, interview."""
```

Create `app/agent/llm.py`:

```python
"""LLM provider abstraction for free-text -> strict JSON extraction.

Only an OpenAI-compatible chat endpoint is supported (OpenAI, DeepSeek,
ollama's OpenAI shim). The transport uses the standard library so no extra
dependency is required. A disabled/absent provider is represented by ``None``
from :func:`get_llm_provider`; callers fall back to deterministic rules.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Protocol

from fastapi import Depends

from app.core.config import Settings, get_settings


class LLMError(RuntimeError):
    """Raised when an LLM call fails for any reason (transport, HTTP, shape)."""


class LLMProvider(Protocol):
    def complete_json(self, system: str, user: str) -> str:
        """Return the raw assistant message content (expected to be JSON)."""
        ...


@dataclass(frozen=True)
class DisabledProvider:
    """Explicitly-unavailable provider. Always raises so callers can degrade."""

    def complete_json(self, system: str, user: str) -> str:
        raise LLMError("LLM provider is disabled")


@dataclass(frozen=True)
class OpenAICompatProvider:
    base_url: str
    model: str
    api_key: str = ""
    timeout: float = 60.0

    def complete_json(self, system: str, user: str) -> str:
        url = self.base_url.rstrip("/") + "/chat/completions"
        body = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        request = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            method="POST",
        )
        request.add_header("Content-Type", "application/json")
        if self.api_key:
            request.add_header("Authorization", f"Bearer {self.api_key}")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            raise LLMError(f"LLM request failed: {exc}") from exc
        try:
            return payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"malformed LLM response: {exc}") from exc


def get_llm_provider(
    settings: Settings = Depends(get_settings),
) -> LLMProvider | None:
    """Return a provider, or ``None`` when LLM use is disabled/misconfigured."""
    kind = settings.llm_provider.lower()
    if kind in ("openai", "deepseek", "ollama"):
        if settings.llm_base_url and settings.llm_model:
            return OpenAICompatProvider(
                base_url=settings.llm_base_url,
                model=settings.llm_model,
                api_key=settings.llm_api_key,
                timeout=settings.llm_timeout_sec,
            )
    return None
```

- [ ] **Step 4: Add the timeout setting**

In `app/core/config.py`, after `llm_api_key: str = ""` add:

```python
    llm_timeout_sec: float = 60.0
```

In `.env.example`, after `RDA_LLM_API_KEY=` add:

```ini
# LLM 请求超时（秒）
RDA_LLM_TIMEOUT_SEC=60
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `uv run pytest tests/test_agent_llm.py -v`
Expected: 6 passed.

- [ ] **Step 6: Optional commit** (only if the user authorized commits)

```bash
git add app/agent/__init__.py app/agent/llm.py app/core/config.py tests/test_agent_llm.py ../.env.example
git commit -m "feat(agent): LLM provider abstraction with OpenAI-compatible transport"
```

---

### Task 2: Single-value param validation + extraction (rule + LLM)

**Files:**
- Modify: `app/skills/contract.py:233-275`
- Create: `app/agent/extract.py`
- Test: `tests/test_agent_extract.py`

- [ ] **Step 1: Write the failing extraction tests**

Create `tests/test_agent_extract.py`:

```python
import json
from pathlib import Path

import pytest

from app.agent.extract import extract_turn, rule_extract, select_skill
from app.agent.llm import LLMError
from app.skills.registry import discover

SKILLS_DIR = Path(__file__).resolve().parents[1] / "skills"


@pytest.fixture(scope="module")
def contract():
    return discover(SKILLS_DIR).get("differential_expression")


class FakeProvider:
    def __init__(self, payload):
        self.payload = payload

    def complete_json(self, system, user):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


def _write_data(tmp_path: Path) -> tuple[Path, Path]:
    counts = tmp_path / "counts.csv"
    group = tmp_path / "group.csv"
    counts.write_text("gene,S1\ng01,5\n", encoding="utf-8")
    group.write_text("sample,group\nS1,control\n", encoding="utf-8")
    return counts, group


def test_rule_extracts_contrast_method_and_paths(contract, tmp_path):
    counts, group = _write_data(tmp_path)
    text = f"用 edger 比较 treated vs control，counts 在 {counts}，group 在 {group}"
    patches, notes = rule_extract(text, contract)
    by_key = {p.key: p for p in patches}

    assert by_key["contrast"].value == "treated_vs_control"
    assert by_key["contrast"].status == "user_confirmed"
    assert by_key["contrast"].source == "rule"
    assert by_key["method"].value == "edger"
    assert by_key["counts"].value == str(counts.resolve())
    assert by_key["group"].value == str(group.resolve())
    assert notes == []


def test_rule_ignores_nonexistent_paths(contract, tmp_path):
    text = "counts at /nonexistent/counts.csv"
    patches, _ = rule_extract(text, contract)
    assert all(p.key != "counts" for p in patches)


def test_rule_picks_expression_type(contract):
    patches, _ = rule_extract("use tpm values with limma", contract)
    by_key = {p.key: p for p in patches}
    assert by_key["expression_type"].value == "tpm"
    assert by_key["method"].value == "limma"


def test_rule_underscore_contrast(contract):
    patches, _ = rule_extract("contrast treated_vs_dmso", contract)
    assert {p.key: p.value for p in patches}["contrast"] == "treated_vs_dmso"


def test_llm_accepts_fenced_json(contract):
    payload = (
        "```json\n"
        '{"skill": "differential_expression", "fields": '
        '[{"key": "contrast", "value": "a_vs_b", "status": "user_confirmed", '
        '"evidence": "stated"}]}\n'
        "```"
    )
    result = extract_turn(
        "compare a and b",
        contract=contract,
        provider=FakeProvider(payload),
        allowed_skills=["differential_expression"],
    )
    assert result.degraded is False
    assert result.skill == "differential_expression"
    assert result.fields[0].key == "contrast"
    assert result.fields[0].value == "a_vs_b"
    assert result.fields[0].source == "llm"


def test_llm_drops_unknown_and_invalid_fields(contract):
    payload = json.dumps(
        {
            "skill": None,
            "fields": [
                {"key": "not_a_field", "value": "x", "status": "user_confirmed"},
                {"key": "method", "value": "magic", "status": "user_confirmed"},
                {"key": "contrast", "value": "a_vs_b", "status": "bogus"},
            ],
        }
    )
    result = extract_turn(
        "go",
        contract=contract,
        provider=FakeProvider(payload),
        allowed_skills=["differential_expression"],
    )
    assert [f.key for f in result.fields] == ["contrast"]
    assert result.fields[0].status == "agent_inferred"  # bogus status downgraded
    assert "not_a_field" in result.note
    assert "method" in result.note


def test_invalid_json_degrades_to_rule(contract, tmp_path):
    counts, group = _write_data(tmp_path)
    text = f"treated vs control, counts {counts}, group {group}"
    result = extract_turn(
        text,
        contract=contract,
        provider=FakeProvider("this is not json"),
        allowed_skills=["differential_expression"],
    )
    assert result.degraded is True
    assert result.note.startswith("LLM extraction failed")
    assert {p.key for p in result.fields} == {"contrast", "counts", "group"}


def test_llm_error_degrades_to_rule(contract):
    result = extract_turn(
        "treated vs control",
        contract=contract,
        provider=FakeProvider(LLMError("down")),
        allowed_skills=["differential_expression"],
    )
    assert result.degraded is True
    assert any(p.key == "contrast" for p in result.fields)


def test_no_provider_uses_rules_and_marks_degraded(contract):
    result = extract_turn(
        "treated vs control",
        contract=contract,
        provider=None,
        allowed_skills=["differential_expression"],
    )
    assert result.degraded is True
    assert result.note.startswith("LLM disabled")


def test_select_skill_single_name(contract):
    assert select_skill(["only"], "anything", None) == "only"


def test_select_skill_uses_provider():
    provider = FakeProvider('{"skill": "b"}')
    assert select_skill(["a", "b"], "do b", provider) == "b"
    bad = FakeProvider('{"skill": "zzz"}')
    assert select_skill(["a", "b"], "do b", bad) is None
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `uv run pytest tests/test_agent_extract.py -v`
Expected: `ModuleNotFoundError: No module named 'app.agent.extract'`.

- [ ] **Step 3: Add `check_param_value` to the contract module**

In `app/skills/contract.py`, after `_check_type` add:

```python
def check_param_value(spec: ParamSpec, value: Any) -> None:
    """Validate a single value against a param spec (type/enum/pattern)."""
    _check_type(spec.key, spec.type, value)
    if spec.enum is not None and value not in spec.enum:
        raise SkillContractError(
            f"param {spec.key!r}={value!r} not in allowed values {list(spec.enum)}"
        )
    if spec.pattern is not None and not re.fullmatch(spec.pattern, str(value)):
        raise SkillContractError(
            f"param {spec.key!r}={value!r} does not match pattern {spec.pattern!r}"
        )
```

Replace the validation block inside `validate_params` (the `if key in supplied:` branch) with:

```python
        if key in supplied:
            value = supplied[key]
            check_param_value(spec, value)
            resolved[key] = value
```

- [ ] **Step 4: Create the extraction module**

Create `app/agent/extract.py`:

```python
"""Turn a user message into a validated field patch set.

The LLM is asked for strict JSON and its output is validated against the skill
contract: unknown keys and invalid param values are dropped (and noted). Any
provider/JSON failure falls back to a deterministic rule extractor and reports
``degraded=True``. The LLM never produces analysis code.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.agent.llm import LLMError, LLMProvider
from app.skills.contract import (
    ParamSpec,
    SkillContract,
    SkillContractError,
    check_param_value,
)

_PARAM_STATUSES = ("user_confirmed", "agent_inferred")

_CONTRAST_RE = re.compile(
    r"\b([A-Za-z][A-Za-z0-9_.-]*)\s*(?:_vs_|vs\.?|versus)\s*([A-Za-z][A-Za-z0-9_.-]*)\b",
    re.IGNORECASE,
)
_METHODS = ("edger", "deseq2", "limma")
_EXPRESSION_TYPES = ("counts", "tpm", "fpkm", "logcpm")
_PATH_RE = re.compile(r"(?<![\w.])/[^\s,;'\"()，。、；：！？]+")
_DATA_SUFFIXES = (".csv", ".tsv", ".txt")
_COUNTS_HINTS = ("count", "expr", "matrix")
_GROUP_HINTS = ("group", "sample", "design", "meta")

SYSTEM_PROMPT = (
    "You extract structured analysis parameters from a scientist's message. "
    "Reply with STRICT JSON only (no prose, no fences) matching: "
    '{"skill": <string|null>, '
    '"fields": [{"key": <string>, "value": <any>, '
    '"status": "user_confirmed"|"agent_inferred", "evidence": <string>}]}. '
    "Use only keys present in the provided contract. Use status "
    "'user_confirmed' only when the user explicitly stated the value; otherwise "
    "use 'agent_inferred'."
)


@dataclass(frozen=True)
class FieldPatch:
    key: str
    value: Any
    status: str
    source: str
    evidence: str | None = None


@dataclass(frozen=True)
class ExtractionResult:
    skill: str | None
    fields: list[FieldPatch] = field(default_factory=list)
    degraded: bool = False
    note: str | None = None


def _param_ok(spec: ParamSpec, value: Any) -> bool:
    try:
        check_param_value(spec, value)
    except SkillContractError:
        return False
    return True


def rule_extract(
    content: str | None, contract: SkillContract
) -> tuple[list[FieldPatch], list[str]]:
    """Deterministic extraction: contrast, method, expression type, file paths."""
    text = content or ""
    patches: list[FieldPatch] = []
    notes: list[str] = []

    match = _CONTRAST_RE.search(text)
    if match and "contrast" in contract.params:
        value = f"{match.group(1)}_vs_{match.group(2).rstrip('.')}"
        if _param_ok(contract.params["contrast"], value):
            patches.append(
                FieldPatch("contrast", value, "user_confirmed", "rule", match.group(0))
            )
        else:
            notes.append(f"ignored contrast candidate {value!r}")

    lowered = text.lower()
    if "method" in contract.params:
        for method in _METHODS:
            if re.search(rf"\b{method}\b", lowered):
                if _param_ok(contract.params["method"], method):
                    patches.append(
                        FieldPatch("method", method, "user_confirmed", "rule", method)
                    )
                break

    if "expression_type" in contract.params:
        for etype in _EXPRESSION_TYPES:
            if re.search(rf"\b{etype}\b", lowered):
                if _param_ok(contract.params["expression_type"], etype):
                    patches.append(
                        FieldPatch(
                            "expression_type", etype, "user_confirmed", "rule", etype
                        )
                    )
                break

    seen: set[str] = {p.key for p in patches}
    for raw in _PATH_RE.findall(text):
        path = Path(raw)
        if path.suffix.lower() not in _DATA_SUFFIXES or not path.is_file():
            continue
        name = path.name.lower()
        key = None
        if any(hint in name for hint in _COUNTS_HINTS) and "counts" in contract.inputs:
            key = "counts"
        elif any(hint in name for hint in _GROUP_HINTS) and "group" in contract.inputs:
            key = "group"
        if key is not None and key not in seen:
            patches.append(
                FieldPatch(key, str(path.resolve()), "user_confirmed", "rule", str(path))
            )
            seen.add(key)

    return patches, notes


def _strip_fence(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```"):
        newline = stripped.find("\n")
        if newline != -1:
            stripped = stripped[newline + 1:]
        if stripped.rstrip().endswith("```"):
            stripped = stripped.rstrip()[:-3]
    return stripped.strip()


def _contract_prompt(
    contract: SkillContract, allowed_skills: list[str], content: str | None
) -> str:
    return json.dumps(
        {
            "allowed_skills": allowed_skills,
            "skill": contract.name,
            "inputs": {
                key: {"required": spec.required, "description": spec.description}
                for key, spec in contract.inputs.items()
            },
            "params": {
                key: {
                    "type": spec.type,
                    "required": spec.required,
                    "default": spec.default,
                    "enum": list(spec.enum) if spec.enum else None,
                    "description": spec.description,
                }
                for key, spec in contract.params.items()
            },
            "message": content or "",
        },
        ensure_ascii=False,
    )


def _llm_extract(
    content: str | None,
    contract: SkillContract,
    provider: LLMProvider,
    allowed_skills: list[str],
) -> tuple[str | None, list[FieldPatch], list[str]]:
    raw = provider.complete_json(
        SYSTEM_PROMPT, _contract_prompt(contract, allowed_skills, content)
    )
    data = json.loads(_strip_fence(raw))
    if not isinstance(data, dict):
        raise ValueError("extraction JSON must be an object")
    skill = data.get("skill")
    if skill not in allowed_skills:
        skill = None
    raw_fields = data.get("fields")
    if not isinstance(raw_fields, list):
        raise ValueError("extraction JSON missing a 'fields' list")

    patches: list[FieldPatch] = []
    notes: list[str] = []
    for item in raw_fields:
        if not isinstance(item, dict):
            notes.append("dropped non-object field entry")
            continue
        key = item.get("key")
        value = item.get("value")
        if key in contract.inputs:
            if not isinstance(value, str) or not value.strip():
                notes.append(f"dropped input {key!r}: value must be a path string")
                continue
            value = value.strip()
        elif key in contract.params:
            if not _param_ok(contract.params[key], value):
                notes.append(f"dropped param {key!r}: invalid value {value!r}")
                continue
        else:
            notes.append(f"dropped unknown field {key!r}")
            continue
        status = item.get("status")
        if status not in _PARAM_STATUSES:
            status = "agent_inferred"
        evidence = item.get("evidence")
        evidence = evidence if isinstance(evidence, str) else None
        patches.append(FieldPatch(str(key), value, status, "llm", evidence))
    return skill, patches, notes


def extract_turn(
    content: str | None,
    *,
    contract: SkillContract,
    provider: LLMProvider | None,
    allowed_skills: list[str],
) -> ExtractionResult:
    if provider is None:
        patches, notes = rule_extract(content, contract)
        note = "LLM disabled; used rule-based extraction"
        if notes:
            note += "; " + "; ".join(notes)
        return ExtractionResult(None, patches, True, note)

    try:
        skill, patches, notes = _llm_extract(content, contract, provider, allowed_skills)
    except (LLMError, ValueError, TypeError) as exc:
        patches, rule_notes = rule_extract(content, contract)
        note = f"LLM extraction failed ({exc}); used rule-based extraction"
        if rule_notes:
            note += "; " + "; ".join(rule_notes)
        return ExtractionResult(None, patches, True, note)

    note = "; ".join(notes) if notes else None
    return ExtractionResult(skill, patches, False, note)


def select_skill(
    names: list[str], content: str | None, provider: LLMProvider | None
) -> str | None:
    """Pick a skill when several exist. Deterministic when only one exists."""
    if len(names) == 1:
        return names[0]
    if provider is None:
        return None
    system = (
        'Choose the single best analysis skill for the request. Reply strict JSON '
        '{"skill": <name or null>}.'
    )
    user = json.dumps({"skills": names, "message": content or ""}, ensure_ascii=False)
    try:
        data = json.loads(_strip_fence(provider.complete_json(system, user)))
    except (LLMError, ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    name = data.get("skill")
    return name if name in names else None
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `uv run pytest tests/test_agent_extract.py tests/test_skills_contract.py -v`
Expected: all pass (extract tests plus the untouched contract tests).

- [ ] **Step 6: Optional commit** (only if authorized)

```bash
git add app/skills/contract.py app/agent/extract.py tests/test_agent_extract.py
git commit -m "feat(agent): strict-JSON extraction with deterministic rule fallback"
```

---

### Task 3: Context upsert, revisions, readiness and proposal

**Files:**
- Modify: `app/execution/paths.py`
- Create: `app/agent/context.py`
- Test: `tests/test_paths_allowlist.py`
- Test: `tests/test_agent_context.py`

- [ ] **Step 1: Write the failing path allow-list tests**

Create `tests/test_paths_allowlist.py`:

```python
from pathlib import Path

from app.execution.paths import PathNotAllowedError, ensure_allowed_files, path_is_allowed


def test_empty_roots_deny_everything(tmp_path):
    assert path_is_allowed(tmp_path / "x.csv", []) is False
    try:
        ensure_allowed_files({"x": tmp_path / "x.csv"}, [])
    except PathNotAllowedError:
        pass
    else:  # pragma: no cover - fail loudly
        raise AssertionError("empty roots must deny")


def test_inside_root_is_allowed(tmp_path):
    path = tmp_path / "data" / "x.csv"
    path.parent.mkdir()
    path.write_text("a\n", encoding="utf-8")
    assert path_is_allowed(path, [str(tmp_path)]) is True


def test_outside_root_is_denied(tmp_path):
    inside = tmp_path / "allowed"
    inside.mkdir()
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    path = outside / "x.csv"
    path.write_text("a\n", encoding="utf-8")
    assert path_is_allowed(path, [str(inside)]) is False
```

- [ ] **Step 2: Write the failing context tests**

Create `tests/test_agent_context.py`:

```python
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.db.models  # noqa: F401
from app.agent.context import (
    build_proposal,
    compute_readiness,
    get_context_map,
    required_keys,
    upsert_field,
)
from app.db.base import Base
from app.db.models import ContextRevision, Task
from app.skills.registry import discover

SKILLS_DIR = Path(__file__).resolve().parents[1] / "skills"


@pytest.fixture(scope="module")
def contract():
    return discover(SKILLS_DIR).get("differential_expression")


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    session = Session()
    task = Task(project_id="p", title="t")
    session.add(task)
    session.commit()
    yield session, task.id
    session.close()


def _write_data(tmp_path: Path) -> tuple[Path, Path]:
    counts = tmp_path / "counts.csv"
    group = tmp_path / "group.csv"
    counts.write_text("gene,S1\ng01,5\n", encoding="utf-8")
    group.write_text("sample,group\nS1,control\n", encoding="utf-8")
    return counts, group


def test_insert_writes_version_1_and_revision(db):
    session, task_id = db
    row = upsert_field(
        session, task_id=task_id, key="contrast", value="a_vs_b",
        status="user_confirmed", source="user_text", evidence="said so",
        is_required=True,
    )
    revisions = list(session.execute(select(ContextRevision)).scalars())
    assert row.version == 1
    assert len(revisions) == 1
    assert revisions[0].new_value_json == {"value": "a_vs_b"}
    assert revisions[0].prev_value_json is None


def test_no_change_does_not_bump_version_or_revision(db):
    session, task_id = db
    upsert_field(
        session, task_id=task_id, key="contrast", value="a_vs_b",
        status="user_confirmed", source="user_text", evidence=None,
        is_required=True,
    )
    row = upsert_field(
        session, task_id=task_id, key="contrast", value="a_vs_b",
        status="user_confirmed", source="user_text", evidence=None,
        is_required=True,
    )
    assert row.version == 1
    assert len(list(session.execute(select(ContextRevision)).scalars())) == 1


def test_value_change_bumps_version_and_writes_revision(db):
    session, task_id = db
    upsert_field(
        session, task_id=task_id, key="contrast", value="a_vs_b",
        status="user_confirmed", source="user_text", evidence=None,
        is_required=True,
    )
    row = upsert_field(
        session, task_id=task_id, key="contrast", value="c_vs_d",
        status="user_confirmed", source="user_text", evidence=None,
        is_required=True,
    )
    revisions = list(session.execute(select(ContextRevision)).scalars())
    assert row.version == 2
    assert len(revisions) == 2
    assert revisions[-1].prev_value_json == {"value": "a_vs_b"}
    assert revisions[-1].new_value_json == {"value": "c_vs_d"}


def test_required_keys_from_contract(contract):
    assert set(required_keys(contract)) == {"counts", "group", "contrast"}


def test_readiness_missing_inputs_then_ready(contract, tmp_path, db):
    session, task_id = db
    readiness = compute_readiness(contract, get_context_map(session, task_id), [str(tmp_path)])
    assert readiness.missing_inputs == ["counts", "group"]
    assert readiness.ready is False

    counts, group = _write_data(tmp_path)
    for key, path in (("counts", counts), ("group", group)):
        upsert_field(
            session, task_id=task_id, key=key, value=str(path),
            status="file_verified", source="attachment", evidence=None,
            is_required=True,
        )
    upsert_field(
        session, task_id=task_id, key="contrast", value="treated_vs_control",
        status="user_confirmed", source="user_text", evidence=None,
        is_required=True,
    )
    readiness = compute_readiness(contract, get_context_map(session, task_id), [str(tmp_path)])
    assert readiness.ready is True
    assert readiness.inputs["counts"] == str(counts.resolve())
    assert readiness.params["contrast"] == "treated_vs_control"
    assert "method" in readiness.defaults_applied


def test_inferred_required_blocks_and_optional_omitted(contract, tmp_path, db):
    session, task_id = db
    counts, group = _write_data(tmp_path)
    for key, path in (("counts", counts), ("group", group)):
        upsert_field(
            session, task_id=task_id, key=key, value=str(path),
            status="file_verified", source="attachment", evidence=None,
            is_required=True,
        )
    upsert_field(
        session, task_id=task_id, key="contrast", value="treated_vs_control",
        status="agent_inferred", source="llm", evidence="guess",
        is_required=True,
    )
    upsert_field(
        session, task_id=task_id, key="method", value="edger",
        status="agent_inferred", source="llm", evidence="guess",
        is_required=False,
    )
    readiness = compute_readiness(contract, get_context_map(session, task_id), [str(tmp_path)])
    assert readiness.ready is False
    assert readiness.inferred_required == ["contrast"]
    assert readiness.inferred_values["contrast"] == "treated_vs_control"
    assert readiness.missing_inputs == [] and readiness.missing_params == []

    proposal_source = dict(readiness.params)
    assert "method" not in proposal_source


def test_unallowed_path_is_not_ready(contract, tmp_path, db):
    session, task_id = db
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    counts, group = _write_data(tmp_path)  # outside allowed/
    for key, path in (("counts", counts), ("group", group)):
        upsert_field(
            session, task_id=task_id, key=key, value=str(path),
            status="file_verified", source="attachment", evidence=None,
            is_required=True,
        )
    upsert_field(
        session, task_id=task_id, key="contrast", value="treated_vs_control",
        status="user_confirmed", source="user_text", evidence=None,
        is_required=True,
    )
    readiness = compute_readiness(contract, get_context_map(session, task_id), [str(allowed)])
    assert readiness.ready is False
    assert set(readiness.missing_inputs) == {"counts", "group"}


def test_build_proposal_shape(contract, tmp_path, db):
    session, task_id = db
    counts, group = _write_data(tmp_path)
    for key, path in (("counts", counts), ("group", group)):
        upsert_field(
            session, task_id=task_id, key=key, value=str(path),
            status="file_verified", source="attachment", evidence=None,
            is_required=True,
        )
    upsert_field(
        session, task_id=task_id, key="contrast", value="treated_vs_control",
        status="user_confirmed", source="user_text", evidence=None,
        is_required=True,
    )
    readiness = compute_readiness(contract, get_context_map(session, task_id), [str(tmp_path)])
    proposal = build_proposal(contract, readiness)
    assert proposal["skill"] == "differential_expression"
    assert set(proposal["inputs"]) == {"counts", "group"}
    assert proposal["params"] == {"contrast": "treated_vs_control"}
    assert "method" in proposal["defaults_applied"]
```

- [ ] **Step 3: Run both test files to verify they fail**

Run: `uv run pytest tests/test_paths_allowlist.py tests/test_agent_context.py -v`
Expected: `ImportError` for `path_is_allowed` / `app.agent.context`.

- [ ] **Step 4: Add `path_is_allowed` and reuse it**

Replace the body of `app/execution/paths.py` from the `class PathNotAllowedError` block onward with:

```python
class PathNotAllowedError(PermissionError):
    """Raised when an input path falls outside the configured allow-list."""


def path_is_allowed(path: str | Path, roots: list[str]) -> bool:
    """True only when ``path`` equals or lives under a configured root."""
    if not roots:
        return False
    resolved = Path(path).resolve()
    for root in roots:
        root_path = Path(root).resolve()
        if resolved == root_path or root_path in resolved.parents:
            return True
    return False


def ensure_allowed_files(
    inputs: dict[str, str | Path], roots: list[str]
) -> dict[str, Path]:
    if not roots:
        raise PathNotAllowedError(
            "no allowed data roots configured (set RDA_ALLOWED_DATA_ROOTS)"
        )
    resolved: dict[str, Path] = {}
    for key, raw in inputs.items():
        path = Path(raw).resolve()
        if not path_is_allowed(path, roots):
            raise PathNotAllowedError(
                f"input {key!r} is outside allowed data roots: {path}"
            )
        resolved[key] = path
    return resolved
```

- [ ] **Step 5: Create the context module**

Create `app/agent/context.py`:

```python
"""Scientific context reads/writes, required-field computation and proposal.

Statuses are the provenance three-state plus ``missing``:
``file_verified | user_confirmed | agent_inferred | missing``. A value or
status change writes a ``ContextRevision`` and bumps ``version``; an identical
re-write does not.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ContextRevision, ScientificContext
from app.execution.paths import path_is_allowed
from app.skills.contract import (
    ParamSpec,
    SkillContract,
    SkillContractError,
    check_param_value,
    validate_params,
)

READY_INPUT_STATUSES = ("file_verified", "user_confirmed")
READY_PARAM_STATUS = "user_confirmed"


def list_context(db: Session, task_id: str) -> list[ScientificContext]:
    stmt = (
        select(ScientificContext)
        .where(ScientificContext.task_id == task_id)
        .order_by(ScientificContext.field_key)
    )
    return list(db.execute(stmt).scalars())


def get_context_map(db: Session, task_id: str) -> dict[str, ScientificContext]:
    return {row.field_key: row for row in list_context(db, task_id)}


def upsert_field(
    db: Session,
    *,
    task_id: str,
    key: str,
    value: Any,
    status: str,
    source: str | None,
    evidence: str | None,
    is_required: bool,
) -> ScientificContext:
    new_value_json = {"value": value}
    row = db.execute(
        select(ScientificContext).where(
            ScientificContext.task_id == task_id,
            ScientificContext.field_key == key,
        )
    ).scalar_one_or_none()

    if row is None:
        row = ScientificContext(
            task_id=task_id,
            field_key=key,
            value_json=new_value_json,
            status=status,
            source=source,
            evidence_text=evidence,
            is_required=is_required,
            version=1,
        )
        db.add(row)
        db.add(
            ContextRevision(
                task_id=task_id,
                field_key=key,
                prev_value_json=None,
                new_value_json=new_value_json,
                prev_status=None,
                new_status=status,
                source=source,
                evidence_text=evidence,
                version=1,
            )
        )
        db.flush()
        return row

    prev_value_json = row.value_json
    prev_status = row.status
    value_changed = prev_value_json != new_value_json
    status_changed = prev_status != status
    row.value_json = new_value_json
    row.status = status
    row.source = source
    row.evidence_text = evidence
    row.is_required = is_required
    if value_changed or status_changed:
        row.version = (row.version or 1) + 1
        db.add(
            ContextRevision(
                task_id=task_id,
                field_key=key,
                prev_value_json=prev_value_json,
                new_value_json=new_value_json,
                prev_status=prev_status,
                new_status=status,
                source=source,
                evidence_text=evidence,
                version=row.version,
            )
        )
    db.flush()
    return row
```

Continue the same file with readiness and proposal:

```python
def required_keys(contract: SkillContract) -> list[str]:
    """Required inputs plus required params that have no default."""
    keys = [key for key, spec in contract.inputs.items() if spec.required]
    keys += [
        key
        for key, spec in contract.params.items()
        if spec.required and spec.default is None
    ]
    return keys


def _raw_value(row: ScientificContext | None) -> Any:
    if row is None or not row.value_json:
        return None
    return row.value_json.get("value")


def _value_ok(spec: ParamSpec, value: Any) -> bool:
    try:
        check_param_value(spec, value)
    except SkillContractError:
        return False
    return True


@dataclass(frozen=True)
class Readiness:
    missing_inputs: list[str] = field(default_factory=list)
    missing_params: list[str] = field(default_factory=list)
    inferred_required: list[str] = field(default_factory=list)
    inferred_values: dict[str, Any] = field(default_factory=dict)
    inputs: dict[str, str] = field(default_factory=dict)
    params: dict[str, Any] = field(default_factory=dict)
    defaults_applied: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def missing(self) -> list[str]:
        return self.missing_inputs + self.missing_params + self.inferred_required

    @property
    def ready(self) -> bool:
        return not self.missing and self.error is None


def compute_readiness(
    contract: SkillContract,
    ctx_map: dict[str, ScientificContext],
    allowed_roots: list[str],
) -> Readiness:
    required = set(required_keys(contract))

    inputs: dict[str, str] = {}
    missing_inputs: list[str] = []
    inferred_required: list[str] = []
    inferred_values: dict[str, Any] = {}

    for key, spec in contract.inputs.items():
        row = ctx_map.get(key)
        value = _raw_value(row)
        complete = (
            isinstance(value, str)
            and row is not None
            and row.status in READY_INPUT_STATUSES
            and Path(value).is_file()
            and path_is_allowed(value, allowed_roots)
        )
        if complete:
            inputs[key] = str(Path(value).resolve())
        elif row is not None and row.status == "agent_inferred" and isinstance(value, str):
            inferred_required.append(key)
            inferred_values[key] = value
        elif spec.required:
            missing_inputs.append(key)

    params: dict[str, Any] = {}
    missing_params: list[str] = []
    for key, spec in contract.params.items():
        row = ctx_map.get(key)
        value = _raw_value(row)
        if row is None:
            if key in required:
                missing_params.append(key)
            continue
        if row.status == READY_PARAM_STATUS and _value_ok(spec, value):
            params[key] = value
        elif row.status == "agent_inferred" and key in required:
            if key not in inferred_required:
                inferred_required.append(key)
            inferred_values[key] = value
        elif key in required:
            missing_params.append(key)

    defaults_applied = [
        key
        for key, spec in contract.params.items()
        if key not in params and spec.default is not None
    ]

    error = None
    if not missing_inputs and not missing_params and not inferred_required:
        try:
            validate_params(contract, params)
        except SkillContractError as exc:
            error = str(exc)

    return Readiness(
        missing_inputs=missing_inputs,
        missing_params=missing_params,
        inferred_required=inferred_required,
        inferred_values=inferred_values,
        inputs=inputs,
        params=params,
        defaults_applied=defaults_applied,
        error=error,
    )


def build_proposal(contract: SkillContract, readiness: Readiness) -> dict[str, Any]:
    return {
        "skill": contract.name,
        "inputs": dict(readiness.inputs),
        "params": dict(readiness.params),
        "defaults_applied": list(readiness.defaults_applied),
    }
```

- [ ] **Step 6: Run the tests to verify they pass**

Run: `uv run pytest tests/test_paths_allowlist.py tests/test_agent_context.py -v`
Expected: all pass.

- [ ] **Step 7: Optional commit** (only if authorized)

```bash
git add app/execution/paths.py app/agent/context.py tests/test_paths_allowlist.py tests/test_agent_context.py
git commit -m "feat(agent): context upsert with revisions, readiness and proposal"
```

---

### Task 4: Interview templates, affirmation and state guards

**Files:**
- Create: `app/agent/interview.py`
- Test: `tests/test_agent_interview.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_agent_interview.py`:

```python
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.agent.context import Readiness
from app.agent.interview import (
    InvalidStateError,
    guard_active,
    guard_confirm,
    is_affirmative,
    next_question,
)
from app.skills.registry import discover

SKILLS_DIR = Path(__file__).resolve().parents[1] / "skills"


@pytest.fixture(scope="module")
def contract():
    return discover(SKILLS_DIR).get("differential_expression")


@pytest.mark.parametrize(
    "text",
    ["yes", "YES", " Ok! ", "run", "confirm", "go", "好", "确认。", "运行", "可以", " 是！ "],
)
def test_affirmative_words(text):
    assert is_affirmative(text) is True


@pytest.mark.parametrize("text", [None, "", "no", "not yet", "yes please wait", "改用 limma"])
def test_non_affirmative(text):
    assert is_affirmative(text) is False


def test_question_priority_missing_inputs(contract):
    readiness = Readiness(missing_inputs=["counts"], missing_params=["contrast"])
    question = next_question(contract, readiness)
    assert "counts" in question
    assert "路径" in question


def test_question_missing_param(contract):
    readiness = Readiness(missing_params=["contrast"])
    question = next_question(contract, readiness)
    assert "contrast" in question
    assert "可选值" not in question  # pattern, not enum


def test_question_inferred_confirmation(contract):
    readiness = Readiness(
        inferred_required=["contrast"],
        inferred_values={"contrast": "a_vs_b"},
    )
    question = next_question(contract, readiness)
    assert "contrast" in question and "a_vs_b" in question
    assert "确认" in question


def test_guard_confirm_rejects_wrong_state():
    with pytest.raises(InvalidStateError):
        guard_confirm(SimpleNamespace(state="interview"))


def test_guard_active_rejects_terminal():
    with pytest.raises(InvalidStateError):
        guard_active(SimpleNamespace(state="completed"))


def test_guard_confirm_allows_awaiting():
    guard_confirm(SimpleNamespace(state="awaiting_execution_approval"))
```

- [ ] **Step 2: Run to verify failure**

Run: `uv run pytest tests/test_agent_interview.py -v`
Expected: `ImportError` for `app.agent.interview`.

- [ ] **Step 3: Create the interview module**

Create `app/agent/interview.py`:

```python
"""Interview questions, affirmative detection and state-transition guards."""

from __future__ import annotations

from typing import Any

from app.agent.context import Readiness
from app.skills.contract import ParamSpec, SkillContract

AFFIRMATIVE_WORDS = frozenset(
    {"yes", "ok", "okay", "run", "confirm", "go", "好", "确认", "运行", "可以", "是"}
)
_PUNCT = " \t\r\n.!?。！？、，,;；:：\"'“”‘’"

TERMINAL_STATES = frozenset({"completed", "failed", "cancelled", "blocked"})


class InvalidStateError(RuntimeError):
    """Raised when a chat action is not legal in the task's current state."""


def is_affirmative(text: str | None) -> bool:
    """True only for a short, standalone affirmative token (punctuation-safe)."""
    if not text:
        return False
    return text.strip().lower().strip(_PUNCT) in AFFIRMATIVE_WORDS


def guard_active(task: Any) -> None:
    if task.state in TERMINAL_STATES:
        raise InvalidStateError(f"task is in terminal state {task.state!r}")


def guard_confirm(task: Any) -> None:
    guard_active(task)
    if task.state != "awaiting_execution_approval":
        raise InvalidStateError(
            "task is not awaiting execution approval "
            f"(state={task.state!r})"
        )


def _param_hint(spec: ParamSpec) -> str:
    parts: list[str] = []
    if spec.description:
        parts.append(spec.description)
    if spec.enum is not None:
        parts.append("可选值: " + "/".join(str(v) for v in spec.enum))
    elif spec.pattern is not None:
        parts.append(f"格式: {spec.pattern}")
    if spec.default is not None:
        parts.append(f"默认: {spec.default}")
    return "，".join(parts) if parts else spec.type


def next_question(contract: SkillContract, readiness: Readiness) -> str:
    """Ask one thing at a time, in the spec's priority order."""
    if readiness.missing_inputs:
        key = readiness.missing_inputs[0]
        description = contract.inputs[key].description
        suffix = f"（{description}）" if description else ""
        return f"请提供输入文件 {key}{suffix} 的绝对路径。"
    if readiness.missing_params:
        key = readiness.missing_params[0]
        return f"请确认参数 {key}（{_param_hint(contract.params[key])}）。"
    if readiness.inferred_required:
        key = readiness.inferred_required[0]
        value = readiness.inferred_values.get(key)
        return f"请确认 {key} = {value!r} 是否正确？"
    if readiness.error:
        return f"参数复核未通过，请重新描述分析参数（{readiness.error}）。"
    return "请补充分析需求。"
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `uv run pytest tests/test_agent_interview.py -v`
Expected: all pass.

- [ ] **Step 5: Optional commit** (only if authorized)

```bash
git add app/agent/interview.py tests/test_agent_interview.py
git commit -m "feat(agent): interview questions, affirmation and state guards"
```

---

### Task 5: Shared execution service + `/execute` refactor (behavior unchanged)

**Files:**
- Create: `app/execution/service.py`
- Modify: `app/api/v1/execute.py`
- Test: existing `tests/test_api_execute.py`, `tests/test_runner.py`, `tests/test_de_skill_e2e.py` must stay green.

- [ ] **Step 1: Run the regression baseline before refactoring**

Run: `uv run pytest tests/test_api_execute.py tests/test_runner.py tests/test_de_skill_e2e.py -q`
Expected: 17 passed (7 + 7 + 3).

- [ ] **Step 2: Create the service module**

Create `app/execution/service.py`:

```python
"""Shared execution service: run a skill and persist artifacts + provenance.

Used by both the explicit ``/execute`` endpoint and the conversational chat
endpoint (confirm-then-execute). The service **flushes** but never commits; the
caller owns the transaction so chat can record messages/state atomically.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Artifact, ProvenanceRecord, Task
from app.execution.runner import RunResult, run_skill
from app.execution.workspace import TaskWorkspace
from app.skills.contract import SkillContract


@dataclass
class ExecutionOutcome:
    run_id: str
    result: RunResult
    summary: dict | None
    inference_type: str | None
    workspace: Path


def read_summary(contract: SkillContract, workspace: Path) -> dict | None:
    for output in contract.outputs:
        if output.kind == "report" and output.path.endswith(".json"):
            path = Path(workspace) / output.path
            if path.is_file():
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    return None
                return data if isinstance(data, dict) else None
    return None


def execute_and_record(
    db: Session,
    task: Task,
    contract: SkillContract,
    inputs: dict[str, Path],
    params: dict[str, Any],
    data_dir: str | Path,
    *,
    confirmed_by: str | None = None,
    trigger_message_id: str | None = None,
) -> ExecutionOutcome:
    run_id = uuid.uuid4().hex[:12]
    workspace = TaskWorkspace.create(
        Path(data_dir) / "workspaces",
        task.project_id,
        task.id,
        run_id=run_id,
    )

    result = run_skill(
        contract, inputs=inputs, params=params, workspace=workspace
    )

    summary = read_summary(contract, workspace.root)
    inference_type = summary.get("inference_type") if summary else None
    if inference_type not in ("confirmatory", "exploratory"):
        inference_type = None

    for artifact in result.artifacts:
        abs_path = (workspace.root / artifact.path).resolve()
        db.add(
            Artifact(
                task_id=task.id,
                kind=artifact.kind,
                path=str(abs_path),
                sha256=artifact.sha256,
                size_bytes=artifact.size_bytes,
                inference_type=inference_type,
                meta_json={
                    "artifact": artifact.artifact,
                    "skill": contract.name,
                    "run_id": run_id,
                },
            )
        )

    payload: dict[str, Any] = {
        "skill": contract.name,
        "version": contract.version,
        "run_id": run_id,
        "params": result.params,
        "inputs": result.inputs,
        "input_hashes": result.input_hashes,
        "exit_code": result.exit_code,
        "ok": result.ok,
        "workspace": str(workspace.root),
    }
    if confirmed_by is not None:
        payload["confirmed_by"] = confirmed_by
    if trigger_message_id is not None:
        payload["trigger_message_id"] = trigger_message_id
    db.add(
        ProvenanceRecord(
            task_id=task.id, record_type="skill_run", payload_json=payload
        )
    )
    db.flush()

    return ExecutionOutcome(
        run_id=run_id,
        result=result,
        summary=summary,
        inference_type=inference_type,
        workspace=workspace.root,
    )
```

- [ ] **Step 3: Refactor `execute.py` to delegate**

Replace the contents of `app/api/v1/execute.py` with:

```python
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.schemas import (
    ArtifactOut,
    ExecuteRequest,
    ExecuteResponse,
    RunArtifactOut,
)
from app.core.config import Settings, get_settings
from app.db.base import get_db
from app.db.models import Artifact, Task
from app.execution.paths import PathNotAllowedError, ensure_allowed_files
from app.execution.runner import ExecutionError
from app.execution.service import ExecutionOutcome, execute_and_record
from app.skills.contract import SkillContractError
from app.skills.registry import discover

router = APIRouter(prefix="/tasks", tags=["execute"])


def _to_run_artifacts(outcome: ExecutionOutcome) -> list[RunArtifactOut]:
    return [
        RunArtifactOut(
            artifact=artifact.artifact,
            kind=artifact.kind,
            path=str((outcome.workspace / artifact.path).resolve()),
            size_bytes=artifact.size_bytes,
            sha256=artifact.sha256,
        )
        for artifact in outcome.result.artifacts
    ]


@router.post("/{task_id}/execute", response_model=ExecuteResponse)
def execute_task(
    task_id: str,
    payload: ExecuteRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="task not found")

    try:
        registry = discover(settings.skills_dir)
    except SkillContractError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    try:
        contract = registry.get(payload.skill)
    except SkillContractError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    try:
        inputs = ensure_allowed_files(payload.inputs, settings.allowed_root_list())
    except PathNotAllowedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    try:
        outcome = execute_and_record(
            db, task, contract, inputs, payload.params, settings.data_dir
        )
    except SkillContractError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ExecutionError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc

    db.commit()
    result = outcome.result
    return ExecuteResponse(
        task_id=task.id,
        run_id=outcome.run_id,
        skill=result.skill,
        ok=result.ok,
        exit_code=result.exit_code,
        params=result.params,
        inputs=result.inputs,
        input_hashes=result.input_hashes,
        summary=outcome.summary,
        artifacts=_to_run_artifacts(outcome),
        workspace=str(outcome.workspace),
        stdout=result.stdout,
        stderr=result.stderr,
    )


@router.get("/{task_id}/artifacts", response_model=list[ArtifactOut])
def list_artifacts(task_id: str, db: Session = Depends(get_db)):
    if db.get(Task, task_id) is None:
        raise HTTPException(status_code=404, detail="task not found")
    stmt = (
        select(Artifact)
        .where(Artifact.task_id == task_id)
        .order_by(Artifact.created_at)
    )
    return list(db.execute(stmt).scalars())
```

- [ ] **Step 4: Run the regression tests**

Run: `uv run pytest tests/test_api_execute.py tests/test_runner.py tests/test_de_skill_e2e.py -q`
Expected: 17 passed. If any response field changed, fix `execute.py` — this task must not alter external behavior.

- [ ] **Step 5: Run the full suite**

Run: `uv run pytest -q`
Expected: all tests pass. The 63 tests that passed before this plan must remain green; the agent unit tests added in Tasks 1–4 add to the total. If any previously passing test fails, stop and fix.

- [ ] **Step 6: Optional commit** (only if authorized)

```bash
git add app/execution/service.py app/api/v1/execute.py
git commit -m "refactor(execution): extract shared execute_and_record service"
```

---

### Task 6: Chat schemas, router and endpoint

**Files:**
- Modify: `app/api/v1/schemas.py`
- Create: `app/api/v1/chat.py`
- Modify: `app/api/v1/router.py`
- Modify: `README.md`

- [ ] **Step 1: Add the schemas**

Append to `app/api/v1/schemas.py` (after `ContextItemOut`):

```python
class ChatRequest(BaseModel):
    content: str | None = None
    action: str = "message"  # message | confirm_run
    attachments: dict[str, str] = {}
    skill: str | None = None


class ProposalOut(BaseModel):
    skill: str
    inputs: dict[str, str]
    params: dict[str, Any]
    defaults_applied: list[str] = []


class ChatResponse(BaseModel):
    task_id: str
    state: str
    action: str
    assistant: MessageOut
    missing_fields: list[str]
    question: str | None
    proposal: ProposalOut | None
    context: list[ContextItemOut]
    execution: ExecuteResponse | None
    degraded: bool
    note: str | None
```

- [ ] **Step 2: Create the chat endpoint**

Create `app/api/v1/chat.py`:

```python
"""Conversational endpoint: extract -> interview -> confirm -> execute.

The LLM only proposes field patches; every value is validated against the
skill contract, and ``agent_inferred`` values never become confirmed without an
explicit user turn. Confirmation is in-conversation and is NOT a tamper-proof
approval record.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.agent.context import (
    build_proposal,
    compute_readiness,
    get_context_map,
    list_context,
    required_keys,
    upsert_field,
)
from app.agent.extract import ExtractionResult, extract_turn, select_skill
from app.agent.interview import (
    InvalidStateError,
    guard_active,
    guard_confirm,
    is_affirmative,
    next_question,
)
from app.agent.llm import DisabledProvider, LLMProvider, get_llm_provider
from app.api.v1.schemas import (
    ChatRequest,
    ChatResponse,
    ExecuteResponse,
    ProposalOut,
    RunArtifactOut,
)
from app.core.config import Settings, get_settings
from app.db.base import get_db
from app.db.models import ConversationMessage, Task
from app.execution.paths import PathNotAllowedError, ensure_allowed_files
from app.execution.runner import ExecutionError
from app.execution.service import ExecutionOutcome, execute_and_record
from app.skills.contract import SkillContract, SkillContractError
from app.skills.registry import SkillRegistry, discover

router = APIRouter(prefix="/tasks", tags=["chat"])

VALID_ACTIONS = ("message", "confirm_run")


def _add_message(
    db: Session, task_id: str, role: str, message_type: str, content: str
) -> ConversationMessage:
    message = ConversationMessage(
        task_id=task_id, role=role, message_type=message_type, content=content
    )
    db.add(message)
    db.flush()
    db.refresh(message)
    return message


def _join_notes(*notes: str) -> str | None:
    items = [note for note in notes if note]
    return "; ".join(items) if items else None


def _proposal_text(proposal: dict) -> str:
    lines = [f"准备执行技能 {proposal['skill']}。", "输入："]
    lines += [f"- {key}: {value}" for key, value in proposal["inputs"].items()]
    lines.append("参数：")
    lines += [f"- {key}: {value}" for key, value in proposal["params"].items()]
    if proposal["defaults_applied"]:
        lines.append("默认项：" + "、".join(proposal["defaults_applied"]))
    lines.append("确认无误请回复“确认/运行”，或使用 action=confirm_run。")
    return "\n".join(lines)


def _result_text(outcome: ExecutionOutcome) -> str:
    summary = outcome.summary or {}
    return (
        f"分析完成（{summary.get('method')}，{summary.get('inference_type')}）。"
        f"显著基因 {summary.get('n_significant')} 个"
        f"（上调 {summary.get('n_up')}，下调 {summary.get('n_down')}）。"
        "产物已写入任务工作区。"
    )


def _exec_response(outcome: ExecutionOutcome, task_id: str) -> ExecuteResponse:
    result = outcome.result
    artifacts = [
        RunArtifactOut(
            artifact=artifact.artifact,
            kind=artifact.kind,
            path=str((outcome.workspace / artifact.path).resolve()),
            size_bytes=artifact.size_bytes,
            sha256=artifact.sha256,
        )
        for artifact in result.artifacts
    ]
    return ExecuteResponse(
        task_id=task_id,
        run_id=outcome.run_id,
        skill=result.skill,
        ok=result.ok,
        exit_code=result.exit_code,
        params=result.params,
        inputs=result.inputs,
        input_hashes=result.input_hashes,
        summary=outcome.summary,
        artifacts=artifacts,
        workspace=str(outcome.workspace),
        stdout=result.stdout,
        stderr=result.stderr,
    )


def _resolve_contract(
    registry: SkillRegistry, task: Task, payload: ChatRequest, llm: LLMProvider | None
) -> tuple[SkillContract | None, str | None]:
    if payload.skill:
        try:
            return registry.get(payload.skill), None
        except SkillContractError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
    names = registry.names()
    if task.analysis_type in names:
        return registry.get(task.analysis_type), None
    if len(names) == 1:
        return registry.get(names[0]), None
    chosen = select_skill(names, payload.content, llm)
    if chosen is not None:
        return registry.get(chosen), None
    return None, "请选择技能：" + "、".join(names)


@router.post("/{task_id}/chat", response_model=ChatResponse)
def chat(
    task_id: str,
    payload: ChatRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    llm: LLMProvider | None = Depends(get_llm_provider),
):
    if payload.action not in VALID_ACTIONS:
        raise HTTPException(status_code=422, detail=f"invalid action {payload.action!r}")

    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="task not found")
    try:
        guard_active(task)
    except InvalidStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if task.state == "created":
        task.state = "understanding"

    try:
        registry = discover(settings.skills_dir)
    except SkillContractError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    contract, skill_question = _resolve_contract(registry, task, payload, llm)
    if contract is None:
        _add_message(db, task.id, "user", "text", payload.content or "")
        task.state = "interview"
        assistant = _add_message(db, task.id, "agent", "question", skill_question or "")
        db.commit()
        return ChatResponse(
            task_id=task.id,
            state=task.state,
            action=payload.action,
            assistant=assistant,
            missing_fields=[],
            question=skill_question,
            proposal=None,
            context=list_context(db, task.id),
            execution=None,
            degraded=False,
            note=None,
        )

    roots = settings.allowed_root_list()
    task.analysis_type = contract.name

    wants_confirm = payload.action == "confirm_run" or (
        task.state == "awaiting_execution_approval"
        and not payload.attachments
        and is_affirmative(payload.content)
    )

    if wants_confirm:
        try:
            guard_confirm(task)
        except InvalidStateError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        user_message = _add_message(
            db, task.id, "user", "text", payload.content or "(confirm_run)"
        )
        readiness = compute_readiness(
            contract, get_context_map(db, task.id), roots
        )
        if not readiness.ready:
            task.state = "interview"
            question = next_question(contract, readiness)
            assistant = _add_message(db, task.id, "agent", "question", question)
            db.commit()
            return ChatResponse(
                task_id=task.id,
                state=task.state,
                action=payload.action,
                assistant=assistant,
                missing_fields=readiness.missing,
                question=question,
                proposal=None,
                context=list_context(db, task.id),
                execution=None,
                degraded=False,
                note=None,
            )

        try:
            inputs = ensure_allowed_files(readiness.inputs, roots)
        except PathNotAllowedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

        task.state = "executing"
        db.flush()
        try:
            outcome = execute_and_record(
                db,
                task,
                contract,
                inputs,
                readiness.params,
                settings.data_dir,
                confirmed_by="user_turn",
                trigger_message_id=user_message.id,
            )
        except SkillContractError as exc:
            task.state = "failed"
            _add_message(db, task.id, "agent", "error", f"执行参数校验失败：{exc}")
            db.commit()
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except ExecutionError as exc:
            task.state = "failed"
            _add_message(db, task.id, "agent", "error", f"执行失败：{exc}")
            db.commit()
            raise HTTPException(status_code=504, detail=str(exc)) from exc

        execution = _exec_response(outcome, task.id)
        if not outcome.result.ok:
            task.state = "failed"
            assistant = _add_message(
                db,
                task.id,
                "agent",
                "error",
                f"执行失败（exit_code={outcome.result.exit_code}）。"
                "请检查输入或参数后重试。",
            )
        else:
            task.state = "completed"
            assistant = _add_message(
                db, task.id, "agent", "result", _result_text(outcome)
            )
        db.commit()
        return ChatResponse(
            task_id=task.id,
            state=task.state,
            action=payload.action,
            assistant=assistant,
            missing_fields=[],
            question=None,
            proposal=None,
            context=list_context(db, task.id),
            execution=execution,
            degraded=False,
            note=None,
        )

    # --- extraction / correction branch -------------------------------------
    unknown = set(payload.attachments) - set(contract.inputs)
    if unknown:
        raise HTTPException(
            status_code=422, detail=f"unknown attachment key(s): {sorted(unknown)}"
        )
    try:
        attachment_paths = ensure_allowed_files(payload.attachments, roots)
    except PathNotAllowedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    for key, path in attachment_paths.items():
        if not path.is_file():
            raise HTTPException(
                status_code=422, detail=f"attachment {key!r} not found: {path}"
            )

    _add_message(db, task.id, "user", "text", payload.content or "")
    required = set(required_keys(contract))
    for key, path in attachment_paths.items():
        upsert_field(
            db,
            task_id=task.id,
            key=key,
            value=str(path),
            status="file_verified",
            source="attachment",
            evidence=None,
            is_required=key in required,
        )

    ctx_map = get_context_map(db, task.id)
    pre = compute_readiness(contract, ctx_map, roots)
    notes: list[str] = []

    no_llm = llm is None or isinstance(llm, DisabledProvider)
    if (
        is_affirmative(payload.content)
        and not payload.attachments
        and not pre.missing_inputs
        and not pre.missing_params
        and pre.inferred_required
    ):
        key = pre.inferred_required[0]
        row = ctx_map[key]
        value = (row.value_json or {}).get("value")
        upsert_field(
            db,
            task_id=task.id,
            key=key,
            value=value,
            status="user_confirmed",
            source="user_text",
            evidence="user confirmed in interview",
            is_required=key in required,
        )
        result = ExtractionResult(
            skill=None,
            fields=[],
            degraded=no_llm,
            note=f"confirmed inferred field: {key}",
        )
    else:
        result = extract_turn(
            payload.content,
            contract=contract,
            provider=llm,
            allowed_skills=registry.names(),
        )

    notes.append(result.note or "")
    ctx_map = get_context_map(db, task.id)
    for patch in result.fields:
        if patch.key in contract.inputs:
            row = ctx_map.get(patch.key)
            if row is not None and row.status == "file_verified":
                continue  # structured attachments win over free text
            raw = str(patch.value)
            path = Path(raw).resolve()
            if not path.is_file():
                notes.append(f"ignored {patch.key} path (file not found): {raw}")
                continue
            try:
                ensure_allowed_files({patch.key: path}, roots)
            except PathNotAllowedError:
                notes.append(f"ignored {patch.key} path (outside allowed roots): {raw}")
                continue
            ctx_map[patch.key] = upsert_field(
                db,
                task_id=task.id,
                key=patch.key,
                value=str(path),
                status="user_confirmed",
                source=patch.source,
                evidence=patch.evidence,
                is_required=patch.key in required,
            )
        else:
            ctx_map[patch.key] = upsert_field(
                db,
                task_id=task.id,
                key=patch.key,
                value=patch.value,
                status=patch.status,
                source=patch.source,
                evidence=patch.evidence,
                is_required=patch.key in required,
            )

    readiness = compute_readiness(contract, get_context_map(db, task.id), roots)
    note = _join_notes(*notes)

    if readiness.ready:
        proposal = build_proposal(contract, readiness)
        task.state = "awaiting_execution_approval"
        assistant = _add_message(
            db, task.id, "agent", "approval_request", _proposal_text(proposal)
        )
        db.commit()
        return ChatResponse(
            task_id=task.id,
            state=task.state,
            action=payload.action,
            assistant=assistant,
            missing_fields=[],
            question=None,
            proposal=ProposalOut(**proposal),
            context=list_context(db, task.id),
            execution=None,
            degraded=result.degraded,
            note=note,
        )

    task.state = "interview"
    question = next_question(contract, readiness)
    assistant = _add_message(db, task.id, "agent", "question", question)
    db.commit()
    return ChatResponse(
        task_id=task.id,
        state=task.state,
        action=payload.action,
        assistant=assistant,
        missing_fields=readiness.missing,
        question=question,
        proposal=None,
        context=list_context(db, task.id),
        execution=None,
        degraded=result.degraded,
        note=note,
    )
```

- [ ] **Step 3: Register the router**

Modify `app/api/v1/router.py`:

```python
from fastapi import APIRouter

from app.api.v1 import chat, context, execute, health, messages, projects, skills, tasks

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(projects.router)
api_router.include_router(tasks.router)
api_router.include_router(messages.router)
api_router.include_router(context.router)
api_router.include_router(skills.router)
api_router.include_router(execute.router)
api_router.include_router(chat.router)
```

- [ ] **Step 4: Smoke-check imports and routes**

Run:

```bash
uv run python -c "from app.main import app; print(sorted({r.path for r in app.routes if 'chat' in r.path}))"
```

Expected output includes `/api/v1/tasks/{task_id}/chat`.

- [ ] **Step 5: Update the README**

In `README.md`, after the "技能执行（薄切片）" section's `查产物` bullet, add:

````markdown
## 对话式参数确认与执行（M3 子集）

`POST /api/v1/tasks/<task_id>/chat` 将自由文本抽取为结构化上下文，只追问缺失/未确认字段，
在用户显式确认后调用同一执行引擎：

```bash
curl -X POST http://127.0.0.1:8000/api/v1/tasks/<task_id>/chat \
  -H 'Content-Type: application/json' \
  -d '{"content": "比较 treated 和 control，用 edger", "action": "message",
       "attachments": {"counts": "/abs/counts.csv", "group": "/abs/group.csv"}}'
# 返回 pending proposal 后：
curl -X POST http://127.0.0.1:8000/api/v1/tasks/<task_id>/chat \
  -H 'Content-Type: application/json' -d '{"action": "confirm_run"}'
```

无 LLM（`RDA_LLM_PROVIDER=disabled`）时走确定性规则抽取并在响应中标记 `degraded=true`；
LLM 仅做“文本→字段补丁”，核心统计仍 100% 来自技能库。会话内确认**不是**不可篡改审批，
不写 `ApprovalRecord`/`Execution`，仅记录 `Artifact` 与 `ProvenanceRecord`（`confirmed_by=user_turn`）。
````

Then replace the honesty bullet that says "技能执行**尚无** LLM 意图抽取/多轮参数确认（M3）..." with:

```markdown
- 技能执行已具备 M3 子集的 LLM 抽取 + 多轮参数确认 + 会话内确认后执行；**尚无**完整
  `AnalysisPlan`/`ApprovalRecord` 双重审批与执行取消。
```

- [ ] **Step 6: Run the existing suite (no chat tests yet)**

Run: `uv run pytest -q`
Expected: no failures. Fix import/route errors before moving on.

- [ ] **Step 7: Optional commit** (only if authorized)

```bash
git add app/api/v1/chat.py app/api/v1/schemas.py app/api/v1/router.py ../README.md
git commit -m "feat(api): conversational chat endpoint with confirm-then-execute"
```

---

### Task 7: Chat integration tests

**Files:**
- Test: `tests/test_api_chat.py`

- [ ] **Step 1: Write the integration tests**

Create `tests/test_api_chat.py`:

```python
import csv
import json
from pathlib import Path

from app.agent.llm import LLMError, get_llm_provider
from app.core.config import Settings, get_settings
from app.db.base import get_db
from app.main import app

N_GENES = 60
SAMPLES = ["S1", "S2", "S3", "S4", "S5", "S6"]
TREATED = {"S4", "S5", "S6"}
SKILLS_DIR = Path(__file__).resolve().parents[1] / "skills"


class FakeProvider:
    def __init__(self, payload):
        self.payload = payload

    def complete_json(self, system, user):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


def _write_fixtures(root: Path) -> tuple[Path, Path]:
    genes = [f"g{i:02d}" for i in range(1, N_GENES + 1)]
    base = {g: 40 + (i * 17) % 50 for i, g in enumerate(genes)}
    counts = root / "counts.csv"
    with counts.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["gene", *SAMPLES])
        for gene in genes:
            row = []
            for sample in SAMPLES:
                value = base[gene]
                if sample in TREATED and gene == "g01":
                    value *= 8
                elif sample in TREATED and gene == "g02":
                    value = max(1, value // 8)
                row.append(int(value))
            writer.writerow([gene, *row])
    group = root / "group.csv"
    with group.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["sample", "group"])
        for sample in SAMPLES:
            writer.writerow([sample, "treated" if sample in TREATED else "control"])
    return counts, group


def _use_settings(tmp_path: Path, *, allowed: Path | None = None) -> Settings:
    settings = Settings(
        env="test",
        allowed_data_roots=str(allowed if allowed is not None else tmp_path),
        data_dir=str(tmp_path / "data"),
        skills_dir=str(SKILLS_DIR),
        llm_provider="disabled",
    )
    app.dependency_overrides[get_settings] = lambda: settings
    return settings


def _make_task(client) -> dict:
    project = client.post("/api/v1/projects", json={"name": "p"}).json()
    return client.post(
        "/api/v1/tasks", json={"project_id": project["id"], "title": "chat"}
    ).json()


def _override_llm(provider):
    app.dependency_overrides[get_llm_provider] = lambda: provider


def _db():
    return next(app.dependency_overrides[get_db]())


def test_three_turn_flow_executes(client, tmp_path):
    _use_settings(tmp_path)
    _override_llm(
        FakeProvider(
            json.dumps(
                {
                    "skill": "differential_expression",
                    "fields": [
                        {
                            "key": "contrast",
                            "value": "treated_vs_control",
                            "status": "user_confirmed",
                            "evidence": "比较 treated 和 control",
                        }
                    ],
                }
            )
        )
    )
    task = _make_task(client)
    counts, group = _write_fixtures(tmp_path)

    first = client.post(
        f"/api/v1/tasks/{task['id']}/chat",
        json={"content": "比较 treated 和 control 的表达差异"},
    )
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["state"] == "interview"
    assert "counts" in body["missing_fields"]
    assert body["question"] and "counts" in body["question"]
    assert body["degraded"] is False

    second = client.post(
        f"/api/v1/tasks/{task['id']}/chat",
        json={
            "content": "数据见附件",
            "attachments": {"counts": str(counts), "group": str(group)},
        },
    )
    assert second.status_code == 200, second.text
    body = second.json()
    assert body["state"] == "awaiting_execution_approval"
    assert body["proposal"]["params"]["contrast"] == "treated_vs_control"
    assert set(body["proposal"]["inputs"]) == {"counts", "group"}
    assert body["assistant"]["message_type"] == "approval_request"

    third = client.post(f"/api/v1/tasks/{task['id']}/chat", json={"content": "是"})
    assert third.status_code == 200, third.text
    body = third.json()
    assert body["state"] == "completed"
    assert body["execution"]["ok"] is True
    assert {a["artifact"] for a in body["execution"]["artifacts"]} == {
        "de_result",
        "de_summary",
        "volcano",
    }

    detail = client.get(f"/api/v1/tasks/{task['id']}").json()
    assert detail["state"] == "completed"
    assert client.get(f"/api/v1/tasks/{task['id']}/artifacts").json() != []

    from sqlalchemy import select

    from app.db.models import ProvenanceRecord

    db = _db()
    try:
        record = db.execute(
            select(ProvenanceRecord).where(ProvenanceRecord.task_id == task["id"])
        ).scalar_one()
    finally:
        db.close()
    assert record.payload_json["confirmed_by"] == "user_turn"
    assert record.payload_json["trigger_message_id"]


def test_rule_fallback_is_ready_in_one_turn(client, tmp_path):
    _use_settings(tmp_path)  # llm_provider=disabled -> provider None
    task = _make_task(client)
    counts, group = _write_fixtures(tmp_path)

    resp = client.post(
        f"/api/v1/tasks/{task['id']}/chat",
        json={
            "content": (
                f"用 edger 比较 treated vs control，counts 在 {counts}，group 在 {group}"
            )
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["degraded"] is True
    assert "rule-based" in body["note"]
    assert body["state"] == "awaiting_execution_approval"
    assert body["proposal"]["params"]["contrast"] == "treated_vs_control"
    assert body["proposal"]["params"]["method"] == "edger"
    assert set(body["proposal"]["inputs"]) == {"counts", "group"}


def test_inferred_required_needs_confirmation(client, tmp_path):
    _use_settings(tmp_path)
    _override_llm(
        FakeProvider(
            json.dumps(
                {
                    "skill": "differential_expression",
                    "fields": [
                        {
                            "key": "contrast",
                            "value": "treated_vs_control",
                            "status": "agent_inferred",
                            "evidence": "probably",
                        },
                        {
                            "key": "method",
                            "value": "edger",
                            "status": "agent_inferred",
                            "evidence": "probably",
                        },
                    ],
                }
            )
        )
    )
    task = _make_task(client)
    counts, group = _write_fixtures(tmp_path)

    resp = client.post(
        f"/api/v1/tasks/{task['id']}/chat",
        json={"attachments": {"counts": str(counts), "group": str(group)}},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["state"] == "interview"
    assert body["missing_fields"] == ["contrast"]
    assert "contrast" in body["question"]

    confirmed = client.post(
        f"/api/v1/tasks/{task['id']}/chat", json={"content": "是"}
    )
    assert confirmed.status_code == 200, confirmed.text
    body = confirmed.json()
    assert body["state"] == "awaiting_execution_approval"
    # Optional inferred value was NOT written into the proposal; default applies.
    assert "method" not in body["proposal"]["params"]
    assert "method" in body["proposal"]["defaults_applied"]


def test_correction_replaces_proposal_without_executing(client, tmp_path):
    _use_settings(tmp_path)
    task = _make_task(client)
    counts, group = _write_fixtures(tmp_path)

    ready = client.post(
        f"/api/v1/tasks/{task['id']}/chat",
        json={
            "content": f"比较 treated vs control，counts 在 {counts}，group 在 {group}",
        },
    )
    assert ready.status_code == 200, ready.text
    assert ready.json()["state"] == "awaiting_execution_approval"
    assert ready.json()["proposal"]["params"].get("method") is None

    corrected = client.post(
        f"/api/v1/tasks/{task['id']}/chat", json={"content": "改用 limma"}
    )
    assert corrected.status_code == 200, corrected.text
    body = corrected.json()
    assert body["state"] == "awaiting_execution_approval"
    assert body["proposal"]["params"]["method"] == "limma"
    assert body["execution"] is None

    assert client.get(f"/api/v1/tasks/{task['id']}/artifacts").json() == []


def test_attachment_outside_roots_403(client, tmp_path):
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    _use_settings(tmp_path, allowed=allowed)
    task = _make_task(client)
    counts, group = _write_fixtures(tmp_path)  # under tmp_path, not allowed/

    resp = client.post(
        f"/api/v1/tasks/{task['id']}/chat",
        json={"attachments": {"counts": str(counts), "group": str(group)}},
    )
    assert resp.status_code == 403
    assert "allowed" in resp.json()["detail"]


def test_unknown_attachment_key_422(client, tmp_path):
    _use_settings(tmp_path)
    task = _make_task(client)
    counts, _ = _write_fixtures(tmp_path)

    resp = client.post(
        f"/api/v1/tasks/{task['id']}/chat",
        json={"attachments": {"not_a_key": str(counts)}},
    )
    assert resp.status_code == 422


def test_missing_attachment_file_422(client, tmp_path):
    _use_settings(tmp_path)
    task = _make_task(client)
    missing = tmp_path / "counts.csv"  # never created

    resp = client.post(
        f"/api/v1/tasks/{task['id']}/chat",
        json={"attachments": {"counts": str(missing)}},
    )
    assert resp.status_code == 422


def test_terminal_task_409(client, tmp_path):
    _use_settings(tmp_path)
    task = _make_task(client)

    from app.db.models import Task

    db = _db()
    try:
        row = db.get(Task, task["id"])
        row.state = "completed"
        db.commit()
    finally:
        db.close()

    resp = client.post(
        f"/api/v1/tasks/{task['id']}/chat", json={"content": "hello"}
    )
    assert resp.status_code == 409


def test_confirm_run_without_proposal_409(client, tmp_path):
    _use_settings(tmp_path)
    task = _make_task(client)
    resp = client.post(
        f"/api/v1/tasks/{task['id']}/chat",
        json={"action": "confirm_run"},
    )
    assert resp.status_code == 409


def test_extraction_failure_still_answers(client, tmp_path):
    _use_settings(tmp_path)
    _override_llm(FakeProvider(LLMError("provider down")))
    task = _make_task(client)

    resp = client.post(
        f"/api/v1/tasks/{task['id']}/chat", json={"content": "treated vs control"}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["degraded"] is True
    assert body["state"] == "interview"  # path missing, still asking
```

- [ ] **Step 2: Run the chat tests**

Run: `uv run pytest tests/test_api_chat.py -v`
Expected: all pass. These exercise real host `Rscript` for the confirm-run test.

- [ ] **Step 3: Run the full suite**

Run: `uv run pytest -q`
Expected: all pass, including the prior 63 and the new agent/chat tests. If any fail, fix the code — do not weaken assertions.

- [ ] **Step 4: Manual end-to-end smoke (optional but recommended)**

```bash
RDA_ALLOWED_DATA_ROOTS=/tmp/rda_smoke RDA_LLM_PROVIDER=disabled \
  uv run uvicorn app.main:app --host 127.0.0.1 --port 8031 &
```

Then create a project/task, write `/tmp/rda_smoke/{counts,group}.csv`, POST a one-shot rule message, verify
`state=awaiting_execution_approval`, POST `{"action":"confirm_run"}`, verify `state=completed`.
Stop the server afterwards.

- [ ] **Step 5: Optional commit** (only if authorized)

```bash
git add tests/test_api_chat.py
git commit -m "test(chat): end-to-end interview, rule fallback and guards"
```

---

## Plan Self-Review

**Spec coverage**
- §3 components: `llm.py` (Task 1), `extract.py` (Task 2), `context.py` (Task 3), `interview.py` (Task 4), `execution/service.py` (Task 5), `chat.py` + schemas (Task 6). ✅
- §4 data mapping: context upsert + revisions with `value_json={"value": …}` and four statuses (Task 3); message roles/types (Task 6); state transitions (Tasks 4/6); artifacts + provenance with `confirmed_by`/`trigger_message_id`, no `ApprovalRecord`/`Execution` (Task 5). ✅
- §5 flow: terminal 409, `created→understanding`, skill selection/remembering via `task.analysis_type`, message persistence, confirm branch, extraction branch with attachment key/allow-list/existence checks, readiness, proposal (Task 6). ✅
- §6 extraction contract: strict JSON, fenced stripping, whitelist/param validation with notes, status normalization, degraded fallback; rule extractor for contrast/method/expression type/existing paths (Task 2). ✅
- §7 required set/completion/agent_inferred semantics/proposal re-validation via `validate_params`/question priority (Tasks 3–4, used in Task 6). ✅
- §8 affirmation via `action` + deterministic word list with punctuation tolerance (Task 4, Task 6). ✅
- §9 security: allow-list for attachments and text paths, LLM patches only, inferred never silently confirmed, explicit `degraded` (Tasks 2–3, 6). ✅
- §10 API: request/response fields and status codes (Tasks 5–7 tests). ✅
- §11 shared service signature and non-committing flush (Task 5). ✅
- §12 tests: unit + all five integration scenarios, plus regression (Tasks 1–7). ✅
- §13 decisions reflected. ✅

**Placeholder scan:** no TBD/TODO; every code step contains complete code; all referenced symbols are defined in an earlier task.

**Type consistency:** `FieldPatch(key, value, status, source, evidence)`, `ExtractionResult(skill, fields, degraded, note)`, `Readiness` fields (`missing_inputs`, `missing_params`, `inferred_required`, `inferred_values`, `inputs`, `params`, `defaults_applied`, `error`), `ExecutionOutcome(run_id, result, summary, inference_type, workspace)`, and `execute_and_record(..., *, confirmed_by, trigger_message_id)` are used consistently across tasks.

**Known deviation to flag at execution time:** spec §5 says multi-skill routing uses the provider; Task 6 implements that via `select_skill`, but the repository currently contains one skill, so the multi-skill path is only covered by `select_skill` unit tests. This is acceptable for the M3 subset (design §2 non-goals).

---

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-11-30-rda-m3-interview.md`. Two execution options:

1. **Subagent-Driven (recommended)** — fresh subagent per task, review between tasks.
2. **Inline Execution** — execute tasks in this session with checkpoints.

Which approach?
