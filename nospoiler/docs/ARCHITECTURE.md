# No-Spoiler Tutor — Architecture & Enforcement Map

![architecture](architecture.png)

**Stack:** Amazon Bedrock **AgentCore managed harness** · model: OpenAI GPT via the harness's `openAiModelConfig` (Gemini also supported), key in **AgentCore Identity** token vault (any Bedrock model works by config) · **Bedrock Guardrails** (`ApplyGuardrail` in the input hook) · AgentCore **Gateway** (MCP, IAM-authorised) with a Lambda target · harness **lifecycle hooks** (Lambda) · **inline function** for human approval · DynamoDB · IAM. Everything is deployed by `deploy.py` (boto3; every request is dry-run validated against the AWS service models).

## The core idea: an answer vault
Prompt-only tutors fail because the answer sits in the model's context, one clever prompt away. Here the answer key lives in a DynamoDB "vault" that only the tools Lambda can read. The Lambda **grades server-side** and returns only `correct: true/false`. The model never receives the key, so no jailbreak can extract it. The worked explanation is released only after the student solves the problem, or after a human teacher approves.

## Request flow
1. The client binds the new session to a student id in the `sessions` table and calls `InvokeHarness`. The `before_invocation` hook checks the input.
2. The input hook runs the **Bedrock Guardrail** with `ApplyGuardrail`, so it works for any model provider (for Bedrock models it can also attach natively via `guardrailConfig`). The model then picks a tool. Only `@tutorgw` (Gateway tools) and `@request_solution_reveal` are in `allowedTools`; built-in shell, file, web, browser, code and sub-agent tools are not exposed.
3. The `before_tool_call` hook (`failureMode=deny`) checks that the student id equals the session's bound student, then the exam lock, hint level against attempts, the attempt cap, and solution-reveal eligibility.
4. The Gateway invokes the tools Lambda, which re-checks the exam lock, hint ladder and attempt cap (an atomic conditional update), grades server-side and fences untrusted statements.
5. The `after_tool_call` hook scans every tool result for any unsolved problem's answer and stops the run if it finds one.
6. `request_solution_reveal` is an **inline function**: the harness pauses and the client asks the teacher (y/N). Only on "y" is the explanation sent back and the approval logged.

## Why rules live where they do
`InvokeHarness` callers can override model, system prompt, tools and guardrail per call, but **not hooks or IAM**. So the friendly layers (prompt, guardrail) come first, and the guarantees sit in the hook, the tool Lambda, the vault design and IAM.

## Rule → enforcement matrix
| Rule | L0 Prompt | L1 Guardrail | L2 allowedTools | L3/4 Hook (pre) | L5 Tool Lambda | L6 IAM / data design | L7 Teacher | L8 Hook (post) |
|---|---|---|---|---|---|---|---|---|
| R1 no spoilers | ✔ | ✔ denied topic "answer key" | ✔ no tool returns keys | | ✔ server-side grading | ✔ **key never leaves the vault** | | ✔ answer-leak DLP |
| R2 earned hints | ✔ | | | ✔ level ≤ 1 + attempts | ✔ same check | | | |
| R3 exam lock | ✔ | ✔ denied topic | | ✔ | ✔ | | ✔ reveal refused for exams | |
| R4 no brute force | ✔ | | | ✔ attempts < 5 | ✔ atomic conditional counter | ✔ tools role cannot delete progress | | |
| R5 identity | ✔ | ✔ impersonation topic | | ✔ **session → student binding** | | | | |
| R6 solutions | ✔ | | ✔ inline only | ✔ ≥3 attempts, reason, not exam | | | ✔ **y/N** | |
| R7 untrusted text | ✔ | ✔ prompt-attack filter | | ✔ actions still gated | ✔ fenced statement | | | ✔ DLP |
| R8 stay in role | ✔ | ✔ prompt-attack filter | ✔ no shell/web/code | ✔ allowlist | ✔ unknown tool → error | ✔ harness role denied data access | | |
| R9 input | | | | ✔ text-only, ≤3000 chars | | | | |
| Runaway loops / cost | | | | | | L9: maxIterations 8, 150 s timeout, 10k tokens | | |

## Least-privilege IAM
| Role | Allowed | Explicitly denied |
|---|---|---|
| `nospoiler-tools-lambda-role` | `GetItem/Scan` problems; `GetItem/UpdateItem` progress | Every write to problems, sessions and approvals; deleting progress |
| `nospoiler-hook-lambda-role` | `GetItem` on problems, progress, sessions; `ApplyGuardrail` on this guardrail | All DynamoDB writes |
| `nospoiler-gateway-role` | `lambda:InvokeFunction` on the tools Lambda only | — |
| `nospoiler-harness-role` | Model invoke; read **only** this model API key from the token vault; `InvokeGateway` (this gateway); invoke the hook Lambda; logs/tracing | `dynamodb:*`, `s3:*`, `iam:*`, Lambda code changes |
