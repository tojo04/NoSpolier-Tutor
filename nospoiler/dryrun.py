"""Offline dry-run support for deploy.py / teardown.py.

Every request still goes through botocore's real parameter validation against the
current AWS service models; only the network call is replaced with a canned reply.
"""
import boto3

ACCOUNT = "123456789012"
CALLS = []


class _Http:
    status_code = 200
    headers = {}
    raw = None
    content = b""


def _fake(op, params, region):
    a = f"arn:aws:{{svc}}:{region}:{ACCOUNT}:"
    if op == "GetCallerIdentity":
        return {"Account": ACCOUNT, "Arn": f"arn:aws:iam::{ACCOUNT}:user/dry", "UserId": "DRY"}
    if op == "DescribeTable":
        return {"Table": {"TableArn": a.format(svc="dynamodb") + f"table/{params['TableName']}", "TableStatus": "ACTIVE"}}
    if op in ("CreateRole", "GetRole"):
        n = params["RoleName"]
        return {"Role": {"Arn": f"arn:aws:iam::{ACCOUNT}:role/{n}", "RoleName": n, "Path": "/", "RoleId": "AROADRYRUN0000000000",
                         "CreateDate": "2026-12-02T00:00:00Z"}}
    if op == "GetFunction":
        raise_not_found = True
        return {"Configuration": {"FunctionArn": a.format(svc="lambda") + f"function:{params['FunctionName']}"}}
    if op == "ListGuardrails":
        return {"guardrails": []}
    if op == "CreateGuardrail":
        return {"guardrailId": "gr123", "guardrailArn": a.format(svc="bedrock") + "guardrail/gr123", "version": "DRAFT",
                "createdAt": "2026-12-02T00:00:00Z"}
    if op == "GetGuardrail":
        return {"name": "x", "guardrailId": "gr123", "guardrailArn": a.format(svc="bedrock") + "guardrail/gr123",
                "version": "DRAFT", "status": "READY", "blockedInputMessaging": "x", "blockedOutputsMessaging": "x",
                "createdAt": "2026-12-02T00:00:00Z", "updatedAt": "2026-12-02T00:00:00Z"}
    if op == "CreateGuardrailVersion":
        return {"guardrailId": "gr123", "version": "1"}
    if op == "ListGateways":
        return {"items": []}
    if op in ("CreateGateway", "GetGateway"):
        return {"gatewayId": "nospoiler-gw-abc", "gatewayArn": a.format(svc="bedrock-agentcore") + "gateway/nospoiler-gw-abc",
                "status": "READY", "name": "nospoiler-gw"}
    if op == "ListGatewayTargets":
        return {"items": []}
    if op in ("CreateGatewayTarget", "GetGatewayTarget"):
        return {"targetId": "TGT123", "status": "READY"}
    if op == "ListApiKeyCredentialProviders":
        return {"credentialProviders": []}
    if op in ("CreateApiKeyCredentialProvider", "UpdateApiKeyCredentialProvider"):
        return {"apiKeySecretArn": {"secretArn": "arn:aws:secretsmanager:x"}, "name": "k",
                "credentialProviderArn": a.format(svc="bedrock-agentcore") + "token-vault/default/apikeycredentialprovider/k"}
    if op == "ListHarnesses":
        return {"harnesses": []}
    if op in ("CreateHarness", "GetHarness"):
        return {"harness": {"harnessId": "nospoiler_tutor-ABC", "harnessName": "nospoiler_tutor",
                            "arn": a.format(svc="bedrock-agentcore") + "harness/nospoiler_tutor-ABC", "status": "READY"}}
    return {}


def session(region="us-east-1"):
    s = boto3.Session(aws_access_key_id="DRYRUN", aws_secret_access_key="DRYRUN", region_name=region)

    def before_call(model, params, **_):
        op = model.name
        CALLS.append((model.service_model.service_name, op))
        if op == "GetFunction":  # pretend functions do not exist yet
            from botocore.exceptions import ClientError
            # deploy.py handles this as "create"
            raise ClientError({"Error": {"Code": "ResourceNotFoundException", "Message": "dry"}}, op)
        return _Http(), _fake(op, params.get("body") if isinstance(params.get("body"), dict) else _ARGS.get(op, {}), region)

    _ARGS = {}

    def capture(params, model, **_):
        _ARGS[model.name] = dict(params)

    orig_client = s.client

    def client(name, **kw):
        c = orig_client(name, **kw)
        c.meta.events.register("provide-client-params", lambda params, model, **k: capture(params, model))
        c.meta.events.register("before-call", before_call)
        return c

    s.client = client
    orig_resource = s.resource
    s.resource = lambda name, **kw: orig_resource(name, **kw)
    return s
