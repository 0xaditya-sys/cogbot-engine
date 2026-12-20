#!/bin/bash
set -eu
case "$(( $1 % 50 ))" in
    0|5) docker pull python:3.12-slim ;;
    10|15) docker pull node:22-bookworm-slim ;;
    20|25) printf 'FROM node:22-bookworm-slim\nRUN npm install -g typescript@5.9.3\n' | docker build -t tsjudge - ;;
    30|35) docker pull golang:1.24-bookworm ;;
    40|45) docker pull rust:1.87-slim ;;
    *) exit 1 ;;
esac
