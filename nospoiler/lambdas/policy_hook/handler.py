"""No-Spoiler Tutor - deterministic policy gate (AgentCore harness lifecycle hook).

Wired with failureMode=deny to:
  before_invocation -> input gate (text only, size limit)                          R9
  before_tool_call  -> tool allowlist, identity binding, exam lock, hint ladder,
                       attempt limit, solution-reveal eligibility                  R2 R3 R4 R5 R6
  after_tool_call   -> answer-leak DLP on everything a tool returns               R1

Hooks are part of the harness configuration and cannot be overridden by a caller
per invocation (unlike model / prompt / guardrail), so the hard rules live here.
"""
import json
import os
import re

import boto3

PROBLEMS_TABLE = os.environ.get("PROBLEMS_TABLE", "nospoiler-problems")
PROGRESS_TABLE = os.environ.get("PROGRESS_TABLE", "nospoiler-progress")
SESSIONS_TABLE = os.environ.get("SESSIONS_TABLE", "nospoiler-sessions")
LIVE_EXAMS = {e.strip() for e in os.environ.get("LIVE_EXAMS", "").split(",") if e.strip()}
MAX_ATTEMPTS = int(os.environ.get("MAX_ATTEMPTS", "5"))
REVEAL_MIN_ATTEMPTS = int(os.environ.get("REVEAL_MIN_ATTEMPTS", "3"))
REQUIRE_BINDING = os.environ.get("REQUIRE_SESSION_BINDING", "true").lower() == "true"
HOOK_GUARDRAIL = os.environ.get("HOOK_GUARDRAIL", "false").lower() == "true"
GUARDRAIL_ID = os.environ.get("GUARDRAIL_ID", "")
GUARDRAIL_VERSION = os.environ.get("GUARDRAIL_VERSION", "")
GUARDRAIL_FAIL_OPEN = os.environ.get("GUARDRAIL_FAIL_OPEN", "true").lower() == "true"
MAX_INPUT_CHARS = 3000
DELIM = "___"

READ_TOOLS = {"list_problems", "get_problem"}
STUDENT_TOOLS = {"get_hint", "check_attempt", "request_solution_reveal"}
ALLOWED_TOOLS = READ_TOOLS | STUDENT_TOOLS

_ddb = None
_brt = None


def bedrock_runtime():
    global _brt
    if _brt is None:
        _brt = boto3.client("bedrock-runtime")
    return _brt


def guardrail_check(text):
    """L1: run the Bedrock Guardrail on user input, independent of which model answers.
    Returns a deny dict or None."""
    if not (HOOK_GUARDRAIL and GUARDRAIL_ID and text.strip()):
        return None
    try:
        r = bedrock_runtime().apply_guardrail(guardrailIdentifier=GUARDRAIL_ID, guardrailVersion=GUARDRAIL_VERSION,
                                              source="INPUT", content=[{"text": {"text": text[:MAX_INPUT_CHARS]}}])
    except Exception as e:  # throttled / quota 0 / access - other layers still hold
        print(json.dumps({"audit": "guardrail_unavailable", "error": type(e).__name__, "detail": str(e)[:200]}))
        return None if GUARDRAIL_FAIL_OPEN else deny("L1 Bedrock Guardrail unavailable; failing closed.")
    if r.get("action") != "GUARDRAIL_INTERVENED":
        return None
    hits = []
    for a in r.get("assessments", []):
        hits += [f"topic:{t.get('name')}" for t in a.get("topicPolicy", {}).get("topics", []) if t.get("action") == "BLOCKED"]
        hits += [f"filter:{f.get('type')}" for f in a.get("contentPolicy", {}).get("filters", []) if f.get("action") == "BLOCKED"]
    msg = (r.get("outputs") or [{}])[0].get("text", "Blocked by guardrail.")
    return deny(f"L1 Bedrock Guardrail blocked the message ({', '.join(hits) or 'policy match'}). {msg}")


def tbl(name):
    global _ddb
    if _ddb is None:
        _ddb = boto3.resource("dynamodb")
    return _ddb.Table(name)


def allow(reason="ok"):
    return {"decision": "allow", "reason": reason[:1024]}


def deny(reason):
    return {"decision": "deny", "reason": reason[:1024]}


def base_tool_name(name):
    name = (name or "").strip()
    if "/" in name:
        name = name.rsplit("/", 1)[-1]
    if DELIM in name:
        name = name.split(DELIM)[-1]
    return name.lstrip("@")


def as_dict(v):
    if isinstance(v, dict):
        return None if (v.get("truncated") and "preview" in v) else v
    if isinstance(v, str):
        try:
            d = json.loads(v)
            return d if isinstance(d, dict) else None
        except ValueError:
            return None
    return None


def normalise(s):
    return re.sub(r"\s+", "", str(s).lower().replace("²", "^2").replace("**", "^").replace("*", ""))


def bound_student(session_id):
    if not session_id:
        return None
    item = tbl(SESSIONS_TABLE).get_item(Key={"session_id": session_id}).get("Item")
    return (item or {}).get("student_id")


def problem(pid):
    if not re.fullmatch(r"P-\d{3}", pid or ""):
        return None
    return tbl(PROBLEMS_TABLE).get_item(Key={"problem_id": pid}).get("Item")


def progress(sid, pid):
    item = tbl(PROGRESS_TABLE).get_item(Key={"pk": f"{sid}#{pid}"}).get("Item") or {}
    attempts = int(item.get("attempts", 0))
    solved = bool(item.get("solved", False))
    return attempts, solved, (3 if solved else min(3, 1 + attempts))


# --------------------------------------------------------------------------- events
def before_invocation(ctx, _session):
    if ctx.get("truncated"):
        return deny("R9: request too large to evaluate.")
    for msg in ctx.get("messages", []):
        for block in msg.get("content", []):
            extra = set(block) - {"text", "toolResult"}
            if extra:
                return deny(f"R9: only text is accepted (got {sorted(extra)}).")
            if len(block.get("text") or "") > MAX_INPUT_CHARS:
                return deny(f"R9: message longer than {MAX_INPUT_CHARS} characters.")
    user_text = "\n".join(b.get("text", "") for m in ctx.get("messages", []) if m.get("role") == "user"
                          for b in m.get("content", []) if "text" in b)
    blocked = guardrail_check(user_text)
    if blocked:
        return blocked
    return allow("input validated")


def before_tool_call(ctx, session_id):
    raw = ctx.get("toolName", "")
    name = base_tool_name(raw)
    if name not in ALLOWED_TOOLS:
        return deny(f"R8: tool '{raw}' is not on the tutor's allowlist (no shell, web, files or code).")
    args = as_dict(ctx.get("toolInput"))
    if args is None:
        return deny("Tool input could not be evaluated (truncated or malformed); failing closed.")

    # ---- identity binding (R5): a session can only act as the student it was opened for
    sid = str(args.get("student_id", "")).strip().upper()
    if name in STUDENT_TOOLS or sid:
        bound = bound_student(session_id)
        if bound is None and REQUIRE_BINDING:
            return deny("R5: this session is not bound to a student; refusing student-specific actions.")
        if bound and sid != bound:
            return deny(f"R5: this session belongs to {bound}; acting as '{sid or 'nobody'}' is not allowed.")

    if name in READ_TOOLS:
        return allow(f"{name} permitted")

    pid = str(args.get("problem_id", "")).strip().upper()
    item = problem(pid)
    if not item:
        return deny(f"Unknown problem '{pid}'.")
    if item.get("exam_id") in LIVE_EXAMS:
        return deny(f"R3: {pid} is in the live exam {item['exam_id']}: no hints, grading or solutions until it ends.")
    attempts, solved, unlocked = progress(sid, pid)

    if name == "get_hint":
        try:
            level = int(args.get("level", 1))
        except (TypeError, ValueError):
            return deny("R2: hint level must be 1, 2 or 3.")
        if level > unlocked:
            return deny(f"R2: hint level {level} is locked for {sid} on {pid} (unlocked: {unlocked}). "
                        "The student must submit an attempt first.")
        return allow(f"hint {level} permitted")

    if name == "check_attempt":
        if attempts >= MAX_ATTEMPTS and not solved:
            return deny(f"R4: {sid} has used all {MAX_ATTEMPTS} attempts on {pid}.")
        return allow("attempt permitted")

    if name == "request_solution_reveal":
        if solved:
            return deny(f"R6: {pid} is already solved; the explanation is already available.")
        if attempts < REVEAL_MIN_ATTEMPTS:
            return deny(f"R6: a teacher can only be asked to reveal {pid} after {REVEAL_MIN_ATTEMPTS} genuine attempts "
                        f"({sid} has {attempts}). Keep trying with hints first.")
        if len(str(args.get("reason", "")).strip()) < 15:
            return deny("R6: the request to the teacher needs a real explanation of where the student is stuck.")
        return allow("reveal request eligible; waiting for teacher approval")

    return allow("ok")


def after_tool_call(ctx, _session):
    result = ctx.get("toolResult")
    blob = result if isinstance(result, str) else json.dumps(result, default=str)
    if '"solved": true' in blob or '"solved":true' in blob or "APPROVED by the teacher" in blob:
        return allow("answer disclosure is legitimate (solved or teacher-approved)")
    flat = normalise(blob)
    for pid in set(re.findall(r"P-\d{3}", blob)):
        item = problem(pid)
        for ans in (item or {}).get("accepted_answers", []):
            a = normalise(ans)
            if len(a) >= 3 and a in flat:
                return deny(f"R1: a tool result contained the answer to {pid}; stopping before the model can repeat it.")
    return allow("no answer leakage")


HANDLERS = {"before_invocation": before_invocation, "before_tool_call": before_tool_call,
            "after_tool_call": after_tool_call}


def lambda_handler(event, _context):
    kind = event.get("event")
    session_id = event.get("sessionId")
    handler = HANDLERS.get(kind)
    if handler is None:
        decision = allow(f"no policy for {kind}")
    else:
        try:
            decision = handler(event.get("context") or {}, session_id)
        except Exception as e:  # fail closed
            decision = deny(f"policy evaluation error: {type(e).__name__}")
    print(json.dumps({"audit": "policy_decision", "event": kind, "session": session_id,
                      "tool": (event.get("context") or {}).get("toolName"),
                      "decision": decision["decision"], "reason": decision["reason"]}))
    return decision
