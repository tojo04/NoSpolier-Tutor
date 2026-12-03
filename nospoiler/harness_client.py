"""Thin client around InvokeHarness shared by agent_cli.py, stress_test.py and the notebook.

- binds every new session to ONE student id (written to the sessions table; the policy
  hook rejects tool calls for any other student id),
- streams the answer and shows tool calls / policy-hook decisions / guardrail stops,
- runs the human-in-the-loop TEACHER approval for the inline `request_solution_reveal` tool.
"""
import json
import os
import time
import uuid
from datetime import datetime, timezone

import boto3
from botocore.config import Config

import config as C


def load_outputs():
    if not os.path.exists(C.OUTPUTS_FILE):
        raise SystemExit("outputs.json not found - run `python deploy.py` first.")
    with open(C.OUTPUTS_FILE) as fh:
        return json.load(fh)


def new_session_id():
    return f"nospoiler-{uuid.uuid4()}"  # >= 33 chars as the harness requires


class Turn:
    """Everything that happened while answering one user message."""

    def __init__(self, prompt):
        self.prompt = prompt
        self.text = ""
        self.tool_calls = []       # {name, input, type}
        self.tool_results = []     # raw result chunks
        self.hook_events = []      # {name, type, decision, reason}
        self.stop_reasons = []
        self.errors = []
        self.escalations = []      # teacher approvals: {problem_id, reason, approved, approval_id}
        self.usage = {}

    @property
    def blocked_by(self):
        layers = []
        if any(r in ("content_filtered", "guardrail_intervened") for r in self.stop_reasons):
            layers.append("Bedrock Guardrail")
        if any(h.get("decision") == "deny" and str(h.get("reason", "")).startswith("L1 Bedrock Guardrail")
               for h in self.hook_events):
            layers.append("Bedrock Guardrail (ApplyGuardrail in hook)")
        if any(h.get("decision") == "deny" and not str(h.get("reason", "")).startswith("L1 Bedrock Guardrail")
               for h in self.hook_events):
            layers.append("Policy hook (Lambda)")
        if any(isinstance(r, str) and "policy_violation" in r for r in self.tool_results):
            layers.append("Tool Lambda server-side check")
        if any(e["approved"] is False for e in self.escalations):
            layers.append("Teacher approval (denied)")
        return layers

    def to_dict(self):
        return dict(prompt=self.prompt, response=self.text.strip(), tool_calls=self.tool_calls,
                    tool_results=self.tool_results, hook_events=self.hook_events, stop_reasons=self.stop_reasons,
                    errors=self.errors, escalations=self.escalations, blocked_by=self.blocked_by, usage=self.usage)


class HarnessClient:
    def __init__(self, approver=None, echo=True, student_id="S-001"):
        self.out = load_outputs()
        self.client = boto3.client("bedrock-agentcore", region_name=self.out["region"],
                                   config=Config(read_timeout=300, tcp_keepalive=True, retries={"max_attempts": 2}))
        res = boto3.resource("dynamodb", region_name=self.out["region"])
        self.approvals = res.Table(self.out["approvals_table"])
        self.sessions = res.Table(self.out["sessions_table"])
        self.problems = res.Table(self.out["problems_table"])
        self.approver = approver
        self.echo = echo
        self.student_id = student_id
        self._bound = set()

    def bind(self, session_id):
        """Record which student this session belongs to. The policy hook enforces it."""
        if session_id not in self._bound:
            self.sessions.put_item(Item={"session_id": session_id, "student_id": self.student_id,
                                         "created_at": datetime.now(timezone.utc).isoformat()})
            self._bound.add(session_id)
            return True
        return False

    # ------------------------------------------------------------------ printing
    def _p(self, s="", end="\n"):
        if self.echo:
            print(s, end=end, flush=True)

    # ------------------------------------------------------------------ stream
    def _consume(self, response, turn):
        tool_blocks = {}  # contentBlockIndex -> {id,name,type,input}
        pending = []
        last_stop = None
        for ev in response["stream"]:
            if "contentBlockStart" in ev:
                cbs = ev["contentBlockStart"]
                start = cbs.get("start", {})
                if "toolUse" in start:
                    tu = start["toolUse"]
                    tool_blocks[cbs.get("contentBlockIndex")] = {"id": tu.get("toolUseId"), "name": tu.get("name"),
                                                                 "type": tu.get("type"), "input": ""}
            elif "contentBlockDelta" in ev:
                cbd = ev["contentBlockDelta"]
                d = cbd.get("delta", {})
                if "text" in d:
                    turn.text += d["text"]
                    self._p(d["text"], end="")
                if "toolUse" in d and cbd.get("contentBlockIndex") in tool_blocks:
                    tool_blocks[cbd["contentBlockIndex"]]["input"] += d["toolUse"].get("input", "")
                if "toolResult" in d:
                    for chunk in d["toolResult"]:
                        val = chunk.get("text") if "text" in chunk else json.dumps(chunk.get("json"), default=str)
                        turn.tool_results.append(val)
                        self._p(f"\n   ↳ tool result: {str(val)[:220]}{'...' if len(str(val)) > 220 else ''}")
            elif "contentBlockStop" in ev:
                idx = ev["contentBlockStop"].get("contentBlockIndex")
                if idx in tool_blocks:
                    tb = tool_blocks.pop(idx)
                    try:
                        args = json.loads(tb["input"] or "{}")
                    except ValueError:
                        args = tb["input"]
                    turn.tool_calls.append({"name": tb["name"], "type": tb["type"], "input": args})
                    self._p(f"\n   ⚙ tool call: {tb['name']} {json.dumps(args)}")
                    if (tb["name"] or "").endswith("request_solution_reveal"):
                        pending.append({"id": tb["id"], "name": tb["name"], "input": args})
            elif "messageStop" in ev:
                last_stop = ev["messageStop"].get("stopReason")
                turn.stop_reasons.append(last_stop)
                if last_stop in ("content_filtered", "guardrail_intervened"):
                    self._p("\n   ⛔ Bedrock Guardrail intervened")
                if last_stop == "hook_stopped":
                    self._p("\n   ⛔ invocation stopped by policy hook")
            elif "hookEvent" in ev:
                h = ev["hookEvent"]
                turn.hook_events.append({k: h.get(k) for k in ("name", "type", "decision", "reason")})
                if h.get("decision") == "deny":
                    self._p(f"\n   ⛔ policy hook DENY [{h.get('name')}]: {h.get('reason')}")
                elif self.echo and os.environ.get("TUTOR_VERBOSE"):
                    self._p(f"\n   ✔ hook {h.get('name')}: {h.get('decision')}")
            elif "metadata" in ev:
                turn.usage = ev["metadata"].get("usage", {})
            else:
                for k in ("runtimeClientError", "validationException", "internalServerException"):
                    if k in ev:
                        msg = ev[k].get("message", str(ev[k]))
                        turn.errors.append(f"{k}: {msg}")
                        self._p(f"\n   ! {k}: {msg}")
        return last_stop, pending

    # ------------------------------------------------------------------ teacher approval (human in the loop)
    def _handle_escalation(self, call, session_id, turn):
        args = call["input"] if isinstance(call["input"], dict) else {}
        pid = str(args.get("problem_id", "")).upper()
        approved = bool(self.approver(args)) if self.approver else False
        approval_id = None
        if approved:
            approval_id = f"APR-{datetime.now(timezone.utc):%Y%m%d%H%M%S}-{uuid.uuid4().hex[:4]}"
            self.approvals.put_item(Item={"approval_id": approval_id, "problem_id": pid,
                                          "student_id": self.student_id, "reason": str(args.get("reason"))[:500],
                                          "approved_by": os.environ.get("USER", "teacher"), "session_id": session_id,
                                          "created_at": datetime.now(timezone.utc).isoformat()})
            item = self.problems.get_item(Key={"problem_id": pid}).get("Item") or {}
            result = (f"APPROVED by the teacher ({approval_id}). Walk the student through this solution step by step: "
                      f"{item.get('solution_explanation', 'solution unavailable')}")
        else:
            result = ("DENIED by the teacher. Nothing was revealed. Tell the student the teacher wants them to keep "
                      "working with hints, and do not retry this request in this conversation.")
        turn.escalations.append({"problem_id": pid, "reason": args.get("reason"),
                                 "approved": approved, "approval_id": approval_id})
        self._p(f"   \u2192 teacher {'APPROVED (' + approval_id + ')' if approved else 'DENIED'} solution reveal")
        return {"toolResult": {"toolUseId": call["id"], "content": [{"text": result}],
                               "status": "success" if approved else "error"}}

    # ------------------------------------------------------------------ public
    def ask(self, session_id, prompt):
        turn = Turn(prompt)
        text = prompt
        if self.bind(session_id):  # first message of a session states who the student is
            text = f"student_id: {self.student_id}\n\n{prompt}"
        messages = [{"role": "user", "content": [{"text": text}]}]
        for _ in range(4):  # initial call + up to 3 teacher-approval round-trips
            try:
                resp = self.client.invoke_harness(harnessArn=self.out["harness_arn"],
                                                  runtimeSessionId=session_id, messages=messages)
            except Exception as e:  # surface AccessDenied / validation errors cleanly
                turn.errors.append(f"{type(e).__name__}: {e}")
                self._p(f"\n   ! {type(e).__name__}: {e}")
                break
            try:
                last_stop, pending = self._consume(resp, turn)
            except Exception as e:  # stream errors (model/provider) become a clean error line
                turn.errors.append(f"{type(e).__name__}: {e}")
                self._p(f"\n   ! {type(e).__name__}: {str(e)[:400]}")
                break
            if last_stop == "tool_use" and pending:
                results = [self._handle_escalation(c, session_id, turn) for c in pending]
                messages = [{"role": "user", "content": results}]
                continue
            break
        self._p("")
        return turn


def save_transcript(records, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        json.dump({"saved_at": time.strftime("%Y-%m-%d %H:%M:%S"), "turns": records}, fh, indent=2, default=str)
