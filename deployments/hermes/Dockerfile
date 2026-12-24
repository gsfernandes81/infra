FROM nousresearch/hermes-agent:v1.1.0@sha256:33935c28e77a282086c6e976adb9887221b846fa7f8ef775a93b8b5d47f0c84e
USER root
RUN apt-get update && apt-get install -y --no-install-recommends nftables util-linux curl \
    && rm -rf /var/lib/apt/lists/*
COPY start filter.nft launch.py SOUL.md* /usr/local/lib/hermes-trial/
ENTRYPOINT ["/bin/sh", "/usr/local/lib/hermes-trial/start"]
CMD ["gateway", "run", "--no-supervise"]
