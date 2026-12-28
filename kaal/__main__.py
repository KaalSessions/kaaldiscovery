"""python -m kaal"""

import logging

import waitress

from .config import from_env, load_env_file
from .web import create_app


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    load_env_file()
    config = from_env()
    if not config.audd_token:
        logging.warning("AUDD_API_TOKEN is not set: links are saved, but nothing is recognized. "
                        "See README.md.")
    app = create_app(config)
    try:
        waitress.serve(app, host=config.host, port=config.port, threads=8)
    finally:
        app.extensions["kaal"]["worker"].stop()


if __name__ == "__main__":
    main()
