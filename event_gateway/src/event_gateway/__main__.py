import asyncio
import os
import sys

from sdlc_logging import configure_logging
from sdlc_service import serve

from event_gateway import DEFAULT_PORT, SERVICE, create_app, create_gateway, run_job
from event_gateway.settings import Settings


def main() -> None:
    """`sdlc-event-gateway`: the service; `sdlc-event-gateway run-job`: one execution of the event runner (DEC-0019),
    the run named by RUN_JOB."""
    if sys.argv[1:] == ["run-job"]:
        configure_logging(SERVICE)
        gateway = create_gateway(Settings.from_env())
        gateway.config.load()
        raise SystemExit(asyncio.run(run_job(gateway, os.environ.get("RUN_JOB", ""))))
    serve(create_app(), SERVICE, DEFAULT_PORT)


if __name__ == "__main__":
    main()
