#!/bin/bash
# Sourced after kubectl is selected by deploy-proxmox.sh.
require_longhorn() {
    local driver resource
    driver=$(kubectl get storageclass longhorn -o jsonpath='{.provisioner}') || return 1
    [[ "$driver" == driver.longhorn.io ]] || return 1
    kubectl get csidriver driver.longhorn.io >/dev/null || return 1
    kubectl get crd volumes.longhorn.io >/dev/null || return 1
    for resource in daemonset/longhorn-manager daemonset/longhorn-csi-plugin deployment/csi-provisioner; do
        kubectl rollout status "$resource" -n longhorn-system --timeout=60s || return 1
    done
}
