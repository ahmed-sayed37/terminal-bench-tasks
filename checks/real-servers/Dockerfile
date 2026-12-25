# Build it from the root of the repo, because it runs the files of the task.
FROM python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7
RUN apt-get update \
    && apt-get install -y --no-install-recommends nginx \
    && rm -rf /var/lib/apt/lists/*
COPY checks/real-servers/requirements.txt /lab/requirements.txt
RUN pip install --no-cache-dir --require-hashes -r /lab/requirements.txt
COPY checks/real-servers/stubs tasks/ghost-orders/environment/checkout /lab/checkout/
COPY tasks/ghost-orders/environment/nginx.conf checks/real-servers/compare.py /lab/
WORKDIR /lab/checkout
CMD ["python3", "/lab/compare.py"]
