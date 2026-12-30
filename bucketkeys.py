#!/usr/bin/env python3
"""Read-only audit: which buckets use SSE-KMS by default without an S3 Bucket Key.

Without a Bucket Key every object written or read costs one KMS request.
The script only calls ListBuckets and GetBucketEncryption.

    python bucketkeys.py            # table
    python bucketkeys.py --json
"""

import argparse
import json

import boto3
from botocore.exceptions import ClientError


def audit(session):
    s3 = session.client("s3")
    rows = []
    for bucket in s3.list_buckets()["Buckets"]:
        name = bucket["Name"]
        try:
            rules = s3.get_bucket_encryption(Bucket=name)["ServerSideEncryptionConfiguration"]["Rules"]
        except ClientError as error:
            rows.append({"bucket": name, "encryption": "unknown", "note": error.response["Error"]["Code"]})
            continue
        rule = rules[0]
        default = rule.get("ApplyServerSideEncryptionByDefault", {})
        algorithm = default.get("SSEAlgorithm", "AES256")
        bucket_key = bool(rule.get("BucketKeyEnabled", False))
        if algorithm == "AES256":
            note = "SSE-S3: no KMS requests"
        elif algorithm == "aws:kms:dsse":
            note = "DSSE-KMS: Bucket Keys are not supported"
        elif bucket_key:
            note = "ok"
        else:
            note = "one KMS request per object: turn the Bucket Key on"
        rows.append({"bucket": name, "encryption": algorithm, "bucket_key": bucket_key, "note": note})
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profile")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    rows = audit(boto3.Session(profile_name=args.profile))
    if args.json:
        print(json.dumps(rows, indent=2))
        return
    for row in rows:
        print(f"{row['bucket'][:48]:48} {row['encryption']:12} {row['note']}")
    flagged = sum(1 for row in rows if row["note"].startswith("one KMS"))
    print(f"\n{len(rows)} buckets, {flagged} with SSE-KMS and no Bucket Key")


if __name__ == "__main__":
    main()
