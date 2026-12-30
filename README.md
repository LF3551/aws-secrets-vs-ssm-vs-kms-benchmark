# aws-secrets-vs-ssm-vs-kms-benchmark

Scripts behind the article
[Secrets Manager vs Parameter Store vs KMS: 300 Workers Asked for Config, None Got It](https://www.alekseialeinikov.com/en/blog/topics/security/secrets-manager-vs-parameter-store-vs-kms-limits-cost).

| Part | What it does | Touches AWS |
| --- | --- | --- |
| `secretcost.py` | Prices N values read R times a month in five shapes and compares the peak call rate with each limit | no |
| `bucketkeys.py` | Lists buckets whose default encryption is SSE-KMS without an S3 Bucket Key | read-only |
| `lab/` | Measures where Parameter Store and Secrets Manager refuse reads, how a fleet cold start ends, and how many KMS calls stand behind a read | creates and deletes a small lab |

## Install

```bash
git clone https://github.com/LF3551/aws-secrets-vs-ssm-vs-kms-benchmark
cd aws-secrets-vs-ssm-vs-kms-benchmark
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Price a setup

```bash
.venv/bin/python secretcost.py --values 12 --fetches 2000000 --peak-fetches-per-second 30
```

A fetch is one worker loading all its values once. Prices are us-east-1 list prices in `prices.json`,
with the price list URLs they were read from. Edit the file for another Region.

## Find buckets without a Bucket Key

```bash
.venv/bin/python bucketkeys.py --profile your-profile
```

It calls `ListBuckets` and `GetBucketEncryption` only.

## The live lab

Run it in an account where nothing else reads parameters: the Parameter Store limit is shared by the
whole account in the Region, and these tests spend it on purpose.

```bash
cd aws-secrets-vs-ssm-vs-kms-benchmark
export AWS_PROFILE=your-profile LAB_REGION=us-east-1
.venv/bin/python lab/setup.py up                      # 12 SecureString parameters, one secret
.venv/bin/python lab/burst.py get-parameter 10,20,40,60,80,120,200
.venv/bin/python lab/burst.py get-parameter 120 sustained 60
.venv/bin/python lab/burst.py get-secret-value 10,60,120,300
.venv/bin/python lab/recover.py                       # burst, then 10 calls a second
.venv/bin/python lab/allowance.py 30,100,300          # allowance after an idle time
.venv/bin/python lab/coldstart.py 300 2               # 300 workers, every strategy and retry mode
.venv/bin/python lab/kmscheck.py run                  # then, 15 minutes later: kmscheck.py count
.venv/bin/python lab/bucketkey.py up
.venv/bin/python lab/bucketkey.py run 1000            # then, 15 minutes later: bucketkey.py count
.venv/bin/python lab/bucketkey.py down
.venv/bin/python lab/setup.py down
```

Results are written to `out/` as JSON.

Things that decide whether the numbers mean anything:

- **Pause between runs.** After a burst, Parameter Store kept refusing part of a 10-calls-a-second
  load for about 80 seconds, and with pauses of 20 to 25 seconds each run depended on the one before.
  After 30 fully quiet seconds the allowance was back. The scripts wait 100 seconds (`LAB_PAUSE`).
- **Credentials that outlive a run.** With credentials that expire within minutes, the SDK refreshes
  them in the middle of a burst and every worker waits on that refresh. Set `LAB_CREDENTIAL_COMMAND`
  to a command that prints `credential_process` JSON and the scripts pin fresh credentials before each run:
  `export LAB_CREDENTIAL_COMMAND="aws configure export-credentials --profile your-profile --format process"`.
- **CloudTrail lag.** The KMS counts come from CloudTrail event history, which is several minutes behind.

## Cost

Standard parameters and their reads are free. A full series sends a few thousand Secrets Manager
calls ($0.05 per 10,000), keeps one secret for an hour or so, and creates one KMS key that
`bucketkey.py down` schedules for deletion. In us-east-1 that came to cents.

## Limits of the method

Workers are threads on one machine, each with its own SDK client. Calls travel over the public
internet, so each takes longer than it would inside AWS. Burst allowance and recovery time are not
documented by AWS; the numbers are from one account on one day.
