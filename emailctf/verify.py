"""Check a key from a student's forwarded email.

    python -m emailctf.verify student@example.com 1a2b3c4d.0123456789abcdef

The key is bound to the address it was sent to.
"""

import sys

from dotenv import load_dotenv

from . import mailer


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    load_dotenv()
    email, key = sys.argv[1], sys.argv[2]
    ok = mailer.verify(email, key)
    print("OK" if ok else "BAD")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
