#!/bin/bash
# Sourced by both deploy scripts. Only a readiness marker may reach stdout.
require_climate_secrets() {
    local result
    local template='{{if and .data (index .data "postgres-password") (index .data "grafana-admin-password")}}ready{{end}}'
    if result=$(kubectl get secret climate-model-secrets -n climate-model \
        -o "go-template=$template" 2>/dev/null) && [[ "$result" == ready ]]; then
        return 0
    fi
    printf '%s\n' \
        'Cannot verify climate-model/climate-model-secrets. Check read access and provision both non-empty keys:' \
        'postgres-password and grafana-admin-password. See k8s/README.md, then retry deployment.' >&2
    return 1
}
