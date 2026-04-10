FROM docker:27-dind

RUN apk add --no-cache bash python3 py3-pip curl jq coreutils

WORKDIR /experiment

COPY . /experiment/

COPY arena/entrypoint.sh /arena-entrypoint.sh
RUN chmod +x /arena-entrypoint.sh

RUN mkdir -p /proof

ENTRYPOINT ["/arena-entrypoint.sh"]
