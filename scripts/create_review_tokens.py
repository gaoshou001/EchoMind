"""Create local, Git-ignored project access tokens without logging credentials."""
import argparse
import json
from pathlib import Path
import secrets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reviewers", type=int, default=1)
    args = parser.parse_args()
    if not 1 <= args.reviewers <= 20:
        parser.error("--reviewers must be between 1 and 20")
    path = Path(__file__).resolve().parent.parent / ".env.render.tokens.json"
    tokens = {secrets.token_urlsafe(32): {"user_id": "owner", "role": "admin"}}
    for index in range(1, args.reviewers + 1):
        tokens[secrets.token_urlsafe(32)] = {"user_id": f"reviewer-{index}", "role": "user"}
    # Exclusive creation prevents accidental rotation of already-issued tokens.
    with path.open("x", encoding="utf-8") as output:
        json.dump(tokens, output, ensure_ascii=False, indent=2)
        output.write("\n")
    print("Created " + str(path))
    print("Treat this file as a secret. Paste its contents into the backend's ECHOMIND_API_TOKENS setting.")


if __name__ == "__main__":
    main()
