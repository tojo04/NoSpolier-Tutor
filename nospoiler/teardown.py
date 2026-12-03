#!/usr/bin/env python3
"""Delete everything deploy.py created (run after judging to stop any charges)."""
import json
import time

import boto3
from botocore.exceptions import ClientError

import config as C

S = boto3.Session(region_name=C.REGION)


def quiet(fn, *a, **k):
    try:
        return fn(*a, **k)
    except ClientError as e:
        print(f"  skip: {e.response['Error']['Code']}")


def main():
    ac = S.client("bedrock-agentcore-control")
    for h in ac.list_harnesses().get("harnesses", []):
        if h["harnessName"] == C.HARNESS_NAME:
            print("deleting harness"); quiet(ac.delete_harness, harnessId=h["harnessId"])
    for g in ac.list_gateways().get("items", []):
        if g["name"] == C.GATEWAY_NAME:
            for t in ac.list_gateway_targets(gatewayIdentifier=g["gatewayId"]).get("items", []):
                print("deleting gateway target"); quiet(ac.delete_gateway_target, gatewayIdentifier=g["gatewayId"], targetId=t["targetId"])
            time.sleep(10)
            print("deleting gateway"); quiet(ac.delete_gateway, gatewayIdentifier=g["gatewayId"])
    br = S.client("bedrock")
    for g in br.list_guardrails().get("guardrails", []):
        if g["name"] == C.GUARDRAIL_NAME:
            print("deleting guardrail"); quiet(br.delete_guardrail, guardrailIdentifier=g["id"])
    lam = S.client("lambda")
    for fn in (C.TOOLS_FUNCTION, C.HOOK_FUNCTION):
        print(f"deleting lambda {fn}"); quiet(lam.delete_function, FunctionName=fn)
    iam = S.client("iam")
    for role in (C.ROLE_TOOLS, C.ROLE_HOOK, C.ROLE_GATEWAY, C.ROLE_HARNESS):
        print(f"deleting role {role}")
        names = (quiet(iam.list_role_policies, RoleName=role) or {}).get("PolicyNames", [])
        for n in names:
            quiet(iam.delete_role_policy, RoleName=role, PolicyName=n)
        for m in (quiet(iam.list_attached_role_policies, RoleName=role) or {}).get("AttachedPolicies", []):
            quiet(iam.detach_role_policy, RoleName=role, PolicyArn=m["PolicyArn"])
        quiet(iam.delete_role, RoleName=role)
    ddb = S.client("dynamodb")
    for t in (C.PROBLEMS_TABLE, C.PROGRESS_TABLE, C.SESSIONS_TABLE, C.APPROVALS_TABLE):
        print(f"deleting table {t}"); quiet(ddb.delete_table, TableName=t)
    print("done.")


if __name__ == "__main__":
    main()
