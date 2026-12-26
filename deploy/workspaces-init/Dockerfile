FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends acl findutils && rm -rf /var/lib/apt/lists/*
COPY init.sh /usr/local/bin/workspaces-init.sh
RUN chmod 0755 /usr/local/bin/workspaces-init.sh
ENTRYPOINT ["/usr/local/bin/workspaces-init.sh"]
