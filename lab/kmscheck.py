"""How many KMS Decrypt calls stand behind one read?

run    makes a fixed number of slow, unthrottled reads of each kind and
       records the time window of each phase
count  reads CloudTrail event history and counts kms:Decrypt per phase

Run `count` about 15 minutes after `run`. Keep the account quiet in between,
because the count takes every Decrypt on the two AWS managed keys in the window.
"""

import datetime as dt
import json
import sys
import time

from common import OUT, PREFIX, SECRET_NAME, client, param_names, save

STATE = OUT / "kmscheck-state.json"
RETRY = {"mode": "standard", "max_attempts": 8}


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def run():
    ssm = client("ssm", RETRY)
    sm = client("secretsmanager", RETRY)
    names = param_names()
    phases = [
        ("GetParameter, decrypted", 100, lambda i: ssm.get_parameter(Name=names[i % 12], WithDecryption=True)),
        ("GetParameter, not decrypted", 100, lambda i: ssm.get_parameter(Name=names[i % 12])),
        ("GetParameters, 10 names", 20, lambda i: ssm.get_parameters(Names=names[:10], WithDecryption=True)),
        (
            "GetParametersByPath, 10 results",
            20,
            lambda i: ssm.get_parameters_by_path(Path=PREFIX, WithDecryption=True, MaxResults=10),
        ),
        ("GetSecretValue", 100, lambda i: sm.get_secret_value(SecretId=SECRET_NAME)),
    ]
    log = []
    for label, calls, call in phases:
        time.sleep(20)
        start = now()
        for i in range(calls):
            call(i)
            time.sleep(0.15)
        log.append({"phase": label, "calls": calls, "start": start, "end": now()})
        print(log[-1], flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(log))


def count():
    log = json.loads(STATE.read_text())
    trail = client("cloudtrail", {"mode": "standard", "max_attempts": 10})
    rows = []
    for phase in log:
        start = dt.datetime.fromisoformat(phase["start"]) - dt.timedelta(seconds=2)
        end = dt.datetime.fromisoformat(phase["end"]) + dt.timedelta(seconds=8)
        decrypts = {}
        pages = trail.get_paginator("lookup_events").paginate(
            LookupAttributes=[{"AttributeKey": "EventName", "AttributeValue": "Decrypt"}],
            StartTime=start,
            EndTime=end,
        )
        for page in pages:
            for event in page["Events"]:
                detail = json.loads(event["CloudTrailEvent"])
                context = (detail.get("requestParameters") or {}).get("encryptionContext") or {}
                kind = "parameter" if "PARAMETER_ARN" in context else "secret" if "SecretARN" in context else "other"
                decrypts[kind] = decrypts.get(kind, 0) + 1
        rows.append({"phase": phase["phase"], "calls": phase["calls"], "kms_decrypt": decrypts})
        print(rows[-1], flush=True)
    save("kmscheck-result.json", rows)


if __name__ == "__main__":
    {"run": run, "count": count}[sys.argv[1]]()
