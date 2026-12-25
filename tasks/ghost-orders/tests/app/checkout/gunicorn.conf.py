import logging

bind = "0.0.0.0:8000"
worker_class = "sync"
workers = 4
timeout = 12  # seconds, then the worker is killed and a new one starts
control_socket_disable = True


class Line(logging.Formatter):
    """One line for each record. The tracebacks go to another place."""

    def formatException(self, error):
        return ""


# The checkout service and gunicorn write to the same file.
logconfig_dict = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "line": {"()": Line, "format": "%(asctime)s [%(process)d] %(levelname)s %(message)s"}
    },
    "handlers": {
        "file": {
            "class": "logging.FileHandler",
            "filename": "/var/log/checkout.log",
            "formatter": "line",
        }
    },
    "root": {"level": "INFO", "handlers": ["file"]},
    "loggers": {
        "gunicorn.error": {"level": "INFO", "handlers": [], "propagate": True},
        "gunicorn.access": {"level": "CRITICAL", "handlers": [], "propagate": False},
    },
}
