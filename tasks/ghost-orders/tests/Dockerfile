FROM python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements.txt

# shop_day.py and app are the same files as in environment. All the days are written here,
# and the script of the agent can read them, but it can't open /tests.
COPY . /tests/
RUN cp -r /tests/app /app \
    && python3 /tests/shop_day.py /app/days \
    && chmod -R u=rwX,go=rX /app \
    && chmod 700 /tests \
    && mkdir -p /logs/verifier
WORKDIR /tests
