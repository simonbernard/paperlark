"""Worker: holt Aufträge aus der Queue und führt die Pipeline aus.

Platzhalter für Phase 0. Die Queue liegt in Postgres
(SELECT ... FOR UPDATE SKIP LOCKED), siehe docs/ARCHITECTURE.md.
"""

import time


def main() -> None:
    print("worker gestartet, noch keine Pipeline implementiert", flush=True)
    while True:
        time.sleep(60)


if __name__ == "__main__":
    main()
