"""Shared names and helpers for the lab scripts."""

import datetime as dt
import json
import os
import pathlib
import shlex
import subprocess
import time

import boto3
from botocore.config import Config

REGION = os.environ.get("LAB_REGION", "us-east-1")
PREFIX = "/secrets-lab/app"
PARAM_COUNT = 12
SECRET_NAME = "secrets-lab/app"
OUT = pathlib.Path(os.environ.get("LAB_OUT", "out"))


def param_names():
    return [f"{PREFIX}/p{i:02d}" for i in range(1, PARAM_COUNT + 1)]


_session = None


def fresh_session(min_seconds=300):
    """Pin credentials for one run.

    Short-lived credentials (a 15-minute console login, for example) make the
    SDK refresh in the middle of a burst, and every worker then waits on that
    refresh. If LAB_CREDENTIAL_COMMAND is set to a command that prints
    credential_process JSON, this waits until the credentials have at least
    `min_seconds` left and pins them for all clients created afterwards.
    Without the variable the default credential chain is used.
    """
    global _session
    command = os.environ.get("LAB_CREDENTIAL_COMMAND")
    if not command:
        _session = boto3.Session()
        return _session
    while True:
        data = json.loads(subprocess.run(shlex.split(command), capture_output=True, check=True).stdout)
        expires = data.get("Expiration")
        left = (dt.datetime.fromisoformat(expires) - dt.datetime.now(dt.timezone.utc)).total_seconds() if expires else 1e9
        if left >= min_seconds:
            break
        time.sleep(15)
    _session = boto3.Session(
        aws_access_key_id=data["AccessKeyId"],
        aws_secret_access_key=data["SecretAccessKey"],
        aws_session_token=data.get("SessionToken"),
    )
    return _session


def client(service, retries=None, pool=10):
    cfg = Config(
        region_name=REGION,
        retries=retries or {"mode": "standard", "max_attempts": 1},
        max_pool_connections=pool,
        connect_timeout=10,
        read_timeout=20,
    )
    return (_session or fresh_session()).client(service, config=cfg)


def save(name, data):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    path.write_text(json.dumps(data, indent=2) + "\n")
    return path


def percentile(values, q):
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, round(q * (len(ordered) - 1)))
    return ordered[index]
