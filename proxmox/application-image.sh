#!/bin/bash
# Same reference for locally built images and shared Beat/Flower manifests.
APP_IMAGE=ghcr.io/cole-dexter/california-climate-model:latest

build_local_image() (
    set -eo pipefail
    sudo docker build -t "$APP_IMAGE" .
    sudo docker save "$APP_IMAGE" | sudo k3s ctr images import -
)

apply_shared_service() (
    set -eo pipefail
    # Fail if shared Kubernetes manifests no longer contain the expected image line.
    grep -qx '        image: california-climate-model:latest' "$1" || {
        echo "Unexpected application image in $1" >&2
        exit 1
    }
    sed "s|^        image: california-climate-model:latest$|        image: $APP_IMAGE\\n        imagePullPolicy: IfNotPresent|" "$1" |
        kubectl apply -f -
)
