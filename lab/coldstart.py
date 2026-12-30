"""Cold start of a fleet: N workers start at the same moment, each reads 12 values.

Every worker has its own SDK client, so retry state is not shared, as with
separate pods or Lambda instances. A worker is "ready" when it holds all 12
values and "failed" when the SDK gave up.

Usage: python lab/coldstart.py 300 3 [strategies] [retry modes] [tag]
"""

import json
import os
import sys
import threading
import time

from botocore.exceptions import ClientError

from common import OUT, PREFIX, SECRET_NAME, client, fresh_session, param_names, percentile, save

STRATEGIES = ["get-parameter-x12", "get-parameters-x2", "by-path", "get-secret-value"]
RETRY_MODES = {
    "legacy-5": {"mode": "legacy", "max_attempts": 5},
    "standard-3": {"mode": "standard", "max_attempts": 3},
    "adaptive-3": {"mode": "adaptive", "max_attempts": 3},
    "standard-10": {"mode": "standard", "max_attempts": 10},
}
PAUSE_SECONDS = int(os.environ.get("LAB_PAUSE", "100"))  # the limit needs about 80 s to recover


def fetch(strategy, api):
    names = param_names()
    if strategy == "get-parameter-x12":
        return [api.get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"] for name in names]
    if strategy == "get-parameters-x2":
        values = []
        for start in (0, 10):
            page = api.get_parameters(Names=names[start : start + 10], WithDecryption=True)
            values += [item["Value"] for item in page["Parameters"]]
        return values
    if strategy == "by-path":
        values, token = [], None
        while True:
            extra = {"NextToken": token} if token else {}
            page = api.get_parameters_by_path(Path=PREFIX, WithDecryption=True, MaxResults=10, **extra)
            values += [item["Value"] for item in page["Parameters"]]
            token = page.get("NextToken")
            if not token:
                return values
    if strategy == "get-secret-value":
        return list(json.loads(api.get_secret_value(SecretId=SECRET_NAME)["SecretString"]).values())
    raise SystemExit(strategy)


def run(strategy, mode, workers):
    service = "secretsmanager" if strategy == "get-secret-value" else "ssm"
    attempts = [0]
    lock = threading.Lock()

    def count(**_):
        with lock:
            attempts[0] += 1

    fresh_session(int(os.environ.get("LAB_MIN_CREDENTIAL_SECONDS", "300")))
    clients = []
    for _ in range(workers):
        api = client(service, RETRY_MODES[mode])
        api.meta.events.register("before-send", count)
        clients.append(api)

    barrier = threading.Barrier(workers)
    ready, failed = [], []

    def worker(api):
        barrier.wait()
        started = time.perf_counter()
        try:
            values = fetch(strategy, api)
            assert len(values) == 12
            with lock:
                ready.append(time.perf_counter() - started)
        except ClientError as error:
            with lock:
                failed.append(error.response["Error"]["Code"])
        except Exception as error:  # noqa: BLE001
            with lock:
                failed.append(type(error).__name__)

    threads = [threading.Thread(target=worker, args=(api,)) for api in clients]
    begin = time.perf_counter()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    wall = time.perf_counter() - begin
    codes = {}
    for code in failed:
        codes[code] = codes.get(code, 0) + 1
    return {
        "strategy": strategy,
        "retry": mode,
        "workers": workers,
        "ready": len(ready),
        "failed": len(failed),
        "failed_codes": codes,
        "http_attempts": attempts[0],
        "p50_ready_s": round(percentile(ready, 0.5), 2) if ready else None,
        "last_ready_s": round(max(ready), 2) if ready else None,
        "wall_s": round(wall, 2),
    }


def main():
    workers = int(sys.argv[1])
    repeats = int(sys.argv[2])
    strategies = sys.argv[3].split(",") if len(sys.argv) > 3 else STRATEGIES
    modes = sys.argv[4].split(",") if len(sys.argv) > 4 else list(RETRY_MODES)
    tag = sys.argv[5] if len(sys.argv) > 5 else "main"
    path = OUT / f"coldstart-{tag}.json"
    rows = json.loads(path.read_text()) if path.exists() else []
    for strategy in strategies:
        for mode in modes:
            for repeat in range(repeats):
                row = run(strategy, mode, workers)
                row["repeat"] = repeat + 1
                rows.append(row)
                print(row, flush=True)
                save(f"coldstart-{tag}.json", rows)
                time.sleep(PAUSE_SECONDS)


if __name__ == "__main__":
    main()
