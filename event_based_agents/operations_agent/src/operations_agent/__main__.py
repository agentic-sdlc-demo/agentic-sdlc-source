import logging

from sdlc_logging import configure_logging

from operations_agent import NAME


def main() -> int:
    """operations_agent runs on Agent Runtime (app.py), started by the event gateway; there is nothing to run here."""
    configure_logging(NAME)
    logging.getLogger(NAME).info("operations_agent runs on Agent Runtime; deploy it with deploy.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
