# Development/test image: like the production Dockerfile, but skips the slow
# `make production` (localecompile + compress) and only collects static files.
FROM docker.io/pretix/standalone:stable
USER root
COPY --chown=pretixuser . /pretix-nowpayments
RUN pip3 install /pretix-nowpayments
USER pretixuser
RUN cd /pretix/src && python3 -m pretix collectstatic --noinput | tail -1
