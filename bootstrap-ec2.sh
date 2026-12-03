#!/usr/bin/env bash
# Ubuntu 24.04 LTS (t3.small) Bootstrap Script for "Hey Chatbot"
# Installs: Python 3.12, AWS CLI v2, AWS SAM CLI, and Docker Engine
# Initializes monorepo layout: cloud-backend/ and desktop-client/

set -euo pipefail

MONOREPO_ROOT="${1:-$HOME/hey-chatbot}"
AWS_DEFAULT_REGION_VALUE="ap-south-1"
TARGET_USER="${SUDO_USER:-$USER}"

log() {
    printf '[bootstrap] %s\n' "$*"
}

require_root_or_sudo() {
    if [[ "${EUID}" -eq 0 ]]; then
        SUDO=""
    elif command -v sudo >/dev/null 2>&1; then
        SUDO="sudo"
    else
        echo "Error: run as root or install sudo." >&2
        exit 1
    fi
}

ensure_swap_for_t3_small() {
    # t3.small has 2 GiB RAM; a 2 GiB swapfile prevents OOM during SAM/Docker builds.
    if [[ ! -f /swapfile ]] && ! swapon --show | grep -q '/swapfile'; then
        log "Creating 2G swapfile for t3.small build stability..."
        ${SUDO} fallocate -l 2G /swapfile
        ${SUDO} chmod 600 /swapfile
        ${SUDO} mkswap /swapfile
        ${SUDO} swapon /swapfile
        if ! grep -q '^/swapfile ' /etc/fstab; then
            echo '/swapfile none swap sw 0 0' | ${SUDO} tee -a /etc/fstab >/dev/null
        fi
    else
        log "Swap already configured."
    fi
}

install_base_packages_and_python() {
    log "Updating apt index and installing base packages + Python 3.12..."
    ${SUDO} apt-get update -y
    ${SUDO} DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        git \
        gnupg \
        jq \
        lsb-release \
        python3.12 \
        python3.12-venv \
        python3-pip \
        unzip

    ${SUDO} update-alternatives --install /usr/bin/python3 python3 /usr/bin/python3.12 1 || true
    python3.12 --version
}

install_aws_cli_v2() {
    local arch zip_url tmp_dir
    arch="$(uname -m)"
    case "${arch}" in
        x86_64|aarch64) ;;
        *)
            echo "Unsupported architecture for AWS CLI v2: ${arch}" >&2
            exit 1
            ;;
    esac

    tmp_dir="$(mktemp -d)"
    zip_url="https://awscli.amazonaws.com/awscli-exe-linux-${arch}.zip"
    log "Installing AWS CLI v2 (${arch})..."
    curl -fsSL "${zip_url}" -o "${tmp_dir}/awscliv2.zip"
    unzip -q "${tmp_dir}/awscliv2.zip" -d "${tmp_dir}"
    ${SUDO} "${tmp_dir}/aws/install" --update
    rm -rf "${tmp_dir}"
    aws --version
}

install_docker() {
    log "Installing Docker Engine from official Ubuntu noble repository..."
    ${SUDO} install -m 0755 -d /etc/apt/keyrings
    if [[ ! -f /etc/apt/keyrings/docker.asc ]]; then
        curl -fsSL https://download.docker.com/linux/ubuntu/gpg | ${SUDO} tee /etc/apt/keyrings/docker.asc >/dev/null
        ${SUDO} chmod a+r /etc/apt/keyrings/docker.asc
    fi

    local arch codename
    arch="$(dpkg --print-architecture)"
    codename="$(. /etc/os-release && echo "${VERSION_CODENAME}")"

    echo "deb [arch=${arch} signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${codename} stable" \
        | ${SUDO} tee /etc/apt/sources.list.d/docker.list >/dev/null

    ${SUDO} apt-get update -y
    ${SUDO} DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        docker-ce \
        docker-ce-cli \
        containerd.io \
        docker-buildx-plugin \
        docker-compose-plugin

    ${SUDO} systemctl enable --now docker
    if id "${TARGET_USER}" >/dev/null 2>&1; then
        ${SUDO} usermod -aG docker "${TARGET_USER}"
    fi
    docker --version
}

install_sam_cli() {
    local arch sam_arch sam_url tmp_dir
    arch="$(uname -m)"
    case "${arch}" in
        x86_64) sam_arch="x86_64" ;;
        aarch64) sam_arch="arm64" ;;
        *)
            echo "Unsupported architecture for AWS SAM CLI: ${arch}" >&2
            exit 1
            ;;
    esac

    tmp_dir="$(mktemp -d)"
    sam_url="https://github.com/aws/aws-sam-cli/releases/latest/download/aws-sam-cli-linux-${sam_arch}.zip"
    log "Installing AWS SAM CLI (${sam_arch})..."
    curl -fsSL "${sam_url}" -o "${tmp_dir}/aws-sam-cli.zip"
    unzip -q "${tmp_dir}/aws-sam-cli.zip" -d "${tmp_dir}/sam-installation"
    ${SUDO} "${tmp_dir}/sam-installation/install" --update
    rm -rf "${tmp_dir}"
    sam --version
}

create_monorepo_structure() {
    log "Creating monorepo structure at ${MONOREPO_ROOT}..."
    mkdir -p \
        "${MONOREPO_ROOT}/cloud-backend/src/ws_handler" \
        "${MONOREPO_ROOT}/cloud-backend/src/gmail_triage" \
        "${MONOREPO_ROOT}/cloud-backend/tests" \
        "${MONOREPO_ROOT}/desktop-client/src" \
        "${MONOREPO_ROOT}/desktop-client/tests"

    if [[ ! -f "${MONOREPO_ROOT}/.gitignore" ]]; then
        cat <<'EOF' > "${MONOREPO_ROOT}/.gitignore"
.aws-sam/
.venv/
__pycache__/
*.py[cod]
.env
*.pem
*.key
samconfig.toml
EOF
    fi

    if [[ ! -d "${MONOREPO_ROOT}/.git" ]]; then
        git -C "${MONOREPO_ROOT}" init -b main
    fi

    if [[ ! -d "${MONOREPO_ROOT}/cloud-backend/.venv" ]]; then
        python3.12 -m venv "${MONOREPO_ROOT}/cloud-backend/.venv"
    fi

    if id "${TARGET_USER}" >/dev/null 2>&1; then
        ${SUDO} chown -R "${TARGET_USER}:${TARGET_USER}" "${MONOREPO_ROOT}"
    fi
}

configure_aws_region_default() {
    local user_home
    user_home="$(eval echo "~${TARGET_USER}")"
    mkdir -p "${user_home}/.aws"
    if [[ ! -f "${user_home}/.aws/config" ]]; then
        cat <<EOF > "${user_home}/.aws/config"
[default]
region = ${AWS_DEFAULT_REGION_VALUE}
output = json
EOF
        if id "${TARGET_USER}" >/dev/null 2>&1; then
            ${SUDO} chown -R "${TARGET_USER}:${TARGET_USER}" "${user_home}/.aws"
        fi
    fi
}

main() {
    require_root_or_sudo
    ensure_swap_for_t3_small
    install_base_packages_and_python
    install_aws_cli_v2
    install_docker
    install_sam_cli
    create_monorepo_structure
    configure_aws_region_default

    log "Bootstrap complete."
    log "Next steps:"
    log "  1. Re-login (or run 'newgrp docker') so group membership takes effect."
    log "  2. Attach an EC2 IAM role or run 'aws configure' for ${AWS_DEFAULT_REGION_VALUE}."
    log "  3. cd ${MONOREPO_ROOT}/cloud-backend && sam build && sam deploy --guided"
}

main "$@"
