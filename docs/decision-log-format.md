# Decision log format

The decision log is an append-only JSON Lines file (default `runs/decision-log.jsonl`).
One line is one decision. Lines are never edited or removed; a later decision on the
same case supersedes an earlier one, and both stay in the file.

## Fields

| Field | Type | Meaning |
|---|---|---|
| `seq` | int | 1-based line number. |
| `ts` | string | UTC time, `YYYY-MM-DDTHH:MM:SSZ`. |
| `run_id` | string | The eval run the decision belongs to, e.g. `run-1a2b3c4d5e`. |
| `prompt` | string | Prompt version, `id@version`, e.g. `reply_draft@v2`. |
| `case_id` | string or null | `id@version:TICKET`. Null for `signoff`. |
| `decision` | string | `approve`, `override`, `flag` or `signoff`. |
| `reason` | string | Required, free text. Why the reviewer decided this. |
| `reviewer_role` | string | A role ("CS lead"), never a person's name. |
| `correction` | string or null | Required for `override`: the label or text it should have been. |
| `prev_hash` | string | `hash` of the previous line; 64 zeros on the first line. |
| `hash` | string | SHA-256 of this entry without `hash`, as canonical JSON (sorted keys, `,` and `:` separators, UTF-8). |

## Decisions

- **approve**: the output is acceptable as is.
- **override**: the output was wrong, the reviewer recorded the correct answer. Does not block release, but is counted and visible in the gate.
- **flag**: the output is unacceptable. Blocks release of that prompt version until a later decision on the same case replaces it.
- **signoff**: the reviewer releases a prompt version for this run. Refused unless the automated thresholds pass, every queued case has a decision, and none is flagged.

## Integrity

`cspek review verify` (and every write) recomputes the chain. If any line was edited,
removed or reordered, verification fails, no new decisions can be appended, and the
release gate reports BLOCKED for every prompt version.

## Example

```json
{"case_id": "reply_draft@v2:TCK-1004", "correction": null, "decision": "approve", "hash": "9f1c…", "prev_hash": "0000…", "prompt": "reply_draft@v2", "reason": "Facts are right; feature name missing is acceptable for a first draft.", "reviewer_role": "Support team lead", "run_id": "run-1a2b3c4d5e", "seq": 1, "ts": "2026-12-09T15:30:00Z"}
```
