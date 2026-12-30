"""Create or delete the lab resources: 12 SecureString parameters and one secret.

Standard parameters are free to store. The secret costs $0.40 per month,
prorated, so an hour of it is well under one cent.
"""

import json
import sys

from common import PREFIX, SECRET_NAME, client, param_names


def up():
    ssm = client("ssm", {"mode": "standard", "max_attempts": 8})
    for index, name in enumerate(param_names(), start=1):
        ssm.put_parameter(
            Name=name,
            Value=f"value-{index:02d}-" + "x" * 48,
            Type="SecureString",
            Tier="Standard",
            Overwrite=True,
        )
    sm = client("secretsmanager", {"mode": "standard", "max_attempts": 8})
    body = json.dumps({f"p{i:02d}": f"value-{i:02d}-" + "x" * 48 for i in range(1, 13)})
    try:
        sm.create_secret(Name=SECRET_NAME, SecretString=body)
    except sm.exceptions.ResourceExistsException:
        sm.put_secret_value(SecretId=SECRET_NAME, SecretString=body)
    print(f"created {len(param_names())} parameters under {PREFIX} and secret {SECRET_NAME}")


def down():
    ssm = client("ssm", {"mode": "standard", "max_attempts": 8})
    names = param_names()
    for start in range(0, len(names), 10):
        ssm.delete_parameters(Names=names[start : start + 10])
    sm = client("secretsmanager", {"mode": "standard", "max_attempts": 8})
    try:
        sm.delete_secret(SecretId=SECRET_NAME, ForceDeleteWithoutRecovery=True)
    except sm.exceptions.ResourceNotFoundException:
        pass
    print("deleted parameters and secret")


if __name__ == "__main__":
    {"up": up, "down": down}[sys.argv[1]]()
