# The sandbox of the office trial: the agent tool (OpenCode), node and python3. Nothing of yours goes in:
# the bench copies the files of each task into a running container and takes the result out.
#
# Build it once, from the folder of the bench:
#
#     docker build -t local-ai-bench-office sandbox
#
# With a web browser inside, for the tasks whose result is a web page to try (without it they are skipped):
#
#     docker build -t local-ai-bench-office --build-arg BROWSER=chromium sandbox
#
# The build downloads from Docker Hub, Debian and npm. After that the bench never downloads anything
# (it starts containers with --pull never), and a container made from this image has no network at all.
FROM node:22-bookworm-slim

# The version of the agent tool is part of a result: two versions do not work the same way.
ARG OPENCODE_VERSION=1.19.6
# "chromium": adds a headless Chromium. A page written by a model is then opened here, never on your computer.
ARG BROWSER=none

RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 ca-certificates ripgrep \
 && if [ "$BROWSER" = "chromium" ]; then apt-get install -y --no-install-recommends chromium-headless-shell; fi \
 && rm -rf /var/lib/apt/lists/*
RUN npm install --global opencode-ai@${OPENCODE_VERSION} && npm cache clean --force

# The bench starts the container as this user anyway, with a home folder and a work folder kept in memory.
USER 1000:1000
WORKDIR /work
