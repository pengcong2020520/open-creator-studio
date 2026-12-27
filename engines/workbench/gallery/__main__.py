"""Standalone gallery CLI."""
import argparse
import json

from . import configure, dispatch


def main():
    parser = argparse.ArgumentParser(description="工作台 · 离线画廊")
    configure(parser)
    args = parser.parse_args()
    try:
        result = {"ok": True, **dispatch(args)}
    except ValueError as exc:
        result = {"ok": False, "error": str(exc)}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
