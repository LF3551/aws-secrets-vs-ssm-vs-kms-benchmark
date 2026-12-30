"""How big is the burst allowance after a given idle time?

Spends the allowance, stays idle for N seconds, then fires a 10-second burst
and counts how many calls pass. Repeats for each idle time.

Usage: python lab/allowance.py 30,100,300
"""

import sys
import time

from burst import make_call, run_step
from common import fresh_session, save

BURST_RATE = 150


def main():
    idles = [int(value) for value in sys.argv[1].split(",")]
    rows = []
    fresh_session()
    call = make_call("get-parameter")
    call(0)
    run_step(call, BURST_RATE, 10)  # start from a spent allowance
    for idle in idles:
        time.sleep(idle)
        fresh_session()
        call = make_call("get-parameter")
        step = run_step(call, BURST_RATE, 10)
        rows.append({"idle_seconds": idle, "sent": step["sent"], "ok": step["ok"], "ok_by_second": step["ok_by_second"]})
        print(rows[-1], flush=True)
        save("allowance.json", rows)


if __name__ == "__main__":
    main()
