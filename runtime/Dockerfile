FROM rocker/r-ver:4.5.3

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && Rscript -e 'install.packages("renv", repos="https://cloud.r-project.org")'

WORKDIR /work
RUN useradd -m -u 1000 rda \
    && mkdir -p /work/inputs /work/outputs \
    && chown -R rda:rda /work

USER rda

# Execution contract: mount /work/inputs read-only, /work/outputs writable.
ENTRYPOINT ["Rscript"]
