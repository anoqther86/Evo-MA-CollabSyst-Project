"""Emit the implemented public schemas: python -m evo_ma.contracts."""

import json

from . import schemas


def main() -> None:
    print(json.dumps(schemas(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
