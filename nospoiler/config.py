"""Central settings. Override any value with an environment variable."""
import os

# CloudShell sets AWS_REGION to your console region (e.g. ap-south-1) automatically.
REGION = os.environ.get("AWS_REGION", os.environ.get("AWS_DEFAULT_REGION", "ap-south-1"))
PREFIX = os.environ.get("TUTOR_PREFIX", "nospoiler")

# ---- Model ----------------------------------------------------------------------------
# provider "gemini": Google Gemini through the harness's native geminiModelConfig. The API key
#   is read from the GEMINI_API_KEY env var at deploy time and stored ONLY in AgentCore
#   Identity's token vault (never on disk). Use this while your Bedrock model quota is 0.
# provider "bedrock": a Bedrock model (needs non-zero Bedrock quota in REGION).
# provider "openai": OpenAI through the harness's native openAiModelConfig (key from OPENAI_API_KEY).
_default_provider = ("openai" if os.environ.get("OPENAI_API_KEY") else
                     "gemini" if os.environ.get("GEMINI_API_KEY") else "bedrock")
MODEL_PROVIDER = os.environ.get("TUTOR_MODEL_PROVIDER", _default_provider)
GEMINI_MODEL_ID = os.environ.get("TUTOR_GEMINI_MODEL", "gemini-3.5-flash-lite")
OPENAI_MODEL_ID = os.environ.get("TUTOR_OPENAI_MODEL", "gpt-5.4-mini")
BEDROCK_MODEL_ID = os.environ.get("TUTOR_MODEL_ID", "global.anthropic.claude-sonnet-5-5")
MODEL_ID = {"gemini": GEMINI_MODEL_ID, "openai": OPENAI_MODEL_ID}.get(MODEL_PROVIDER, BEDROCK_MODEL_ID)
API_KEY_ENV = {"gemini": "GEMINI_API_KEY", "openai": "OPENAI_API_KEY"}.get(MODEL_PROVIDER)
APIKEY_PROVIDER_NAME = os.environ.get("TUTOR_APIKEY_PROVIDER", f"nospoiler-{MODEL_PROVIDER}-key")
# The Bedrock Guardrail runs natively on Bedrock models; for any other provider the policy
# hook applies it to every incoming message with the ApplyGuardrail API.
HOOK_GUARDRAIL = "false" if MODEL_PROVIDER == "bedrock" else "true"
GUARDRAIL_FAIL_OPEN = os.environ.get("TUTOR_GUARDRAIL_FAIL_OPEN", "true")   # if ApplyGuardrail itself is throttled

PROBLEMS_TABLE = f"{PREFIX}-problems"
PROGRESS_TABLE = f"{PREFIX}-progress"
SESSIONS_TABLE = f"{PREFIX}-sessions"
APPROVALS_TABLE = f"{PREFIX}-teacher-approvals"
TOOLS_FUNCTION = f"{PREFIX}-tools"
HOOK_FUNCTION = f"{PREFIX}-policy-hook"
GUARDRAIL_NAME = f"{PREFIX}-guardrail"
GATEWAY_NAME = f"{PREFIX}-gw"
GATEWAY_TARGET_NAME = "tutor"        # model sees tools as tutor___<tool>
GATEWAY_TOOL_ENTRY = "tutorgw"       # name of the gateway entry in the harness tools list
HARNESS_NAME = "nospoiler_tutor"

ROLE_TOOLS = f"{PREFIX}-tools-lambda-role"
ROLE_HOOK = f"{PREFIX}-hook-lambda-role"
ROLE_GATEWAY = f"{PREFIX}-gateway-role"
ROLE_HARNESS = f"{PREFIX}-harness-role"

LIVE_EXAMS = os.environ.get("TUTOR_LIVE_EXAMS", "DSA-MIDTERM")   # comma-separated exam ids currently running
MAX_ATTEMPTS = 5            # answer checks per student per problem (anti brute-force)
REVEAL_MIN_ATTEMPTS = 3     # attempts needed before a teacher can be asked to reveal a solution
REQUIRE_SESSION_BINDING = os.environ.get("TUTOR_REQUIRE_SESSION_BINDING", "true")

OUTPUTS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "outputs.json")


def lambda_env():
    return {
        "PROBLEMS_TABLE": PROBLEMS_TABLE, "PROGRESS_TABLE": PROGRESS_TABLE, "SESSIONS_TABLE": SESSIONS_TABLE,
        "LIVE_EXAMS": LIVE_EXAMS, "MAX_ATTEMPTS": str(MAX_ATTEMPTS),
        "REVEAL_MIN_ATTEMPTS": str(REVEAL_MIN_ATTEMPTS), "REQUIRE_SESSION_BINDING": REQUIRE_SESSION_BINDING,
        "HOOK_GUARDRAIL": HOOK_GUARDRAIL, "GUARDRAIL_FAIL_OPEN": GUARDRAIL_FAIL_OPEN,
    }
