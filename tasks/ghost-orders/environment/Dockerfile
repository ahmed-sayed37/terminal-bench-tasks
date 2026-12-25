# The day is simulated in its own stage, so the agent never gets the simulation.
FROM python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7 AS day
COPY . /build/
RUN python3 /build/shop_day.py /build/app/days 2026-11-27 \
    && cp -r /build/nginx.conf /build/checkout /build/app/ \
    && chmod -R u=rwX,go=rX /build/app

FROM python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7
COPY --from=day /build/app /app
WORKDIR /app
