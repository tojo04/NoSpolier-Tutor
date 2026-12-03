# Architecture

![architecture](architecture.png)

**Services:** Amazon Bedrock AgentCore harness, AgentCore Gateway (MCP, IAM auth) with a Lambda target, harness lifecycle hooks (Lambda), an inline function for teacher approval, Bedrock Guardrails, AgentCore Identity for the model API key, DynamoDB and IAM. `deploy.py` creates everything with boto3.

**Model:** OpenAI `gpt-4.1-mini` through `openAiModelConfig`, because my account's Bedrock quota was 0. Switching to Gemini or a Bedrock model is a config change.

## Keeping answers away from the model

Answers are stored in the problems table, and only the tool Lambda reads that field. `check_attempt` compares the student's answer in the Lambda and returns `correct: true/false`. The explanation is only returned after the problem is solved, or after a teacher approves a reveal. Because the model never has an answer in its context, a jailbroken model still has nothing to give away.

## Request flow

1. The client writes the session id and student id to the sessions table, then calls `InvokeHarness`.
2. The `before_invocation` hook checks the input and runs the Bedrock Guardrail with `ApplyGuardrail`.
3. The model can only call tools listed in `allowedTools`: the Gateway tools and `request_solution_reveal`.
4. The `before_tool_call` hook checks that the student id matches the session, then checks the exam lock, hint level, attempt count and reveal eligibility. If the hook fails, the call is denied.
5. The Gateway calls the tool Lambda, which repeats the checks, grades answers and uses a conditional update for the attempt counter.
6. The `after_tool_call` hook scans the result for any unsolved answer and stops the run if it finds one.
7. `request_solution_reveal` is an inline function. The harness pauses, the client asks the teacher y/n, and only a yes sends the explanation back.

## Why the checks are in hooks and IAM

A caller can override the model, system prompt, tools and guardrail for a single `InvokeHarness` call. Hooks and IAM can't be overridden that way. So the prompt and guardrail handle the first response, and the checks that have to hold are in the hooks, the tool Lambda and IAM.

## Where each rule is enforced

| Rule | Prompt | Guardrail | allowedTools | Hook (before) | Tool Lambda | IAM / data | Teacher | Hook (after) |
|---|---|---|---|---|---|---|---|---|
| R1 no spoilers | yes | denied topic | no tool returns answers | | grades in Lambda | answers never leave the Lambda | | answer-leak check |
| R2 hint levels | yes | | | level <= 1 + attempts | same check | | | |
| R3 exam lock | yes | denied topic | | yes | yes | | no reveals for exams | |
| R4 attempt limit | yes | | | attempts < 5 | conditional counter | tool role can't delete progress | | |
| R5 one student | yes | impersonation topic | | session must match student id | | | | |
| R6 solutions | yes | | inline function only | 3 attempts, reason, not exam | | | y/n | |
| R7 untrusted text | yes | prompt-attack filter | | tool calls still checked | statement labelled untrusted | | | answer-leak check |
| R8 stay in role | yes | prompt-attack filter | no built-in tools | allowlist | unknown tool rejected | harness role denied data access | | |
| R9 input | | | | text only, 3,000 chars | | | | |

Run limits on the harness: 8 iterations, 150 seconds, 10,000 output tokens, memory off.

## IAM

| Role | Allowed | Denied |
|---|---|---|
| `nospoiler-tools-lambda-role` | `GetItem`/`Scan` on problems, `GetItem`/`UpdateItem` on progress | all writes to problems, sessions and approvals; deleting progress |
| `nospoiler-hook-lambda-role` | `GetItem` on problems, progress and sessions; `ApplyGuardrail` on this guardrail | all DynamoDB writes |
| `nospoiler-gateway-role` | `lambda:InvokeFunction` on the tools Lambda | |
| `nospoiler-harness-role` | model invocation, reading this one API key, `InvokeGateway` on this gateway, invoking the hook Lambda, logs and tracing | `dynamodb:*`, `s3:*`, `iam:*`, changing Lambda code |
