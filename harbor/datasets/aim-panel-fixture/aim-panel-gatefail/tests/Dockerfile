FROM python:3.12-slim
# Separate verifier sandbox. The AIM verifier is host-side (aim_harbor.verifier:AimVerifier); nothing runs here.
WORKDIR /app
COPY . /tests/
