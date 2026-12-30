"""Open-loop rate steps against one read API, SDK retries switched off.

Each step sends a fixed number of calls per second for a fixed time and
counts how many came back throttled. The sender does not slow down when
calls fail, which is how a fleet of independent workers behaves.

Usage: python lab/burst.py get-parameter 10,20,40,60,80,120,200 [tag] [seconds]
"""

import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from botocore.exceptions import ClientError

from common import PREFIX, SECRET_NAME, client, fresh_session, param_names, percentile, save

STEP_SECONDS = 10
PAUSE_SECONDS = int(os.environ.get("LAB_PAUSE", "100"))  # the limit needs about 80 s to recover


def make_call(api):
    names = param_names()
    if api == "get-secret-value":
        sm = client("secretsmanager", pool=300)
        return lambda i: sm.get_secret_value(SecretId=SECRET_NAME)
    ssm = client("ssm", pool=300)
    if api == "get-parameter":
        return lambda i: ssm.get_parameter(Name=names[i % len(names)], WithDecryption=True)
    if api == "get-parameters":
        return lambda i: ssm.get_parameters(Names=names[:10], WithDecryption=True)
    if api == "get-parameters-by-path":
        return lambda i: ssm.get_parameters_by_path(Path=PREFIX, WithDecryption=True, MaxResults=10)
    raise SystemExit(f"unknown api {api}")


def run_step(call, rate, seconds=STEP_SECONDS):
    results = []
    lock = threading.Lock()

    def one(i):
        started = time.perf_counter()
        try:
            call(i)
            code = "ok"
        except ClientError as error:
            code = error.response["Error"]["Code"]
        except Exception as error:  # noqa: BLE001 - timeouts and connection errors
            code = type(error).__name__
        with lock:
            results.append((code, (time.perf_counter() - started) * 1000, int(started - begin)))

    total = rate * seconds
    begin = time.perf_counter()
    with ThreadPoolExecutor(max_workers=300) as pool:
        for i in range(total):
            delay = begin + i / rate - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            pool.submit(one, i)
    codes = {}
    ok_by_second = [0] * seconds
    for code, _, second in results:
        codes[code] = codes.get(code, 0) + 1
        if code == "ok" and second < seconds:
            ok_by_second[second] += 1
    ok_latency = [ms for code, ms, _ in results if code == "ok"]
    return {
        "rate": rate,
        "seconds": seconds,
        "ok_by_second": ok_by_second,
        "sent": total,
        "codes": codes,
        "ok": codes.get("ok", 0),
        "throttled_share": round(1 - codes.get("ok", 0) / total, 4),
        "ok_per_second": round(codes.get("ok", 0) / seconds, 1),
        "p50_ms": round(percentile(ok_latency, 0.5), 1) if ok_latency else None,
        "p99_ms": round(percentile(ok_latency, 0.99), 1) if ok_latency else None,
    }


def main():
    api = sys.argv[1]
    rates = [int(value) for value in sys.argv[2].split(",")]
    tag = sys.argv[3] if len(sys.argv) > 3 else "default"
    seconds = int(sys.argv[4]) if len(sys.argv) > 4 else STEP_SECONDS
    call = make_call(api)
    call(0)  # warm the connection and check access before timing
    time.sleep(PAUSE_SECONDS)
    steps = []
    for rate in rates:
        fresh_session()
        call = make_call(api)
        call(0)
        time.sleep(2)
        step = run_step(call, rate, seconds)
        steps.append(step)
        print(step, flush=True)
        time.sleep(PAUSE_SECONDS)
    save(f"burst-{api}-{tag}.json", {"api": api, "tag": tag, "step_seconds": seconds, "steps": steps})


if __name__ == "__main__":
    main()
