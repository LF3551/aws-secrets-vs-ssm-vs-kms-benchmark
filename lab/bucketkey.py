"""SSE-KMS with and without an S3 Bucket Key: same objects, count the KMS calls.

up     creates one customer managed key and two buckets that differ in one flag
run    writes N small objects to each bucket, then reads them back
count  reads CloudTrail event history and counts KMS calls per bucket and phase
down   empties and deletes the buckets and schedules the key for deletion

CloudTrail event history lags by several minutes, so run `count` 15 minutes
after `run`. A key costs $1 per month prorated by the hour until it is
scheduled for deletion; the requests fit in the KMS free tier.
"""

import datetime as dt
import json
import secrets
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from common import OUT, client, save

STATE = OUT / "bucketkey-state.json"
RETRY = {"mode": "standard", "max_attempts": 8}


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def up():
    kms = client("kms", RETRY)
    s3 = client("s3", RETRY)
    key = kms.create_key(Description="secrets-lab bucket key test")["KeyMetadata"]
    suffix = secrets.token_hex(5)
    buckets = {"without": f"secrets-lab-plain-{suffix}", "with": f"secrets-lab-bucketkey-{suffix}"}
    for label, bucket in buckets.items():
        s3.create_bucket(Bucket=bucket)
        s3.put_bucket_encryption(
            Bucket=bucket,
            ServerSideEncryptionConfiguration={
                "Rules": [
                    {
                        "ApplyServerSideEncryptionByDefault": {
                            "SSEAlgorithm": "aws:kms",
                            "KMSMasterKeyID": key["Arn"],
                        },
                        "BucketKeyEnabled": label == "with",
                    }
                ]
            },
        )
    OUT.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({"key_id": key["KeyId"], "key_arn": key["Arn"], "buckets": buckets, "phases": []}))
    print("created key and buckets", list(buckets.values()))


def run(count):
    state = json.loads(STATE.read_text())
    s3 = client("s3", RETRY, pool=32)
    body = b"x" * 1024
    for label, bucket in state["buckets"].items():
        for phase in ("put", "get"):
            started = now()
            begin = time.perf_counter()

            def one(i, bucket=bucket, phase=phase):
                key = f"obj/{i:05d}"
                if phase == "put":
                    s3.put_object(Bucket=bucket, Key=key, Body=body)
                else:
                    s3.get_object(Bucket=bucket, Key=key)["Body"].read()

            with ThreadPoolExecutor(max_workers=16) as pool:
                list(pool.map(one, range(count)))
            state["phases"].append(
                {
                    "bucket": label,
                    "phase": phase,
                    "objects": count,
                    "start": started,
                    "end": now(),
                    "seconds": round(time.perf_counter() - begin, 1),
                }
            )
            print(state["phases"][-1], flush=True)
            time.sleep(5)
    head = {
        label: s3.head_object(Bucket=bucket, Key="obj/00000").get("BucketKeyEnabled", False)
        for label, bucket in state["buckets"].items()
    }
    state["object_bucket_key_flag"] = head
    STATE.write_text(json.dumps(state))
    print("BucketKeyEnabled on stored objects:", head)


def kms_events(start, end):
    """KMS data-key events in the window. Looked up by event name: a lookup by
    key ARN returned the GenerateDataKey events but not the Decrypt events."""
    trail = client("cloudtrail", {"mode": "standard", "max_attempts": 10})
    for name in ("GenerateDataKey", "Decrypt"):
        pages = trail.get_paginator("lookup_events").paginate(
            LookupAttributes=[{"AttributeKey": "EventName", "AttributeValue": name}],
            StartTime=start,
            EndTime=end,
        )
        for page in pages:
            for event in page["Events"]:
                yield json.loads(event["CloudTrailEvent"])


def count():
    state = json.loads(STATE.read_text())
    first = dt.datetime.fromisoformat(state["phases"][0]["start"]) - dt.timedelta(seconds=5)
    last = dt.datetime.fromisoformat(state["phases"][-1]["end"]) + dt.timedelta(seconds=60)
    names = {bucket: label for label, bucket in state["buckets"].items()}
    table = {}
    for event in kms_events(first, last):
        context = (event.get("requestParameters") or {}).get("encryptionContext") or {}
        arn = context.get("aws:s3:arn", "")
        bucket = arn.replace("arn:aws:s3:::", "").split("/")[0]
        if bucket not in names:
            continue
        label = names[bucket]
        scope = "object" if "/" in arn.replace("arn:aws:s3:::", "") else "bucket"
        key = f"{label}|{event['eventName']}|context={scope}"
        table[key] = table.get(key, 0) + 1
    result = {"phases": state["phases"], "object_flag": state.get("object_bucket_key_flag"), "kms_calls": table}
    save("bucketkey-result.json", result)
    print(json.dumps(result["kms_calls"], indent=2, sort_keys=True))


def down():
    state = json.loads(STATE.read_text())
    s3 = client("s3", RETRY)
    for bucket in state["buckets"].values():
        while True:
            page = s3.list_objects_v2(Bucket=bucket)
            items = [{"Key": item["Key"]} for item in page.get("Contents", [])]
            if not items:
                break
            s3.delete_objects(Bucket=bucket, Delete={"Objects": items})
        s3.delete_bucket(Bucket=bucket)
    client("kms", RETRY).schedule_key_deletion(KeyId=state["key_id"], PendingWindowInDays=7)
    print("deleted buckets, key scheduled for deletion in 7 days")


if __name__ == "__main__":
    command = sys.argv[1]
    if command == "run":
        run(int(sys.argv[2]) if len(sys.argv) > 2 else 1000)
    else:
        {"up": up, "count": count, "down": down}[command]()
