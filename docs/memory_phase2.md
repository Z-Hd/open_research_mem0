# Memory Phase 2 Design

This document describes the second-stage memory architecture for `open_deep_research`.

The current implementation supports two memory scopes:

- `user_id` for long-term user memory
- `user_id + run_id` for session memory tied to a single research run

Phase 2 adds a third scope:

- `agent_id` for stable role-level memory

The goal is to preserve the current working design while safely introducing role-specific memory for stable graph actors.

## Goals

- Preserve the existing `user_id` and `run_id` behavior
- Introduce `agent_id` only for stable graph roles
- Keep user preferences separate from role strategies
- Avoid memory fragmentation caused by per-task or per-subagent IDs
- Keep the recall and capture process observable and debuggable

## Memory Layers

Phase 2 uses three memory layers:

- `user_id`
  Long-term user preferences and durable research context
- `agent_id`
  Long-term role memory for a stable actor such as supervisor, researcher, or writer
- `run_id`
  Short-term memory for a single research task

Each layer has a different purpose and should be written to with different criteria.

## Scope Responsibilities

### User Memory

`user_id` memory stores information that should persist across future sessions for the same person.

Examples:

- preferred response language
- preferred report structure
- preference for primary or official sources
- stable topic interests
- durable research constraints

This layer should not store one-off findings from a single report unless they clearly reflect an ongoing user context.

### Agent Memory

`agent_id` memory stores durable role behavior, not user facts.

Examples:

- preferred research decomposition strategy for the supervisor
- preferred source-validation workflow for the researcher
- preferred report organization strategy for the writer

This layer should capture reusable working style and role-specific heuristics.

It should not store:

- personal user preferences
- temporary findings from one run
- raw tool output
- transient execution details

### Session Memory

`run_id` memory stores task-local progress.

Examples:

- the refined research brief
- completed research subtopics
- compressed researcher findings
- final report summary for the current run

This remains the main automatic capture layer.

## Stable Agent IDs

Only stable graph roles should receive fixed `agent_id` values.

Recommended default IDs:

- `research_supervisor`
- `research_worker`
- `report_writer`

Do not generate dynamic IDs such as:

- `research_worker_<uuid>`
- `subagent_<uuid>`

Dynamic IDs would create isolated memory namespaces that are rarely reused and are likely to pollute storage.

## Recall Strategy

Recall should query each scope separately and then merge the results.

Do not assume `user_id` and `agent_id` are stored on the same underlying memory record. Mem0 entity scoping may separate those entities internally, so retrieval should happen by scope and then be combined in application code.

### Recall by Node

#### `clarify_with_user`

Recall:

- `user_id`

Do not recall:

- `agent_id`
- `run_id`

Reason:

This step focuses on understanding the user request and long-term user preferences.

#### `write_research_brief`

Recall:

- `user_id`
- optional `agent_id=research_supervisor`

Reason:

The brief should reflect both user preferences and the supervisor's stable task-framing strategy.

#### `supervisor`

Recall:

- `user_id`
- `agent_id=research_supervisor`
- `run_id`

Reason:

The supervisor needs user intent, role-specific strategy, and current task progress.

#### `researcher`

Recall:

- `user_id`
- `agent_id=research_worker`
- `run_id`

Reason:

The researcher needs user preferences, role-level research method, and current run context.

#### `final_report_generation`

Recall:

- `user_id`
- `agent_id=report_writer`
- `run_id`

Reason:

The final writer should combine user display preferences, role-level report structure, and the task-local findings.

## Recall Merge Order

Merged memory context should follow this precedence:

1. `user_id`
2. `agent_id`
3. `run_id`

This reflects the intended hierarchy:

- user preferences override role defaults
- role defaults shape execution style
- run memory adds local context and progress

The merged context should be deduplicated before prompt injection.

Suggested format:

```text
<relevant-memories>
User memories:
- ...

Agent memories:
- ...

Session memories:
- ...
</relevant-memories>
```

## Capture Strategy

Phase 2 should remain conservative about what gets promoted into `agent_id`.

### User Memory Capture

Continue to write user memory only when there is strong evidence of durable user preference or durable project context.

Recommended behavior:

- capture user memory after final report generation
- optionally capture user memory when a new stable preference is explicitly stated

### Agent Memory Capture

Do not reuse generic session capture for agent memory.

Instead, use a dedicated extraction instruction set that only captures:

- reusable role strategy
- stable workflow heuristics
- durable organization patterns

Examples:

- supervisor:
  "For comparison tasks, first split by subject, then compare with a shared rubric."
- researcher:
  "Check official documentation first, then changelog, then issue tracker for confirmation."
- writer:
  "Start with an executive summary, then provide sectioned analysis, then list sources."

### Session Memory Capture

Continue to capture session memory automatically at these points:

- after `write_research_brief`
- after `compress_research`
- after `final_report_generation`

This remains the primary automatic capture layer.

## Safety Rules

To avoid memory pollution, Phase 2 should follow three safety rules.

### 1. Keep `agent_id` disabled by default

Introduce agent-scoped memory behind an explicit configuration flag.

Suggested config:

- `memory_enable_agent_scope: bool = False`

### 2. Restrict `agent_id` capture to curated extraction

Agent memory should only be written through dedicated prompts and criteria. It should not be a side effect of all automatic session captures.

### 3. Query by scope separately

Do not rely on `user_id AND agent_id` search assumptions for platform mode. Query each scope independently and merge in the application layer.

## Proposed Configuration Additions

Suggested additions to `Configuration`:

- `memory_enable_agent_scope: bool = False`
- `memory_supervisor_agent_id: str = "research_supervisor"`
- `memory_researcher_agent_id: str = "research_worker"`
- `memory_writer_agent_id: str = "report_writer"`

These should be optional and default-safe.

## Proposed Code Changes

### `src/open_deep_research/memory.py`

Add support for:

- `recall_agent_memories(...)`
- `capture_agent_memory(...)`
- `recall_scoped_memories(...)`
- `format_memory_context(...)` with user/agent/session sections

The existing debug logging should be extended to report:

- `user_hits`
- `agent_hits`
- `session_hits`

### `src/open_deep_research/deep_researcher.py`

Update node-level calls so that fixed `agent_id` values are passed for stable roles:

- brief generation and supervisor nodes:
  `research_supervisor`
- researcher node:
  `research_worker`
- final report generation:
  `report_writer`

### `src/open_deep_research/state.py`

The current single `memory_context` field can remain.

If needed later, a separate `agent_memory_context` field can be introduced, but Phase 2 should prefer merging all scopes into one injected context block.

## Rollout Plan

Phase 2 should be rolled out gradually.

### Stage 1

Add `agent_id` recall only.

Do not write any agent memory yet. Verify that multi-scope recall improves behavior without causing prompt drift.

### Stage 2

Enable `agent_id` capture for `report_writer` only.

This role is the most stable and easiest to model as long-term style memory.

### Stage 3

Evaluate whether to enable `agent_id` capture for:

- `research_supervisor`
- `research_worker`

This should happen only after validating that role memory remains clean and useful.

## Debugging and Verification

When Phase 2 is enabled, logs should clearly show:

- whether user recall happened
- whether agent recall happened
- whether session recall happened
- what was injected into prompt context
- what was written back to user memory
- what was written back to agent memory

Suggested log markers:

- `[memory-debug] recall start ...`
- `[memory-debug] user search done ...`
- `[memory-debug] agent search done ...`
- `[memory-debug] session search done ...`
- `[memory-debug] agent capture start ...`
- `[memory-debug] agent capture done ...`

## Summary

Phase 2 introduces agent-scoped memory safely by treating it as a third memory layer with a distinct responsibility:

- `user_id` answers "who is this for"
- `agent_id` answers "which stable role is working"
- `run_id` answers "what has happened in this task so far"

This design keeps the current system intact while creating a path for stable role-level memory without over-fragmenting the graph.
