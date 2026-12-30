"""What happens after the burst allowance is spent?

Drains Parameter Store with a hard burst, then probes at a low steady rate
and reports how many probe calls per 10 seconds are still throttled.

Usage: python lab/recover.py [drain_rate] [drain_seconds] [probe_rate] [probe_seconds]
"""

import sys

from burst import make_call, run_step
from common import fresh_session, save


def main():
    args = [int(value) for value in sys.argv[1:]]
    drain_rate, drain_seconds, probe_rate, probe_seconds = (args + [150, 20, 10, 300][len(args) :])[:4]
    fresh_session(480)
    call = make_call("get-parameter")
    call(0)
    drain = run_step(call, drain_rate, drain_seconds)
    probe = run_step(call, probe_rate, probe_seconds)
    series = probe["ok_by_second"]
    windows = [
        {"from_s": start, "sent": probe_rate * 10, "ok": sum(series[start : start + 10])}
        for start in range(0, probe_seconds, 10)
    ]
    print("drain", drain["codes"], drain["ok_by_second"])
    for window in windows:
        print(window)
    save("recover.json", {"drain": drain, "probe_rate": probe_rate, "windows": windows})


if __name__ == "__main__":
    main()
