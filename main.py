"""Entry point for the server (what the Docker image runs).

The code lives in the esp32board package; see docs/DEVELOPMENT.md.
"""
from esp32board import health
from esp32board.app import app, board_link

health.start(board_link)  # email owners when a board goes offline

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8000)
