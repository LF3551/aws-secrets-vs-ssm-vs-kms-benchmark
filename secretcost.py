#!/usr/bin/env python3
"""Monthly list price of keeping N values and reading them R times.

A "fetch" is one worker loading all its values once (a pod start, a Lambda
cold start, a cache refresh). The script prices five ways to store the values
and shows the request rate the fleet needs, next to the limit of each service.

    python secretcost.py --values 12 --fetches 2000000 --peak-fetches-per-second 30
"""

import argparse
import json
import math
import pathlib

PRICES = json.loads((pathlib.Path(__file__).parent / "prices.json").read_text())


def options(values, fetches, peak):
    sm = PRICES["secrets_manager"]
    ps = PRICES["parameter_store"]
    batches = math.ceil(values / 10)
    rows = [
        {
            "option": "Parameter Store, standard parameters, default throughput",
            "storage": 0.0,
            "requests": 0.0,
            "calls_per_fetch": batches,
            "limit": "40 calls/s shared by the account in the Region",
            "limit_per_second": 40,
        },
        {
            "option": "Parameter Store, standard parameters, higher throughput",
            "storage": 0.0,
            "requests": fetches * values / 10000 * ps["per_10k_interactions_higher_throughput"],
            "calls_per_fetch": batches,
            "limit": "GetParameters 1,000 calls/s",
            "limit_per_second": 1000,
        },
        {
            "option": "Parameter Store, advanced parameters",
            "storage": values * ps["advanced_parameter_month"],
            "requests": fetches * values / 10000 * ps["per_10k_interactions_advanced"],
            "calls_per_fetch": batches,
            "limit": "40 calls/s unless higher throughput is on",
            "limit_per_second": 40,
        },
        {
            "option": "Secrets Manager, one secret per value",
            "storage": values * sm["secret_month"],
            "requests": fetches * values / 10000 * sm["per_10k_calls"],
            "calls_per_fetch": values,
            "limit": "GetSecretValue 10,000 calls/s",
            "limit_per_second": 10000,
        },
        {
            "option": "Secrets Manager, one JSON secret",
            "storage": sm["secret_month"],
            "requests": fetches / 10000 * sm["per_10k_calls"],
            "calls_per_fetch": 1,
            "limit": "GetSecretValue 10,000 calls/s",
            "limit_per_second": 10000,
        },
    ]
    for row in rows:
        row["total"] = row["storage"] + row["requests"]
        row["peak_calls_per_second"] = peak * row["calls_per_fetch"]
        row["over_limit"] = row["peak_calls_per_second"] > row["limit_per_second"]
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--values", type=int, required=True, help="how many separate values a worker needs")
    parser.add_argument("--fetches", type=int, required=True, help="full loads of all values per month")
    parser.add_argument("--peak-fetches-per-second", type=float, default=0, help="workers loading at the same moment")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    rows = options(args.values, args.fetches, args.peak_fetches_per_second)
    if args.json:
        print(json.dumps(rows, indent=2))
        return
    kms = PRICES["kms"]
    decrypts = args.fetches * args.values
    print(f"{args.values} values, {args.fetches:,} fetches per month, list prices {PRICES['region']} read {PRICES['read_on']}\n")
    print(f"{'option':58} {'storage':>9} {'requests':>10} {'total':>10}  peak calls/s vs limit")
    for row in rows:
        flag = "OVER" if row["over_limit"] else "ok"
        peak = f"{row['peak_calls_per_second']:,.0f} vs {row['limit_per_second']:,} {flag}" if args.peak_fetches_per_second else row["limit"]
        print(f"{row['option']:58} {row['storage']:>9.2f} {row['requests']:>10.2f} {row['total']:>10.2f}  {peak}")
    billed = max(0, decrypts - kms["free_requests_month"]) / 10000 * kms["per_10k_requests"]
    print(
        f"\nKMS: each decrypted value read is one kms:Decrypt, {decrypts:,} per month for separate values."
        f"\nWith a customer managed key that is ${billed:,.2f} in requests plus ${kms['key_month']:.2f} per key."
        "\nSecrets Manager documents its AWS managed key as free; Parameter Store does not say."
    )


if __name__ == "__main__":
    main()
