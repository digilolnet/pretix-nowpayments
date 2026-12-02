# pretix with the Digilol plugins preinstalled: this NOWPayments plugin and
# pretix-optional-email (checkout without an email address). Installing a
# plugin only makes it available; each one is enabled per event in pretix.
#
# The pretix version is pinned on purpose: bump it here, and CI tests the
# plugin against that exact release before the image is built from it.
ARG PRETIX_VERSION=2026.10.0
FROM pretix/standalone:${PRETIX_VERSION}

# Branch, tag or commit of https://github.com/digilolnet/pretix-optional-email
ARG OPTIONAL_EMAIL_REF=main

USER root
COPY --chown=pretixuser . /plugins/pretix-nowpayments
RUN pip3 install --no-cache-dir \
        /plugins/pretix-nowpayments \
        "https://github.com/digilolnet/pretix-optional-email/archive/${OPTIONAL_EMAIL_REF}.tar.gz"
USER pretixuser
# rebuild static files and translations so they include the plugins
RUN cd /pretix/src && make production
