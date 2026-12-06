"""The Agent Runtime entry point (`entrypoint_module=operations_agent.app`, `entrypoint_object=app`)."""

from operations_agent.runtime import create_app

app = create_app()
