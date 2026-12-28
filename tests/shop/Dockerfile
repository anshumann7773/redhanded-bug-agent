# A tiny project with one bug, to test the agent without a real model.
FROM python:3.12-slim
RUN apt-get update -qq && apt-get install -y -qq git && pip install -q pytest
WORKDIR /testbed
COPY project .
RUN git init -q && git add -A && git -c user.name=shop -c user.email=shop@example.com commit -qm "The shop"
