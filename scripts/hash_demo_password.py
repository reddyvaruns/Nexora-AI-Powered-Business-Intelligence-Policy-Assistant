"""Create an Argon2id hash for DEMO_PASSWORD_HASH without echoing the input."""
from getpass import getpass

from security.auth import hash_password

if __name__ == "__main__":
    print(hash_password(getpass("Password to hash (input hidden): ")))
