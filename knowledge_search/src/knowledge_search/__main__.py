from sdlc_logging import configure_logging
from sdlc_service import serve

from knowledge_search import DEFAULT_PORT, SERVICE, create_service


def main() -> None:
    configure_logging(SERVICE)  # before the store loads, so its "knowledge store loaded" line is kept
    serve(create_service(), SERVICE, DEFAULT_PORT)


if __name__ == "__main__":
    main()
