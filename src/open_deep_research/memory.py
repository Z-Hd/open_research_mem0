"""Mem0-backed memory helpers for the Deep Research workflow."""

import asyncio
import json
import logging
import os
from functools import lru_cache
from typing import Any, Optional
from uuid import uuid4

from open_deep_research.configuration import Configuration

logger = logging.getLogger(__name__)

SESSION_CAPTURE_INSTRUCTIONS = """
Extract durable facts that are useful later in this same research run.
Prioritize:
- clarified task boundaries
- research brief refinements
- key intermediate findings
- completed subtopics and remaining gaps

Do not store:
- tool noise
- duplicated citations
- generic acknowledgements
- temporary reasoning chatter
""".strip()

LONG_TERM_CAPTURE_INSTRUCTIONS = """
Extract only information that remains useful across future research sessions.
Prioritize:
- stable user preferences
- recurring reporting preferences
- durable project context
- standing research constraints
- long-lived areas of interest

Do not store:
- one-off facts from a single report
- transient intermediate findings
- raw tool output
- credentials or secrets
""".strip()

AGENT_CAPTURE_INSTRUCTIONS = {
    "supervisor": """
Extract only cross-topic, reusable delegation and research-planning strategy for the supervisor role.
Only store durable supervisory heuristics that would still help this same role manage a different future research task.

Store only if the memory is clearly about HOW the supervisor plans, delegates, evaluates progress, or decides when to stop.
If the content is mostly about WHAT this specific research task concluded, do not store anything.

Prioritize:
- repeatable task decomposition patterns
- reusable delegation heuristics
- stable progress-evaluation criteria
- durable stopping criteria
- reusable methods for deciding when to split work in parallel versus keep it sequential

Good examples:
- "For comparison tasks, split work by entity first, then reunify around shared evaluation dimensions."
- "Use a single researcher unless the task naturally decomposes into independent strands with low overlap."
- "Stop delegating when the last two sub-results are mostly redundant and the answer can already be synthesized."

Do not store:
- user-specific preferences
- one-off research findings
- task-specific facts or conclusions
- temporary decisions caused only by the current task
- raw notes from delegated sub-researchers

When in doubt, prefer storing nothing rather than storing task-specific content.
""".strip(),
    "researcher": """
Extract only cross-topic, reusable research methodology for the researcher role.
Only store durable heuristics that would still improve how this role researches a different future topic.

Store only if the memory is clearly about HOW the researcher searches, validates, narrows, or synthesizes evidence.
If the content is mostly about WHAT this specific task discovered, do not store anything.

Prioritize:
- source validation habits
- durable search sequencing strategy
- reusable evidence-gathering heuristics
- repeatable ways to narrow broad queries into targeted follow-ups
- stable habits for cross-checking claims across source types

Good examples:
- "Start with official documentation and primary sources, then use secondary sources only to fill gaps or find counterpoints."
- "After a broad search, convert open questions into targeted searches around definitions, constraints, and edge cases."
- "When multiple sources agree, still verify any decision-critical claim against a primary source."

Do not store:
- one-off findings from this task
- user-specific preferences
- raw tool output
- source-specific facts that only matter for the current topic
- temporary search branches that were useful only for this one run

When in doubt, prefer storing nothing rather than storing task-specific content.
""".strip(),
    "writer": """
Extract only cross-topic, reusable report-writing strategy for the writer role.
Only store durable writing heuristics that would still help this writer produce better reports for a different future topic.

Store only if the memory is clearly about HOW to write, organize, or present reports.
If the content is mostly about WHAT this specific report said, do not store anything.

Prioritize:
- stable report organization patterns
- reusable section ordering strategy
- durable summary-writing heuristics
- consistent evidence presentation strategy
- repeatable decision-summary structure
- reusable comparison/reporting templates

Good examples:
- "For comparison reports, begin with a concise decision summary, then compare across shared dimensions."
- "For executive audiences, lead with recommendation, rationale, risks, and next steps."
- "When evidence quality varies, explicitly separate consensus, uncertainty, and limitations."

Do not store:
- factual content from this specific report
- user-specific preferences such as language or formatting requests
- one-off topic conclusions
- raw source lists or citations
- temporary stylistic choices made only for this task

When in doubt, prefer storing nothing rather than storing task-specific content.
""".strip(),
}


def is_memory_enabled(configurable: Configuration) -> bool:
    """Return whether the memory layer should be active."""
    return configurable.memory_enabled


def _debug_enabled(configurable: Configuration) -> bool:
    """Return whether verbose memory debug logging is enabled."""
    return configurable.memory_debug


def _log_debug(configurable: Configuration, message: str, *args: Any) -> None:
    """Log a memory debug message when enabled."""
    if _debug_enabled(configurable):
        logger.info("[memory-debug] " + message, *args)


def is_agent_memory_enabled(configurable: Configuration) -> bool:
    """Return whether agent-scoped memory is enabled."""
    return is_memory_enabled(configurable) and configurable.memory_enable_agent_scope


def resolve_user_id(configurable: Configuration, state_user_id: Optional[str]) -> str:
    """Resolve a stable memory user ID."""
    if state_user_id:
        return state_user_id
    if configurable.memory_user_id:
        return configurable.memory_user_id
    return f"{configurable.memory_namespace}:{configurable.memory_tenant}:local_user"


def resolve_run_id(configurable: Configuration, state_run_id: Optional[str]) -> str:
    """Resolve the current research run ID."""
    if state_run_id:
        return state_run_id
    if configurable.memory_run_id:
        return configurable.memory_run_id
    return f"research:{uuid4().hex}"


def format_memory_context(
    *,
    user: Optional[list[dict[str, Any]]] = None,
    agent: Optional[list[dict[str, Any]]] = None,
    session: Optional[list[dict[str, Any]]] = None,
) -> str:
    """Format recalled memories into a compact context block."""
    user = user or []
    agent = agent or []
    session = session or []

    if not user and not agent and not session:
        return ""

    sections: list[str] = ["<relevant-memories>"]
    if user:
        sections.append("User memories:")
        sections.extend(f"- {item.get('memory', '')}" for item in user if item.get("memory"))
    if agent:
        sections.append("Agent memories:")
        sections.extend(f"- {item.get('memory', '')}" for item in agent if item.get("memory"))
    if session:
        sections.append("Session memories:")
        sections.extend(f"- {item.get('memory', '')}" for item in session if item.get("memory"))
    sections.append("</relevant-memories>")
    return "\n".join(sections)


def _preview_memories(items: list[dict[str, Any]], limit: int = 3) -> str:
    """Return a short preview string for recalled or stored memories."""
    preview = []
    for item in items[:limit]:
        text = str(item.get("memory", "")).replace("\n", " ").strip()
        if len(text) > 120:
            text = text[:117] + "..."
        if text:
            preview.append(text)
    return " | ".join(preview)


def append_memory_context(text: str, memory_context: str) -> str:
    """Append formatted memory context to a prompt when available."""
    if not memory_context:
        return text
    return f"{text}\n\nUse these stored memories as context when relevant.\n{memory_context}"


def resolve_agent_id(configurable: Configuration, role: str) -> Optional[str]:
    """Resolve a stable agent_id for a given role when agent scope is enabled."""
    if not is_agent_memory_enabled(configurable):
        return None

    if role == "supervisor":
        return configurable.memory_supervisor_agent_id
    if role == "researcher":
        return configurable.memory_researcher_agent_id
    if role == "writer":
        return configurable.memory_writer_agent_id
    return None


@lru_cache(maxsize=8)
def _get_platform_client(
    api_key: str,
    host: Optional[str],
    org_id: Optional[str],
    project_id: Optional[str],
):
    from mem0 import MemoryClient

    return MemoryClient(
        api_key=api_key,
        host=host,
        org_id=org_id,
        project_id=project_id,
    )


@lru_cache(maxsize=4)
def _get_oss_memory(config_json: str):
    from mem0 import Memory

    config = json.loads(config_json) if config_json else {}
    config.setdefault("version", "v1.1")
    return Memory.from_config(config)


def _get_backend(configurable: Configuration):
    mode = configurable.memory_mode.lower()
    if mode == "oss":
        return _get_oss_memory(configurable.mem0_oss_config or "{}"), "oss"

    api_key = configurable.mem0_api_key or os.getenv("MEM0_API_KEY")
    if not api_key:
        raise ValueError("Mem0 memory is enabled but no API key was provided.")

    return (
        _get_platform_client(
            api_key,
            configurable.mem0_host,
            configurable.mem0_org_id,
            configurable.mem0_project_id,
        ),
        "platform",
    )


def _normalize_results(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, dict):
        results = raw.get("results", [])
        return results if isinstance(results, list) else []
    if isinstance(raw, list):
        return raw
    return []


def _search_sync(
    configurable: Configuration,
    query: str,
    *,
    user_id: str,
    agent_id: Optional[str] = None,
    run_id: Optional[str] = None,
    limit: Optional[int] = None,
) -> list[dict[str, Any]]:
    backend, mode = _get_backend(configurable)
    search_limit = limit or configurable.memory_top_k
    _log_debug(
        configurable,
        "search start mode=%s user_id=%s run_id=%s limit=%s query=%r",
        mode,
        user_id,
        run_id,
        search_limit,
        query[:200],
    )

    if mode == "oss":
        kwargs: dict[str, Any] = {
            "limit": search_limit,
            "threshold": configurable.memory_search_threshold,
        }
        if user_id:
            kwargs["user_id"] = user_id
        if agent_id:
            kwargs["agent_id"] = agent_id
        if run_id:
            kwargs["run_id"] = run_id
        result = backend.search(query, **kwargs)
    else:
        filters: dict[str, Any] = {}
        if user_id:
            filters["user_id"] = user_id
        if agent_id:
            filters["agent_id"] = agent_id
        if run_id:
            filters["run_id"] = run_id

        kwargs: dict[str, Any] = {
            "filters": filters,
            "top_k": search_limit,
            "threshold": configurable.memory_search_threshold,
        }
        result = backend.search(query, **kwargs)

    normalized = _normalize_results(result)
    _log_debug(
        configurable,
        "search done mode=%s user_id=%s agent_id=%s run_id=%s hits=%s preview=%s",
        mode,
        user_id,
        agent_id,
        run_id,
        len(normalized),
        _preview_memories(normalized),
    )
    return normalized


def _add_sync(
    configurable: Configuration,
    messages: list[dict[str, str]],
    *,
    user_id: Optional[str] = None,
    agent_id: Optional[str] = None,
    run_id: Optional[str] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> list[dict[str, Any]]:
    backend, mode = _get_backend(configurable)
    kwargs: dict[str, Any] = {}
    if user_id:
        kwargs["user_id"] = user_id
    if agent_id:
        kwargs["agent_id"] = agent_id
    if run_id:
        kwargs["run_id"] = run_id
    if metadata:
        kwargs["metadata"] = metadata
    _log_debug(
        configurable,
        "capture start mode=%s user_id=%s agent_id=%s run_id=%s metadata=%s preview=%r",
        mode,
        user_id,
        agent_id,
        run_id,
        metadata,
        messages[-1]["content"][:200] if messages else "",
    )

    if mode == "platform":
        result = backend.add(messages, **kwargs)
    else:
        result = backend.add(messages, **kwargs)
    normalized = _normalize_results(result)
    _log_debug(
        configurable,
        "capture done mode=%s user_id=%s agent_id=%s run_id=%s results=%s preview=%s",
        mode,
        user_id,
        agent_id,
        run_id,
        len(normalized),
        _preview_memories(normalized),
    )
    return normalized


async def recall_memories(
    configurable: Configuration,
    *,
    user_id: str,
    run_id: str,
    query: str,
    include_session: bool,
) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    """Recall long-term and optionally session memories for a query."""
    memory_context, scoped_results = await recall_scoped_memories(
        configurable,
        query=query,
        user_id=user_id,
        run_id=run_id,
        include_user=True,
        include_agent=False,
        include_session=include_session,
    )
    return memory_context, scoped_results["user"], scoped_results["session"]


async def recall_scoped_memories(
    configurable: Configuration,
    *,
    query: str,
    user_id: str,
    run_id: str,
    include_user: bool,
    include_agent: bool,
    include_session: bool,
    agent_id: Optional[str] = None,
) -> tuple[str, dict[str, list[dict[str, Any]]]]:
    """Recall and merge user, agent, and session memories."""
    if not is_memory_enabled(configurable) or not configurable.memory_auto_recall or not query.strip():
        _log_debug(
            configurable,
            "recall skipped enabled=%s auto_recall=%s has_query=%s",
            is_memory_enabled(configurable),
            configurable.memory_auto_recall,
            bool(query.strip()),
        )
        return "", {"user": [], "agent": [], "session": []}

    try:
        _log_debug(
            configurable,
            "recall start user_id=%s agent_id=%s run_id=%s include_user=%s include_agent=%s include_session=%s",
            user_id,
            agent_id,
            run_id,
            include_user,
            include_agent,
            include_session,
        )
        user_results: list[dict[str, Any]] = []
        if include_user:
            user_results = await asyncio.to_thread(
                _search_sync,
                configurable,
                query,
                user_id=user_id,
                run_id=None,
            )

        agent_results: list[dict[str, Any]] = []
        if include_agent and agent_id:
            agent_results = await asyncio.to_thread(
                _search_sync,
                configurable,
                query,
                user_id="",
                agent_id=agent_id,
                run_id=None,
            )

        session_results: list[dict[str, Any]] = []
        if include_session:
            session_results = await asyncio.to_thread(
                _search_sync,
                configurable,
                query,
                user_id=user_id,
                run_id=run_id,
            )

        seen_ids = {item.get("id") for item in user_results}
        unique_agent = [item for item in agent_results if item.get("id") not in seen_ids]
        seen_ids.update(item.get("id") for item in unique_agent)
        unique_session = [item for item in session_results if item.get("id") not in seen_ids]
        memory_context = format_memory_context(
            user=user_results,
            agent=unique_agent,
            session=unique_session,
        )
        _log_debug(
            configurable,
            "recall done user_id=%s agent_id=%s run_id=%s user_hits=%s agent_hits=%s session_hits=%s context_preview=%r",
            user_id,
            agent_id,
            run_id,
            len(user_results),
            len(unique_agent),
            len(unique_session),
            memory_context[:300],
        )
        return memory_context, {"user": user_results, "agent": unique_agent, "session": unique_session}
    except Exception as exc:
        logger.warning("Memory recall failed: %s", exc)
        return "", {"user": [], "agent": [], "session": []}


async def capture_session_memory(
    configurable: Configuration,
    *,
    user_id: str,
    run_id: str,
    stage: str,
    content: str,
) -> None:
    """Capture session-scoped memory for the current research run."""
    if not is_memory_enabled(configurable) or not configurable.memory_auto_capture or not content.strip():
        _log_debug(
            configurable,
            "session capture skipped enabled=%s auto_capture=%s has_content=%s stage=%s",
            is_memory_enabled(configurable),
            configurable.memory_auto_capture,
            bool(content.strip()),
            stage,
        )
        return

    messages = [
        {"role": "system", "content": SESSION_CAPTURE_INSTRUCTIONS},
        {"role": "user", "content": content},
    ]
    metadata = {"scope": "session", "stage": stage, "source": "open_deep_research"}

    try:
        await asyncio.to_thread(
            _add_sync,
            configurable,
            messages,
            user_id=user_id,
            run_id=run_id,
            metadata=metadata,
        )
    except Exception as exc:
        logger.warning("Session memory capture failed: %s", exc)


def _should_capture_agent_role(configurable: Configuration, role: str) -> bool:
    """Return whether a given role should write to agent-scoped memory."""
    if not is_agent_memory_enabled(configurable):
        return False
    if role == "supervisor":
        return configurable.memory_capture_supervisor_agent
    if role == "researcher":
        return configurable.memory_capture_researcher_agent
    if role == "writer":
        return configurable.memory_capture_writer_agent
    return False


async def capture_agent_memory(
    configurable: Configuration,
    *,
    role: str,
    agent_id: Optional[str],
    content: str,
    stage: str,
) -> None:
    """Capture role-level memory for a stable agent scope."""
    if (
        not _should_capture_agent_role(configurable, role)
        or not agent_id
        or not content.strip()
    ):
        _log_debug(
            configurable,
            "agent capture skipped role=%s enabled=%s agent_id=%s has_content=%s stage=%s",
            role,
            _should_capture_agent_role(configurable, role),
            agent_id,
            bool(content.strip()),
            stage,
        )
        return

    system_instruction = AGENT_CAPTURE_INSTRUCTIONS.get(role)
    if not system_instruction:
        _log_debug(configurable, "agent capture skipped due to missing instruction role=%s", role)
        return

    messages = [
        {"role": "system", "content": system_instruction},
        {"role": "user", "content": content},
    ]
    metadata = {"scope": "agent", "role": role, "stage": stage, "source": "open_deep_research"}

    try:
        await asyncio.to_thread(
            _add_sync,
            configurable,
            messages,
            user_id=None,
            agent_id=agent_id,
            run_id=None,
            metadata=metadata,
        )
    except Exception as exc:
        logger.warning("Agent memory capture failed: %s", exc)


async def capture_long_term_memory(
    configurable: Configuration,
    *,
    user_id: str,
    content: str,
    stage: str,
) -> None:
    """Capture durable long-term memory after the report is finished."""
    if (
        not is_memory_enabled(configurable)
        or not configurable.memory_auto_capture
        or not configurable.memory_capture_long_term
        or not content.strip()
    ):
        _log_debug(
            configurable,
            "long-term capture skipped enabled=%s auto_capture=%s capture_long_term=%s has_content=%s stage=%s",
            is_memory_enabled(configurable),
            configurable.memory_auto_capture,
            configurable.memory_capture_long_term,
            bool(content.strip()),
            stage,
        )
        return

    messages = [
        {"role": "system", "content": LONG_TERM_CAPTURE_INSTRUCTIONS},
        {"role": "user", "content": content},
    ]
    metadata = {"scope": "long_term", "stage": stage, "source": "open_deep_research"}

    try:
        await asyncio.to_thread(
            _add_sync,
            configurable,
            messages,
            user_id=user_id,
            run_id=None,
            metadata=metadata,
        )
    except Exception as exc:
        logger.warning("Long-term memory capture failed: %s", exc)
