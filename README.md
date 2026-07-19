# AWS Agent

An **agentic AWS assistant**. It takes a user message (plus conversation history, owned by
another service) and decides for itself what to do via a Claude tool-use loop:

- **Plain question / chit-chat** → answers directly, no AWS call.
- **Read** ("list my instances", "which account am I?") → calls a read-only boto3 tool,
  executes it immediately (reads never need approval), and answers with the real data.
- **Change** (create / update / delete) → returns a **plan** that must be confirmed; on
  confirmation it runs the steps.

There is no provider-agnostic intent layer — the LLM produces AWS/boto3 calls directly, and
the code validates them (read-only allowlist, boto3 service/method existence, botocore
parameter validation) before anything runs.

## How it works

```text
message + history
  -> Claude (tools: aws_read, propose_aws_change)
       - no tool call        -> reply (text)
       - aws_read            -> validate + execute (read-only) -> feed result back -> reply
       - propose_aws_change  -> build plan, store, return plan (awaits confirm)
  -> confirm(plan_id)         -> execute write steps in order (stop on first failure)
```

Reads run inside the loop so answers are grounded in live data. Writes are held in an
in-memory plan store (once-only, user-scoped, TTL) and executed only on confirm. Multi-step
plans can pass values between steps with `{{step_id.Field}}` references, resolved at
execution time (e.g. `{{sg.GroupId}}`, `{{run.Instances[0].InstanceId}}`).

## API

Health:
```bash
curl http://localhost:8090/health
```

Chat turn (reply or plan):
```bash
curl -X POST http://localhost:8090/v1/agent/chat -H "Content-Type: application/json" -d '{
  "user_id": "local-user",
  "conversation_id": "conv_1",
  "message": "list my EC2 instances",
  "history": [],
  "region": "eu-west-3"
}'
```
Response is either `{ "kind": "reply", "response": "..." }` or
`{ "kind": "plan", "response": "...", "plan": { "plan_id": "...", "steps": [...] } }`.

Confirm and execute a plan:
```bash
curl -X POST http://localhost:8090/v1/agent/plan/<plan_id>/confirm \
  -H "Content-Type: application/json" -d '{ "user_id": "local-user" }'
```

## Local run

```bash
cd aws-agent
python -m venv .venv
.venv\Scripts\activate            # Windows  (Linux/macOS: source .venv/bin/activate)
pip install -e ".[dev]"
cp .env.example .env              # set ANTHROPIC_API_KEY + valid AWS credentials
uvicorn app.main:app --reload --port 8090
```

### Credentials
For now the agent uses the AWS credentials in `.env` (`AWS_ACCESS_KEY_ID` /
`AWS_SECRET_ACCESS_KEY` / `AWS_SESSION_TOKEN`, region `AWS_REGION`). Empty values fall back to
boto3's default credential chain. Requests may also carry a `credentials` object to override
per call (a later step toward per-account resolution). Set `EXECUTION_ENABLED=true` for reads
and confirmed writes to actually run.

## Project layout

```text
app/api          HTTP routes (/v1/agent/chat, /v1/agent/plan/{id}/confirm, /health)
app/agent        the tool-use loop, tool schemas, and the AWS system prompt
app/execution    boto3 executor (validation, read allowlist, multi-step + refs) + plan store
app/core         settings
app/schemas.py   request/response + plan models
```

## Safety principles

- The LLM proposes calls; code validates them (read-only allowlist, service/method existence,
  botocore parameter validation) before execution.
- Read-only operations run without confirmation; everything mutating requires explicit
  confirmation.
- Bad or hallucinated calls are returned to the model as tool errors so it can self-correct.
- Execution is gated by `EXECUTION_ENABLED`; writes never run without a confirmed plan.
```
