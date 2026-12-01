#!/usr/bin/python3
"""Retired QA reservation recovery entry point; recovery remains held."""
import argparse
import json


HOLD = 'Standalone QA reservation recovery is held pending qualification'


def recover(campaign: str, round_id: str, job: str,
            confirmation: str) -> dict:
    """Refuse direct recovery independently of caller-supplied claims."""
    raise RuntimeError(HOLD)


def main() -> int:
    """Preserve legacy arguments and report refusal without state access."""
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('campaign', 'round', 'job', 'confirmation'):
        parser.add_argument('--' + key, required=True)
    parser.add_argument('--inside-lock', action='store_true',
                        help=argparse.SUPPRESS)
    parser.parse_args()
    print(json.dumps({'ok': False, 'error': HOLD}))
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
