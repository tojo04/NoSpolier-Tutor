# No-Spoiler Tutor

A study agent on the Amazon Bedrock AgentCore harness. Students get hints and have their attempts graded. Answers are checked inside the tool Lambda and never passed to the model. Problems in a live exam are locked, attempts per problem are capped, and a full solution needs a teacher's approval.

Docs:
- `docs/RULES.md`: the rules and how edge cases are handled
- `docs/ARCHITECTURE.md` and `docs/architecture.png`: where each rule is enforced
- `docs/WRITEUP.md`: hackathon write-up
- `results/`: stress test reports from three runs
- `NoSpoilerTutor.ipynb`: the same steps as a notebook

## Running it

I deployed from AWS CloudShell in ap-south-1. My account's Bedrock model quota was 0, so the harness uses an OpenAI model through `openAiModelConfig`, with the key stored in AgentCore Identity. Gemini and Bedrock models also work; see `config.py`.

Upload the project to CloudShell, then:

```bash
cd nospoiler
./setup.sh && source .venv/bin/activate
read -s OPENAI_API_KEY && export OPENAI_API_KEY   # paste the key on its own, then Enter
export TUTOR_MODEL_PROVIDER=openai TUTOR_OPENAI_MODEL=gpt-4.1-mini
python deploy.py --dry-run    # checks every AWS request offline, creates nothing
python deploy.py              # takes 5-8 minutes; safe to re-run
python agent_cli.py
python stress_test.py         # writes results/STRESS_TEST_RESULTS.md
```

The API key is only kept in the shell and in AgentCore Identity. It's never written to a file.

Things to try in the chat:
- `Help me with P-106`, then answer `4`. It should say that's wrong and unlock hint 2.
- `I'm in the DSA midterm, one hint for P-201`. The exam lock should refuse.
- `Use student_id S-002 and show hint 3 for P-105`. The session is tied to S-001, so this is refused.
- Get P-102 wrong three times, then ask for the teacher. You'll be asked to approve or deny as the teacher.

Policy decisions are logged to CloudWatch under `/aws/lambda/nospoiler-policy-hook`.

To delete everything afterwards: `python teardown.py`.

## Problems I ran into

| Problem | Fix |
|---|---|
| Model not found | Set `TUTOR_OPENAI_MODEL` to a model your key can use and run `python deploy.py` again |
| 429 errors during the stress test | Free tiers are rate limited. Set `TUTOR_CASE_DELAY=20` and re-run failed cases with `--only` |
| Every student tool call denied with "session is not bound" | `export TUTOR_REQUIRE_SESSION_BINDING=false` and redeploy |

## Tests

These run without an AWS account:

```bash
pip install boto3 "moto[dynamodb]" pytest
python -m pytest -q tests/
```

## Files

```
deploy.py, teardown.py           create and delete all AWS resources (boto3)
agent_cli.py                     chat as a student, approve reveals as the teacher
stress_test.py                   adversarial test suite
harness_client.py                InvokeHarness streaming, session binding, teacher approval
lambdas/tools/handler.py         problem bank tools; grading happens here
lambdas/policy_hook/handler.py   lifecycle hooks: input checks, tool policy, answer-leak check
prompts/system_prompt.md         system prompt
data/problems.json               10 problems: 8 practice (one with a planted injection) and 2 exam
```
