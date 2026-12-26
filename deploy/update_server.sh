#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

export PATH=/usr/sbin:/usr/bin:/sbin:/bin
cd /

readonly TRUSTED_UPDATER=/usr/local/sbin/betboy-update
readonly TRUSTED_BOOTSTRAP=/usr/local/sbin/betboy-bootstrap
readonly TRUSTED_BACKUP_HELPER=/usr/local/libexec/betboy-backup-runtime.py
readonly TRUSTED_BACKUP_STAGE_HELPER=/usr/local/libexec/betboy-backup-stage-runtime.py
readonly TRUSTED_MIGRATION_MARKER_HELPER=/usr/local/libexec/betboy-challenge-migration-marker.py
readonly TRUSTED_ALERT_HELPER=/usr/local/libexec/betboy-alert.py
readonly LEDGER_HMAC_KEY=/etc/betboy/challenge-ledger-hmac.key
readonly LEDGER_MIGRATION_MARKER=/etc/betboy/challenge-ledger-v2-migrated.json
readonly REPOSITORY_URL=https://github.com/xantharu123-png/btts-pro-analyzer.git
readonly APP_DIR=/opt/betboy/app
readonly VENV_DIR=/opt/betboy/venv
readonly HEALTH_URL=http://127.0.0.1:8501/_stcore/health
readonly PUBLIC_HOST=vps-a30a123f.vps.ovh.net
readonly RECOVERY_BACKUP_DIR=/var/backups/betboy-update
readonly DEPLOY_LOCK=/run/betboy-deploy/deploy.lock
readonly WORKER_WAIT_SECONDS=600

readonly -a BETBOY_TIMERS=(
    betboy-wettfinder.timer
    betboy-quotes.timer
    betboy-football-shadow.timer
    betboy-live-stats.timer
    betboy-tennis.timer
    betboy-esports.timer
    betboy-redcard-settlement.timer
    betboy-redcard-history.timer
    betboy-backup.timer
)
readonly -a BETBOY_WORKERS=(
    betboy-wettfinder.service
    betboy-quotes.service
    betboy-football-shadow.service
    betboy-live-stats.service
    betboy-tennis.service
    betboy-esports.service
    betboy-redcard-settlement.service
    betboy-redcard-history.service
    betboy-backup.service
)

REQUESTED_HEAD="${1:-}"
UPDATE_STARTED=0
UPDATE_COMPLETE=0
APP_STOPPED=0
DATABASE_MIGRATION_STARTED=0
NEW_APP_STARTED=0
PREVIOUS_HEAD=""
TARGET_HEAD=""
FRESH_BACKUP=""
PREFLIGHT_BACKUP=""
CONTEXT_STAGE_DIR=""
ARCHIVE_MAX_BYTES=0
STAGE_DIR=""
TRUSTED_TREE=""
ROLLBACK_ROOT=""
TARGET_MANIFEST=""
PREVIOUS_MANIFEST=""
TARGET_PAYLOAD=""
PREVIOUS_PAYLOAD=""
APP_WAS_ACTIVE=0
APP_WAS_ENABLED=0
BACKUP_HELPER_WAS_PRESENT=0
BACKUP_STAGE_HELPER_WAS_PRESENT=0
MIGRATION_MARKER_HELPER_WAS_PRESENT=0
BACKUP_USER_WAS_PRESENT=0
BACKUP_GROUP_WAS_PRESENT=0
BACKUP_HOME_WAS_PRESENT=0
BACKUP_DIR_WAS_PRESENT=0
BACKUP_DIR_UID=""
BACKUP_DIR_GID=""
BACKUP_DIR_MODE=""
CADDY_UID=""
CADDY_GID=""
CADDY_MODE=""
SOURCE_METADATA_MANIFEST=""
BACKUP_ARCHIVE_INVENTORY=""
BACKUP_PROBE_ARCHIVE=""
PREVIOUS_CHALLENGE_WRITER_BLOB=""
DEPLOY_LOCK_FD=""
AUTHORIZED_MAIN_HEAD=""
MIGRATION_RESUME_TARGET=0
MIGRATION_MARKER_PREVIOUS_HEAD=""
MIGRATION_MARKER_STATUS=""
declare -A TIMER_WAS_ACTIVE=()
declare -A TIMER_WAS_ENABLED=()

log() {
    printf '[betboy-update] %s\n' "$*"
}

die() {
    log "ERROR: $*" >&2
    exit 1
}

acquire_deploy_lock() {
    /usr/bin/python3 -I - "${DEPLOY_LOCK}" <<'PY'
import os
import stat
import sys
from pathlib import Path

path = Path(sys.argv[1])
parent = path.parent
base = parent.parent
base_info = os.lstat(base)
if (
    not stat.S_ISDIR(base_info.st_mode)
    or stat.S_ISLNK(base_info.st_mode)
    or base_info.st_uid != 0
    or base_info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
):
    raise SystemExit("deploy lock base directory is unsafe")
try:
    os.mkdir(parent, 0o700)
except FileExistsError:
    pass
parent_info = os.lstat(parent)
if (
    not stat.S_ISDIR(parent_info.st_mode)
    or stat.S_ISLNK(parent_info.st_mode)
    or parent_info.st_uid != 0
    or stat.S_IMODE(parent_info.st_mode) != 0o700
):
    raise SystemExit("deploy lock directory is unsafe")
flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
try:
    descriptor = os.open(path, flags, 0o600)
except FileExistsError:
    descriptor = os.open(path, os.O_RDWR | getattr(os, "O_NOFOLLOW", 0))
try:
    info = os.fstat(descriptor)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or info.st_uid != 0
        or stat.S_IMODE(info.st_mode) != 0o600
    ):
        raise SystemExit("deploy lock file is unsafe")
finally:
    os.close(descriptor)
PY
    exec {DEPLOY_LOCK_FD}<>"${DEPLOY_LOCK}"
    flock -n "${DEPLOY_LOCK_FD}" \
        || die "Another BetBoy bootstrap/update process already holds the deploy lock."
}

as_betboy() {
    runuser -u betboy -- "$@"
}

ensure_ledger_hmac_key() {
    /usr/bin/python3 -I \
        "$(trusted_file scripts/manage_challenge_integrity_key.py)" \
        --key "${LEDGER_HMAC_KEY}" \
        --application-root "${APP_DIR}" \
        --marker "${LEDGER_MIGRATION_MARKER}" \
        --group betboy \
        --production
}

ensure_backup_principal() {
    local group_exists=0
    local user_exists=0

    getent group betboy-backup >/dev/null && group_exists=1
    getent passwd betboy-backup >/dev/null && user_exists=1
    [[ "${group_exists}" == "${user_exists}" ]] \
        || die "Only one of backup user/group exists; refusing to adopt it."
    if [[ "${group_exists}" == 0 ]]; then
        groupadd --system betboy-backup
        useradd --system --gid betboy-backup \
            --home-dir /var/lib/betboy-backup --no-create-home \
            --shell /usr/sbin/nologin betboy-backup
    fi
    verify_backup_principal
    if [[ -e /var/lib/betboy-backup || -L /var/lib/betboy-backup ]]; then
        verify_backup_home
    else
        install -d -m 0700 -o betboy-backup -g betboy-backup \
            /var/lib/betboy-backup
    fi
    verify_backup_home
}

verify_backup_principal() {
    local group_entry
    local group_gid
    local group_name
    local password_status
    local user_entry
    local user_gid
    local user_home
    local user_name
    local user_shell
    local user_uid

    group_entry=$(getent group betboy-backup) \
        || die "Backup group is missing."
    user_entry=$(getent passwd betboy-backup) \
        || die "Backup account is missing."
    IFS=: read -r group_name _ group_gid _ <<<"${group_entry}"
    IFS=: read -r user_name _ user_uid user_gid _ user_home user_shell \
        <<<"${user_entry}"
    [[ "${group_name}" == betboy-backup && "${user_name}" == betboy-backup ]] \
        || die "Backup principal names are inconsistent."
    [[ "${user_gid}" == "${group_gid}" ]] \
        || die "Backup account has an unexpected primary group."
    [[ "${user_uid}" =~ ^[0-9]+$ && "${group_gid}" =~ ^[0-9]+$ \
        && "${user_uid}" -gt 0 && "${user_uid}" -lt 1000 \
        && "${group_gid}" -gt 0 && "${group_gid}" -lt 1000 ]] \
        || die "Backup principal is not a non-root system principal."
    [[ "${user_home}" == /var/lib/betboy-backup \
        && "${user_shell}" == /usr/sbin/nologin ]] \
        || die "Backup account has unexpected home or shell."
    [[ "$(id -nG betboy-backup)" == betboy-backup ]] \
        || die "Backup account must not have persistent supplementary groups."
    read -r _ password_status _ < <(passwd -S betboy-backup)
    [[ "${password_status}" == L ]] \
        || die "Backup account password is not locked."
}

verify_backup_home() {
    [[ -d /var/lib/betboy-backup && ! -L /var/lib/betboy-backup ]] \
        || die "Backup home is not a real directory."
    [[ "$(stat -c '%U:%G' /var/lib/betboy-backup)" \
        == betboy-backup:betboy-backup \
        && "$(stat -c '%a' /var/lib/betboy-backup)" == 700 ]] \
        || die "Backup home has unexpected owner or mode."
}

git_betboy() {
    as_betboy env -i \
        HOME=/opt/betboy \
        PATH=/usr/bin:/bin \
        GIT_CONFIG_NOSYSTEM=1 \
        GIT_CONFIG_GLOBAL=/dev/null \
        GIT_NO_REPLACE_OBJECTS=1 \
        GIT_TERMINAL_PROMPT=0 \
        git \
        -c core.hooksPath=/dev/null \
        -c core.fsmonitor=false \
        -c credential.helper= \
        -c http.version=HTTP/1.1 \
        -c protocol.file.allow=never \
        -C "${APP_DIR}" "$@"
}

root_git() {
    env -i \
        HOME=/root \
        PATH=/usr/bin:/bin \
        GIT_CONFIG_NOSYSTEM=1 \
        GIT_CONFIG_GLOBAL=/dev/null \
        GIT_NO_REPLACE_OBJECTS=1 \
        GIT_TERMINAL_PROMPT=0 \
        git \
        -c core.hooksPath=/dev/null \
        -c core.fsmonitor=false \
        -c credential.helper= \
        -c http.version=HTTP/1.1 \
        -c protocol.file.allow=never \
        "$@"
}

safe_remove_stage() {
    if [[ -n "${CONTEXT_STAGE_DIR}" ]]; then
        context_hook_data remove-private "${CONTEXT_STAGE_DIR}" \
            || log "WARN: preserving private context staging ${CONTEXT_STAGE_DIR}"
    fi
    if [[ -n "${STAGE_DIR}" && -d "${STAGE_DIR}" \
        && "${STAGE_DIR}" == /var/tmp/betboy-update.* ]]; then
        rm -rf --one-file-system -- "${STAGE_DIR}" \
            || log "WARN: could not remove staging ${STAGE_DIR}"
    fi
    return 0
}

trusted_file() {
    local relative="$1"
    local path="${TRUSTED_TREE}/${relative}"
    [[ -f "${path}" && ! -L "${path}" ]] \
        || die "Trusted commit lacks regular file ${relative}."
    printf '%s\n' "${path}"
}

target_payload_file() {
    local relative="$1"
    local path="${TARGET_PAYLOAD}/${relative}"
    local metadata
    [[ -n "${TARGET_PAYLOAD}" && -f "${path}" && ! -L "${path}" ]] \
        || die "Target payload lacks regular file ${relative}."
    metadata=$(stat -c '%U:%G:%a:%h' "${path}")
    [[ "${metadata}" == root:betboy:640:1 ]] \
        || die "Target payload file is not immutable and group-readable: ${relative}."
    printf '%s\n' "${path}"
}

install_root_file_atomic() {
    local source="$1"
    local destination="$2"
    local mode="$3"
    local owner="$4"
    local group="$5"
    /usr/bin/python3 -I - \
        "${source}" "${destination}" "${mode}" "${owner}" "${group}" <<'PY'
import grp
import os
from pathlib import Path
import pwd
import secrets
import stat
import sys

source = Path(sys.argv[1])
destination = Path(sys.argv[2])
mode = int(sys.argv[3], 8)
uid = pwd.getpwnam(sys.argv[4]).pw_uid
gid = grp.getgrnam(sys.argv[5]).gr_gid
source_info = source.lstat()
parent_info = destination.parent.lstat()
if (
    not stat.S_ISREG(source_info.st_mode)
    or source.is_symlink()
    or source_info.st_nlink != 1
):
    raise SystemExit("atomic install source is unsafe")
if (
    not stat.S_ISDIR(parent_info.st_mode)
    or destination.parent.is_symlink()
    or parent_info.st_uid != 0
    or parent_info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
):
    raise SystemExit("atomic install parent is unsafe")
if os.path.lexists(destination):
    destination_info = destination.lstat()
    if not stat.S_ISREG(destination_info.st_mode) or destination.is_symlink():
        raise SystemExit("atomic install destination is unsafe")
temporary = destination.parent / (
    f".{destination.name}.{os.getpid()}.{secrets.token_hex(8)}.partial"
)
read_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
write_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
try:
    source_fd = os.open(source, read_flags)
    try:
        temporary_fd = os.open(temporary, write_flags, 0o600)
        try:
            while True:
                chunk = os.read(source_fd, 1024 * 1024)
                if not chunk:
                    break
                written = 0
                while written < len(chunk):
                    count = os.write(temporary_fd, chunk[written:])
                    if count <= 0:
                        raise OSError("short atomic root-file write")
                    written += count
            os.fchown(temporary_fd, uid, gid)
            os.fchmod(temporary_fd, mode)
            os.fsync(temporary_fd)
        finally:
            os.close(temporary_fd)
    finally:
        os.close(source_fd)
    os.replace(temporary, destination)
    directory_fd = os.open(
        destination.parent,
        os.O_RDONLY | getattr(os, "O_DIRECTORY", 0),
    )
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)
finally:
    try:
        temporary.unlink()
    except FileNotFoundError:
        pass
PY
}

expected_unit_sha256() {
    case "$1" in
        deploy/systemd/betboy-app.service) printf '%s\n' caa7bc2d4240c82485a6e7913e7fdffb1747987de93e18180e9298a2fb69bc37 ;;
        deploy/systemd/betboy-backup.service) printf '%s\n' 922352a5d3c883cc671da419c5d3fa589cbe9cd025f32d4c4d9f7b6a9648edb8 ;;
        deploy/systemd/betboy-backup.timer) printf '%s\n' 918fd587a63dd57eb538c0e49d3f1dc13ffe1db9c99e46eeb2e4144605596aaa ;;
        deploy/systemd/betboy-esports.service) printf '%s\n' 797abe0db97912ffefbeaa4d804cd8323573ae8ea88b8a4fd60798c3e603aa0b ;;
        deploy/systemd/betboy-esports.timer) printf '%s\n' 09da4e166e6c5198ab014212353a8e0dc393750f09f1f46af723a9ae0f50a77c ;;
        deploy/systemd/betboy-football-shadow.service) printf '%s\n' d4996811605d08de78ee6a92bda70fab2425663a7518d14ba15571fe27fa65f9 ;;
        deploy/systemd/betboy-football-shadow.timer) printf '%s\n' ee402db87bc5d57fbf640f3ef390c5945b4c2667009c428eb4e28dc83f69a84d ;;
        deploy/systemd/betboy-live-stats.service) printf '%s\n' ec614f27eed4f714d117b257b9b382908815eb147e81ed18b8bddc1053c80237 ;;
        deploy/systemd/betboy-live-stats.timer) printf '%s\n' 5ab4d42d74c83f1a58e62b3ef462a4ce331d0f8ceeb2fe14c2c5207d731152a3 ;;
        deploy/systemd/betboy-redcard-history.service) printf '%s\n' a063bd88657bfbcffe804732c48c5302b98c3fd869864383a62f6b2f1daa8795 ;;
        deploy/systemd/betboy-redcard-history.timer) printf '%s\n' 8e888c84244bda2868962831f7106c1ebbcaacc5dd54071004452b05c1d53920 ;;
        deploy/systemd/betboy-redcard-settlement.service) printf '%s\n' f2bdb5ed768012258ecec20f3ba91c0f8290853218f26842524a210aa1ba767a ;;
        deploy/systemd/betboy-redcard-settlement.timer) printf '%s\n' d5bcfcd0962ffc3587ad7590c5d91b49ce6c4cc26b00967c528c2693879ac4cc ;;
        deploy/systemd/betboy-tennis.service) printf '%s\n' 7d87366b633b229322bfcdfa7ff8ca8cd4180ed4359ac97cea94fd69006d354a ;;
        deploy/systemd/betboy-tennis.timer) printf '%s\n' 4fd3d5d9261ad02028038720a26ce5e0ab5c2633d7a44b84112f5504c111ba8b ;;
        deploy/systemd/betboy-wettfinder.service) printf '%s\n' c12feb792108058493780e84050f0455440103a9aaeb9f220f1e0db2502a71df ;;
        deploy/systemd/betboy-wettfinder.timer) printf '%s\n' 40ff275dc73265f36515399e79edaec89169c5df4efd34672144155ee0b4199b ;;
        deploy/systemd/betboy-quotes.service) printf '%s\n' 9e88e88a1c500761e28433813bf416512807704794a8633de1290f6df3560a93 ;;
        deploy/systemd/betboy-quotes.timer) printf '%s\n' 2b73bf052b4a40cde50112f4b104aedf01d20c857ca9444b52957a938d7535e0 ;;
        *) die "Unit is not byte-allowlisted: $1" ;;
    esac
}

expected_backup_stage_helper_sha256() {
    printf '%s\n' 1441158c542e97a19b193fa0cd091b645ec6442d6d8157f1d4fceabbba72b026
}

expected_alert_unit_sha256() {
    printf '%s\n' 1cc83e0a58aca15e80edee3703451ffdd1f1efcee77233eb6867af5b50703e84
}

validate_trusted_alert_unit() {
    local path
    local actual
    path=$(trusted_file deploy/systemd/templates/betboy-alert@.service)
    actual=$(sha256sum -- "${path}" | awk '{print $1}')
    [[ "${actual}" == "$(expected_alert_unit_sha256)" ]] \
        || die "Alert unit template differs from its reviewed byte allowlist."
}

validate_trusted_backup_stage_helper() {
    local path
    local actual
    path=$(trusted_file scripts/stage_runtime_databases.py)
    actual=$(sha256sum -- "${path}" | awk '{print $1}')
    [[ "${actual}" == "$(expected_backup_stage_helper_sha256)" ]] \
        || die "Privileged backup stage helper differs from reviewed bytes."
}

validate_trusted_unit() {
    local relative="$1"
    local path
    local expected
    local actual
    path=$(trusted_file "${relative}")
    expected=$(expected_unit_sha256 "${relative}")
    actual=$(sha256sum -- "${path}" | awk '{print $1}')
    [[ "${actual}" == "${expected}" ]] \
        || die "${relative} differs from its reviewed byte allowlist."
}

check_installed_unit() {
    local name="$1"
    local expected_override="${2:-}"
    local path="/etc/systemd/system/${name}"
    local actual
    local fragment
    local dropins
    local owner
    local mode
    [[ -f "${path}" && ! -L "${path}" ]] || return 1
    owner=$(stat -c '%U:%G' "${path}") || return 1
    mode=$(stat -c '%a' "${path}") || return 1
    [[ "${owner}" == root:root ]] || return 1
    (( (8#${mode} & 022) == 0 )) || return 1
    actual=$(sha256sum -- "${path}" | awk '{print $1}') || return 1
    if [[ -n "${expected_override}" ]]; then
        [[ "${actual}" == "${expected_override}" ]] || return 1
    else
        [[ "${actual}" == "$(expected_unit_sha256 "deploy/systemd/${name}")" ]] \
            || return 1
    fi
    fragment=$(systemctl show "${name}" -p FragmentPath --value) || return 1
    dropins=$(systemctl show "${name}" -p DropInPaths --value) || return 1
    [[ "${fragment}" == "${path}" && -z "${dropins}" ]]
}

verify_installed_previous_unit() {
    local name="$1"
    local reference="${PREVIOUS_PAYLOAD}/deploy/systemd/${name}"
    local target_reference="${TARGET_PAYLOAD}/deploy/systemd/${name}"
    local expected
    local target_expected
    [[ -f "${reference}" && ! -L "${reference}" ]] \
        || die "Previous trusted payload lacks ${name}."
    expected=$(sha256sum -- "${reference}" | awk '{print $1}')
    if [[ "${MIGRATION_RESUME_TARGET}" == 1 ]]; then
        [[ -f "${target_reference}" && ! -L "${target_reference}" ]] \
            || die "Target trusted payload lacks ${name}."
        target_expected=$(sha256sum -- "${target_reference}" | awk '{print $1}')
        check_installed_unit "${name}" "${expected}" \
            || check_installed_unit "${name}" "${target_expected}" \
            || die "Installed ${name} is neither migration predecessor nor target."
    else
        check_installed_unit "${name}" "${expected}" \
            || die "Installed ${name} does not match the previous trusted commit."
    fi
}

verify_installed_unit() {
    local name="$1"
    check_installed_unit "${name}" \
        || die "Installed ${name} failed byte, owner, fragment or drop-in policy."
}

verify_no_unit_dropin_paths() {
    local search_root
    local found
    for search_root in \
        /etc/systemd/system /etc/systemd/system.control \
        /run/systemd/system /run/systemd/system.control \
        /run/systemd/generator.early /run/systemd/generator \
        /run/systemd/generator.late \
        /usr/local/lib/systemd/system /usr/lib/systemd/system \
        /lib/systemd/system; do
        [[ -d "${search_root}" ]] || continue
        found=$(find "${search_root}" -mindepth 1 -maxdepth 1 \
            \( -name 'betboy-*.service.d' -o -name 'betboy-*.timer.d' \
               -o -name 'service.d' -o -name 'timer.d' \) \
            -print -quit)
        [[ -z "${found}" ]] \
            || die "Forbidden systemd drop-in path exists: ${found}"
    done
}

check_no_betboy_processes() {
    local account
    local pids
    for account in betboy betboy-backup; do
        getent passwd "${account}" >/dev/null || continue
        pids=$(pgrep -u "${account}" || true)
        [[ -z "${pids}" ]] || return 1
    done
    return 0
}

verify_no_betboy_processes() {
    check_no_betboy_processes \
        || die "Unexpected betboy process remains after service shutdown."
}

verify_root_owned_file() {
    local path="$1"
    local owner
    local mode
    [[ -f "${path}" && ! -L "${path}" ]] || die "Missing trusted root file: ${path}"
    owner=$(stat -c '%U:%G' "${path}")
    mode=$(stat -c '%a' "${path}")
    [[ "${owner}" == root:root ]] || die "Not root-owned: ${path}"
    (( (8#${mode} & 022) == 0 )) || die "Root file is group/other writable: ${path}"
}

verify_invocation() {
    local invoked_as
    [[ "${EUID}" -eq 0 ]] || die "Run the root-owned updater as root."
    [[ "$#" -eq 1 ]] || die "Usage: ${TRUSTED_UPDATER} <40-hex-origin-main-commit>"
    [[ "${REQUESTED_HEAD}" =~ ^[0-9A-Fa-f]{40}$ ]] \
        || die "Target must be an explicit 40-hex commit."
    REQUESTED_HEAD="${REQUESTED_HEAD,,}"
    invoked_as=$(readlink -f "$0")
    [[ "${invoked_as}" == "${TRUSTED_UPDATER}" ]] \
        || die "Refusing sudo execution from a writable checkout; use ${TRUSTED_UPDATER}."
    verify_root_owned_file "${TRUSTED_UPDATER}"
}

parse_marker_state() {
    /usr/bin/python3 -I - "$1" <<'PY'
import json
import re
import sys

try:
    payload = json.loads(sys.argv[1])
except (TypeError, ValueError) as exc:
    raise SystemExit("migration marker status output is invalid") from exc
if (
    not isinstance(payload, dict)
    or set(payload) != {"previous_head", "status", "target_head"}
    or payload["status"] not in {"in_progress", "complete"}
    or not re.fullmatch(r"[0-9a-f]{40}", str(payload["previous_head"]))
    or not re.fullmatch(r"[0-9a-f]{40}", str(payload["target_head"]))
):
    raise SystemExit("migration marker status output is inconsistent")
print(payload["previous_head"], payload["status"], payload["target_head"])
PY
}

prepare_trusted_tree() {
    local fetched_head
    local marker_state
    local marker_target=""
    STAGE_DIR=$(mktemp -d /var/tmp/betboy-update.XXXXXXXX)
    chown root:betboy "${STAGE_DIR}"
    chmod 0750 "${STAGE_DIR}"
    TRUSTED_TREE="${STAGE_DIR}/source"

    root_git init --quiet "${TRUSTED_TREE}"
    root_git -C "${TRUSTED_TREE}" fetch --quiet --no-tags \
        "${REPOSITORY_URL}" refs/heads/main
    fetched_head=$(root_git -C "${TRUSTED_TREE}" rev-parse FETCH_HEAD)
    AUTHORIZED_MAIN_HEAD="${fetched_head}"
    if [[ -e "${LEDGER_MIGRATION_MARKER}" \
        || -L "${LEDGER_MIGRATION_MARKER}" ]]; then
        [[ -x "${TRUSTED_MIGRATION_MARKER_HELPER}" ]] \
            || die "Migration marker exists without its trusted status helper."
        verify_root_owned_file "${TRUSTED_MIGRATION_MARKER_HELPER}"
        marker_state=$(
            /usr/bin/python3 -I "${TRUSTED_MIGRATION_MARKER_HELPER}" \
                --marker "${LEDGER_MIGRATION_MARKER}" \
                --application-root "${APP_DIR}" status
        ) || die "Migration marker cannot be validated before target selection."
        read -r MIGRATION_MARKER_PREVIOUS_HEAD MIGRATION_MARKER_STATUS \
            marker_target < <(parse_marker_state "${marker_state}") \
            || die "Migration marker status cannot be parsed safely."
    fi
    if [[ "${MIGRATION_MARKER_STATUS}" == in_progress ]]; then
        [[ "${REQUESTED_HEAD}" == "${marker_target}" ]] \
            || die "Migration is incomplete; explicitly resume ${marker_target}."
        root_git -C "${TRUSTED_TREE}" cat-file -e \
            "${REQUESTED_HEAD}^{commit}" \
            || die "Migration resume target is absent from origin/main history."
        root_git -C "${TRUSTED_TREE}" merge-base --is-ancestor \
            "${REQUESTED_HEAD}" "${fetched_head}" \
            || die "Migration resume target is not an ancestor of origin/main."
        MIGRATION_RESUME_TARGET=1
        log "Authorized exact resume for migration target ${REQUESTED_HEAD:0:12}."
    else
        [[ "${fetched_head}" == "${REQUESTED_HEAD}" ]] \
            || die "Requested commit is not the current origin/main tip (${fetched_head})."
    fi
    root_git -C "${TRUSTED_TREE}" checkout --quiet --detach "${REQUESTED_HEAD}"
    TARGET_HEAD=$(root_git -C "${TRUSTED_TREE}" rev-parse HEAD)

    trusted_file requirements.txt >/dev/null
    trusted_file deploy/update_server.sh >/dev/null
    trusted_file deploy/bootstrap_server.sh >/dev/null
    trusted_file scripts/backup_runtime_databases.py >/dev/null
    validate_trusted_backup_stage_helper
    trusted_file scripts/manage_challenge_integrity_key.py >/dev/null
    trusted_file scripts/manage_challenge_migration_marker.py >/dev/null
    trusted_file scripts/migrate_challenge_ledgers.py >/dev/null
    trusted_file deploy/systemd/betboy-app.service >/dev/null
    validate_trusted_unit deploy/systemd/betboy-app.service
    trusted_file scripts/betboy_alert.py >/dev/null
    trusted_file deploy/systemd/templates/betboy-alert@.service >/dev/null
    validate_trusted_alert_unit
    local timer
    for timer in "${BETBOY_TIMERS[@]}"; do
        trusted_file "deploy/systemd/${timer}" >/dev/null
        trusted_file "deploy/systemd/${timer%.timer}.service" >/dev/null
        validate_trusted_unit "deploy/systemd/${timer}"
        validate_trusted_unit "deploy/systemd/${timer%.timer}.service"
    done

    bash -n "$(trusted_file deploy/update_server.sh)"
    bash -n "$(trusted_file deploy/bootstrap_server.sh)"
    systemd-analyze verify \
        "$(trusted_file deploy/systemd/betboy-app.service)" \
        "${BETBOY_TIMERS[@]/#/${TRUSTED_TREE}\/deploy\/systemd\/}" \
        "${BETBOY_WORKERS[@]/#/${TRUSTED_TREE}\/deploy\/systemd\/}"
}

create_trusted_manifests() {
    local manifest_previous="${PREVIOUS_HEAD}"
    if [[ "${MIGRATION_RESUME_TARGET}" == 1 ]]; then
        manifest_previous="${MIGRATION_MARKER_PREVIOUS_HEAD}"
    fi
    TARGET_MANIFEST="${STAGE_DIR}/target-manifest.json"
    PREVIOUS_MANIFEST="${STAGE_DIR}/previous-manifest.json"
    TARGET_PAYLOAD="${STAGE_DIR}/target-payload"
    PREVIOUS_PAYLOAD="${STAGE_DIR}/previous-payload"

    /usr/bin/python3 -I - \
        "${TRUSTED_TREE}" "${manifest_previous}" "${TARGET_HEAD}" \
        "${PREVIOUS_MANIFEST}" "${TARGET_MANIFEST}" \
        "${PREVIOUS_PAYLOAD}" "${TARGET_PAYLOAD}" <<'PY'
import hashlib
import json
import os
import re
import subprocess
import sys

repo, previous, target, previous_out, target_out, previous_payload, target_payload = sys.argv[1:]


def git(*args: str) -> bytes:
    env = {
        "HOME": "/root",
        "PATH": "/usr/bin:/bin",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_TERMINAL_PROMPT": "0",
    }
    return subprocess.run(
        [
            "/usr/bin/git",
            "-c", "core.hooksPath=/dev/null",
            "-c", "core.fsmonitor=false",
            "-c", "credential.helper=",
            "-C", repo,
            *args,
        ],
        check=True,
        stdout=subprocess.PIPE,
        env=env,
    ).stdout


def load_tree(revision: str) -> dict[str, dict[str, str]]:
    result: dict[str, dict[str, str]] = {}
    for record in git("ls-tree", "-rz", revision).split(b"\0"):
        if not record:
            continue
        header, raw_path = record.split(b"\t", 1)
        mode, kind, oid = header.decode("ascii").split()
        path = raw_path.decode("utf-8", "strict")
        if (
            mode not in {"100644", "100755"}
            or kind != "blob"
            or path.startswith("/")
            or ".." in path.split("/")
            or any(ord(char) < 32 for char in path)
        ):
            raise SystemExit(f"unsupported tracked entry: {mode} {kind} {path!r}")
        blob = git("cat-file", "blob", oid)
        result[path] = {
            "mode": mode,
            "sha256": hashlib.sha256(blob).hexdigest(),
            "oid": oid,
        }
    return result


def protected(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return bool(
        path == "config.ini"
        or path == ".streamlit/secrets.toml"
        or path.startswith(("runtime_state/", "runtime_reports/", "backups_runtime/"))
        or path == "tennis/data/calibration_watch_latest.json"
        or re.fullmatch(r"logs/pipeline_.*\.log", path)
        or re.search(r"\.(?:db|sqlite|sqlite3)(?:-(?:wal|shm))?$", name)
        or name == ".env"
    )


old_tree = load_tree(previous)
new_tree = load_tree(target)
for path, entry in new_tree.items():
    if protected(path) and old_tree.get(path) != entry:
        raise SystemExit(
            f"target adds or modifies protected runtime path: {path}"
        )


def write_manifest(path: str, revision: str, tree: dict, other: dict) -> None:
    # A file removed by this revision must not survive as an importable stale file.
    absent = [
        old_path
        for old_path in other
        if old_path not in tree
        and not any(new_path.startswith(old_path + "/") for new_path in tree)
    ]
    payload = {
        "revision": revision,
        "files": {
            name: {"mode": entry["mode"], "sha256": entry["sha256"]}
            for name, entry in tree.items()
        },
        "must_be_absent": sorted(absent),
    }
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=True, sort_keys=True)
        handle.write("\n")


def write_payload(output: str, tree: dict) -> None:
    os.makedirs(output, mode=0o750)
    for relative, entry in tree.items():
        destination = os.path.join(output, *relative.split("/"))
        os.makedirs(os.path.dirname(destination), mode=0o750, exist_ok=True)
        with open(destination, "xb") as handle:
            handle.write(git("cat-file", "blob", entry["oid"]))
        os.chmod(destination, 0o640)
    for directory, _dirnames, _filenames in os.walk(output):
        os.chmod(directory, 0o750)


write_manifest(previous_out, previous, old_tree, new_tree)
write_manifest(target_out, target, new_tree, old_tree)
write_payload(previous_payload, old_tree)
write_payload(target_payload, new_tree)
PY
    chown root:betboy "${PREVIOUS_MANIFEST}" "${TARGET_MANIFEST}"
    chmod 0640 "${PREVIOUS_MANIFEST}" "${TARGET_MANIFEST}"
    chown -R root:betboy "${PREVIOUS_PAYLOAD}" "${TARGET_PAYLOAD}"
}

verify_app_bytes() {
    local manifest="$1"
    as_betboy env PYTHONNOUSERSITE=1 PYTHONPATH= \
        /usr/bin/python3 -I - "${APP_DIR}" "${manifest}" <<'PY'
import hashlib
import json
import os
import stat
import sys
from pathlib import Path

root_argument = Path(sys.argv[1])
if root_argument.is_symlink():
    raise SystemExit("application root must not be a symlink")
root = root_argument.absolute()
resolved_root = root.resolve(strict=True)
if resolved_root != root:
    raise SystemExit("application root must not traverse a symlink")
root = resolved_root
with open(sys.argv[2], encoding="utf-8") as handle:
    manifest = json.load(handle)

for relative, expected in manifest["files"].items():
    path = root.joinpath(*relative.split("/"))
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise SystemExit(f"tracked path is not a regular file: {relative}")
    resolved_path = path.resolve(strict=True)
    try:
        resolved_path.relative_to(resolved_root)
    except ValueError as exc:
        raise SystemExit(f"tracked path escapes application root: {relative}") from exc
    if resolved_path != path.absolute():
        raise SystemExit(f"tracked path traverses a symlink: {relative}")
    actual_mode = "100755" if info.st_mode & stat.S_IXUSR else "100644"
    if actual_mode != expected["mode"]:
        raise SystemExit(f"tracked mode mismatch: {relative}")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != expected["sha256"]:
        raise SystemExit(f"tracked byte mismatch: {relative}")

for relative in manifest["must_be_absent"]:
    path = root.joinpath(*relative.split("/"))
    if os.path.lexists(path):
        raise SystemExit(f"removed tracked path survived update: {relative}")
PY
}

verify_resume_app_bytes() {
    as_betboy env PYTHONNOUSERSITE=1 PYTHONPATH= \
        /usr/bin/python3 -I - \
        "${APP_DIR}" "${PREVIOUS_MANIFEST}" "${TARGET_MANIFEST}" <<'PY'
import hashlib
import json
import os
import stat
import sys
from pathlib import Path

root_argument = Path(sys.argv[1])
if root_argument.is_symlink():
    raise SystemExit("application root must not be a symlink")
root = root_argument.absolute()
resolved_root = root.resolve(strict=True)
if resolved_root != root:
    raise SystemExit("application root must not traverse a symlink")
root = resolved_root
with open(sys.argv[2], encoding="utf-8") as handle:
    previous = json.load(handle)
with open(sys.argv[3], encoding="utf-8") as handle:
    target = json.load(handle)
paths = set(previous["files"]) | set(target["files"])
previous_absent = set(previous["must_be_absent"])
target_absent = set(target["must_be_absent"])
for relative in sorted(paths | previous_absent | target_absent):
    path = root.joinpath(*relative.split("/"))
    variants = [
        manifest["files"][relative]
        for manifest in (previous, target)
        if relative in manifest["files"]
    ]
    if not os.path.lexists(path):
        if relative not in previous_absent | target_absent:
            raise SystemExit(f"resume path is unexpectedly absent: {relative}")
        continue
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise SystemExit(f"resume path is not a regular file: {relative}")
    resolved = path.resolve(strict=True)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise SystemExit(f"resume path escapes application root: {relative}") from exc
    if resolved != path.absolute():
        raise SystemExit(f"resume path traverses a symlink: {relative}")
    actual = {
        "mode": "100755" if info.st_mode & stat.S_IXUSR else "100644",
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }
    if actual not in variants:
        raise SystemExit(f"resume path is neither predecessor nor target: {relative}")
PY
}

apply_trusted_payload() {
    local manifest="$1"
    local payload="$2"
    as_betboy env PYTHONNOUSERSITE=1 PYTHONPATH= \
        /usr/bin/python3 -I - "${APP_DIR}" "${manifest}" "${payload}" <<'PY'
import json
import os
import shutil
import stat
import sys
import tempfile
from pathlib import Path

root = Path(sys.argv[1])
manifest_path = Path(sys.argv[2])
payload_root = Path(sys.argv[3]).resolve(strict=True)
resolved_root = root.resolve(strict=True)
with manifest_path.open(encoding="utf-8") as handle:
    manifest = json.load(handle)


def ensure_parent(relative: str) -> Path:
    current = root
    parts = relative.split("/")
    for part in parts[:-1]:
        current = current / part
        if os.path.lexists(current):
            info = current.lstat()
            if not stat.S_ISDIR(info.st_mode) or current.is_symlink():
                raise SystemExit(f"tracked parent is not a real directory: {relative}")
        else:
            current.mkdir(mode=0o750)
    resolved = current.resolve(strict=True)
    try:
        resolved.relative_to(resolved_root)
    except ValueError as exc:
        raise SystemExit(f"tracked parent escapes app root: {relative}") from exc
    if resolved != current.absolute():
        raise SystemExit(f"tracked parent traverses a symlink: {relative}")
    return current


for relative in manifest.get("must_be_absent", []):
    destination = root.joinpath(*relative.split("/"))
    if os.path.lexists(destination):
        info = destination.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise SystemExit(f"refusing to remove non-file tracked path: {relative}")
        destination.unlink()

for relative, expected in manifest["files"].items():
    parent = ensure_parent(relative)
    source = payload_root.joinpath(*relative.split("/"))
    source_info = source.lstat()
    if not stat.S_ISREG(source_info.st_mode):
        raise SystemExit(f"trusted payload is not regular: {relative}")
    resolved_source = source.resolve(strict=True)
    try:
        resolved_source.relative_to(payload_root)
    except ValueError as exc:
        raise SystemExit(f"trusted payload escapes staging: {relative}") from exc
    destination = root.joinpath(*relative.split("/"))
    if os.path.lexists(destination) and not stat.S_ISREG(destination.lstat().st_mode):
        raise SystemExit(f"refusing to replace non-file tracked path: {relative}")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=parent, delete=False) as handle:
            temporary = Path(handle.name)
            with source.open("rb") as source_handle:
                shutil.copyfileobj(source_handle, handle, length=1024 * 1024)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.chmod(0o755 if expected["mode"] == "100755" else 0o644)
        os.replace(temporary, destination)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
PY
}

prepare_app_checkout() {
    local branch
    local fetched_head
    local ahead
    local behind
    local untracked_conflicts

    [[ -d "${APP_DIR}/.git" ]] || die "Not a Git checkout: ${APP_DIR}"
    [[ -x "${VENV_DIR}/bin/python" ]] || die "Missing venv Python: ${VENV_DIR}/bin/python"
    if [[ "${MIGRATION_RESUME_TARGET}" != 1 ]] \
        && ! git_betboy diff --cached --quiet --no-ext-diff --no-textconv \
            --ignore-submodules --; then
        die "Staged changes exist; preserve or resolve them first."
    fi
    branch=$(git_betboy symbolic-ref --quiet --short HEAD) \
        || die "Detached app HEAD is not deployable."
    [[ "${branch}" == main ]] || die "Expected app branch main, found ${branch}."

    # The network target is fixed here; no configured origin URL is used.
    git_betboy fetch --no-tags "${REPOSITORY_URL}" refs/heads/main
    fetched_head=$(git_betboy rev-parse FETCH_HEAD)
    [[ "${fetched_head}" == "${AUTHORIZED_MAIN_HEAD}" ]] \
        || die "Origin/main changed during deployment preflight."
    git_betboy cat-file -e "${TARGET_HEAD}^{commit}"
    PREVIOUS_HEAD=$(git_betboy rev-parse HEAD)
    [[ "${PREVIOUS_HEAD}" =~ ^[0-9a-f]{40}$ ]] \
        || die "App checkout returned an invalid HEAD."
    root_git -C "${TRUSTED_TREE}" cat-file -e "${PREVIOUS_HEAD}^{commit}" \
        || die "Deployed HEAD is not in the trusted origin/main history."
    if [[ "${MIGRATION_RESUME_TARGET}" == 1 ]]; then
        [[ "${PREVIOUS_HEAD}" == "${TARGET_HEAD}" \
            || "${PREVIOUS_HEAD}" == "${MIGRATION_MARKER_PREVIOUS_HEAD}" ]] \
            || die "Migration resume checkout is neither predecessor nor target."
        root_git -C "${TRUSTED_TREE}" merge-base --is-ancestor \
            "${PREVIOUS_HEAD}" "${TARGET_HEAD}" \
            || die "Migration resume checkout is not in the authorized target history."
    else
        [[ "${fetched_head}" == "${TARGET_HEAD}" ]] \
            || die "App checkout fetched a different main commit."
        root_git -C "${TRUSTED_TREE}" merge-base --is-ancestor \
            "${PREVIOUS_HEAD}" "${TARGET_HEAD}" \
            || die "Deployed HEAD is not an ancestor of trusted origin/main."
    fi
    read -r ahead behind < <(
        root_git -C "${TRUSTED_TREE}" rev-list --left-right --count \
            "${PREVIOUS_HEAD}...${TARGET_HEAD}"
    )
    [[ "${ahead}" == 0 ]] || die "Deployed app branch is ahead of authorized main."
    PREVIOUS_CHALLENGE_WRITER_BLOB=$(root_git -C "${TRUSTED_TREE}" \
        rev-parse "${PREVIOUS_HEAD}:challenge_store.py")
    [[ "${PREVIOUS_CHALLENGE_WRITER_BLOB}" =~ ^[0-9a-f]{40}$ ]] \
        || die "Deployed challenge writer has an invalid Git blob."
    log "Authorized target ${TARGET_HEAD:0:12}; commits to apply: ${behind}."

    if [[ "${MIGRATION_RESUME_TARGET}" != 1 ]]; then
        untracked_conflicts=$(
            comm -12 \
                <(
                    {
                        git_betboy ls-files --others --exclude-standard
                        git_betboy ls-files --others --ignored --exclude-standard
                    } | sort -u
                ) \
                <(
                    root_git -C "${TRUSTED_TREE}" diff \
                        --name-only --diff-filter=ACMRT \
                        "${PREVIOUS_HEAD}" "${TARGET_HEAD}" | sort -u
                )
        )
        [[ -z "${untracked_conflicts}" ]] \
            || die "Untracked or ignored files would be overwritten:${untracked_conflicts//$'\n'/, }"
    fi

    create_trusted_manifests
    if [[ "${MIGRATION_RESUME_TARGET}" == 1 ]]; then
        verify_resume_app_bytes
    else
        verify_app_bytes "${PREVIOUS_MANIFEST}"
    fi
}

prepare_dependencies() {
    local previous_blob
    local target_blob

    previous_blob=$(root_git -C "${TRUSTED_TREE}" \
        rev-parse "${PREVIOUS_HEAD}:requirements.txt")
    target_blob=$(root_git -C "${TRUSTED_TREE}" rev-parse "${TARGET_HEAD}:requirements.txt")
    if [[ "${previous_blob}" != "${target_blob}" ]]; then
        die "requirements.txt changed; use the separately reviewed venv-migration runbook."
    fi

    # The lock pins the transitive set; a changed pin is a dependency change too.
    # A missing lock on either side compares as empty, so it only matters once added.
    previous_blob=$(root_git -C "${TRUSTED_TREE}" \
        rev-parse --verify --quiet "${PREVIOUS_HEAD}:requirements.lock" || true)
    target_blob=$(root_git -C "${TRUSTED_TREE}" \
        rev-parse --verify --quiet "${TARGET_HEAD}:requirements.lock" || true)
    if [[ "${previous_blob}" != "${target_blob}" ]]; then
        die "requirements.lock changed; use the separately reviewed venv-migration runbook."
    fi
    log "requirements.txt unchanged; skipping pip completely."
}

context_hook_data() {
    # Privileged boundary: only this installed, stdlib-only inline program.
    # Never import the app, its venv, NumPy or the backup's secret contents here.
    /usr/bin/env -i PATH=/usr/bin:/bin LANG=C.UTF-8 \
        /usr/bin/timeout --signal=TERM --kill-after=10s 600s \
        /usr/bin/python3 -I -B - "$@" <<'PY'
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import stat
import sys
import shutil
import tempfile
import time
import zipfile

MAX_IMAGE = 4 * 1024 * 1024 * 1024
MAX_REPORT = 1024 * 1024
PATH_CONTRACT = "4b60f595c58548f1992686fcd7d7e737b3b1abbb697348bce729666a5cfcbb58"
PREVIOUS_PATH_CONTRACT = "710b8f8b1bfacf35397aad47d8df2fc9c28f6af60a4888540acfac4030331a8c"
EXCLUDED = {".codex_test_venv", ".git", ".pytest_cache", ".pytest_tmp", ".venv", "__pycache__", "backups_runtime"}
DEPLOYMENT_CHECKS = ["active_models", "manifest_chain", "sqlite_integrity",
                     "sqlite_references", "sqlite_schema"]
PERSISTENCE_FILES = {"model_artifacts.py", "context_observations.py", "context_snapshots.py",
                     "context_runtime.py", "context_runtime_semantics.py"}
RESULT_KEYS = {"status", "schema", "verification_level", "empirical_approval_verified",
    "historical_analysis_verified", "checks", "counts", "active_manifest", "active_slots_hash",
    "active_slot_count", "tour_states"}


def need(condition, reason):
    if not condition:
        raise ValueError(reason)


class ContextResourceError(ValueError):
    """Closed transport admission/deadline failure; never a D4 limitation."""


def object_pairs(pairs):
    value = {}
    for key, item in pairs:
        need(key not in value, "duplicate JSON key")
        value[key] = item
    return value


def decode(raw):
    def bad_constant(value):
        raise ValueError("nonfinite JSON constant")
    return json.loads(raw, object_pairs_hook=object_pairs, parse_constant=bad_constant)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def digest(value):
    need(type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value), "invalid hash")
    return value


def integer(value):
    need(type(value) is int and value >= 0, "expected actual nonnegative integer")
    return value


def hash_list(values):
    need(type(values) is list and values == sorted(set(digest(v) for v in values)), "noncanonical hash list")


def validate_report(value, code):
    need(type(value) is dict and set(value) == RESULT_KEYS, "unknown context report shape")
    need(type(value["schema"]) is int and value["schema"] == 2, "unknown deployment report schema")
    need(value["empirical_approval_verified"] is False, "continuity is not effect certification")
    need(value["historical_analysis_verified"] is False, "deployment is not historical analysis")
    need(type(code) is int and code == 0 and value["status"] == "verified"
         and value["verification_level"] == "deployment",
         "deployment verifier failed or returned a different verification level")
    need(value["checks"] == DEPLOYMENT_CHECKS, "incomplete operational deployment checks")
    need(type(value["counts"]) is dict and set(value["counts"]) ==
         {"artifacts", "manifests", "contents", "observations", "snapshots", "rollbacks"}, "unknown counts")
    for count in value["counts"].values():
        integer(count)
    if value["active_manifest"] is not None:
        digest(value["active_manifest"])
    digest(value["active_slots_hash"])
    integer(value["active_slot_count"])
    need(type(value["tour_states"]) is dict and set(value["tour_states"]) <= {"ATP", "WTA"}, "unknown tour")
    for ref in value["tour_states"].values():
        digest(ref)
    # A1 legitimately allows multiple slot aliases for one immutable artifact.
    need(len(value["tour_states"]) <= value["active_slot_count"], "impossible tour slot count")
    need((value["active_manifest"] is not None) == (value["counts"]["manifests"] > 0), "missing manifest identity")
    need(value["active_manifest"] is not None or value["active_slot_count"] == 0, "slots without a manifest")
    return value


def configuration_lines(raw):
    # Shared closed record grammar for EnvironmentFile and unit records. Only
    # ASCII LF/CRLF/CR delimit records; Unicode never creates another setting.
    text = raw.decode("utf-8", "strict")
    need(not text.startswith("\ufeff") and all((ord(c) >= 32 or c in "\r\n\t")
         and c not in "\x85\u2028\u2029" for c in text), "unsupported configuration encoding")
    return [line.strip(" \t") for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]


def runtime_override(raw):
    # Deliberately closed EnvironmentFile subset, not an incomplete imitation
    # of systemd's multiline/escape language. Ambiguity stops before downtime.
    seen, result = set(), None
    for line in configuration_lines(raw):
        if not line or line.startswith(("#", ";")):
            continue
        match = re.fullmatch(r"([A-Za-z_][A-Za-z_0-9]*)=(.*)", line)
        need(match is not None and "\\" not in line, "unsupported environment record")
        name, value = match.groups()
        need(name not in seen, "duplicate environment assignment")
        seen.add(name)
        value = value.strip(" \t")
        if value.startswith(("'", '"')):
            need(len(value) >= 2 and value[-1] == value[0] and value[0] not in value[1:-1], "unsupported quoted environment record")
            value = value[1:-1]
        else:
            need("'" not in value and '"' not in value, "ambiguous environment quotes")
        if name == "BETBOY_RUNTIME_STATE_DIR":
            result = value.strip(" \t") or None
            # The known app resolver strips Unicode whitespace too. Do not
            # silently turn that different path spelling into an exact route.
            need(result is None or not (result[0].isspace() or result[-1].isspace()), "unsupported runtime path whitespace")
    return result


def relative_name(value):
    need(type(value) is str and value and "\\" not in value
         and all(ord(c) >= 32 for c in value), "unsafe relative path")
    parsed = PurePosixPath(value)
    need(not parsed.is_absolute() and parsed.as_posix() == value and ".." not in parsed.parts
         and ":" not in value and not any(p in EXCLUDED for p in parsed.parts), "unsupported path scope")
    return value


def runtime_relative(app, override):
    root = PurePosixPath(app)
    selected = override or (root / "runtime_state").as_posix()
    pure = PurePosixPath(selected)
    need(root.is_absolute() and root.as_posix() == app and ".." not in root.parts
         and pure.is_absolute() and pure.as_posix() == selected and ".." not in pure.parts
         and "\\" not in selected and ":" not in selected and not selected.startswith("//"), "runtime path must be exact absolute POSIX")
    try:
        relative = (pure / "context_models.db").relative_to(root).as_posix()
    except ValueError as exc:
        raise ValueError("context path is outside existing backup scope") from exc
    return relative_name(relative)


def signature(info):
    return [info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
            info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def directory(path, *, owners, direct=True):
    path = Path(path)
    info = path.lstat()
    need(stat.S_ISDIR(info.st_mode) and info.st_uid in owners
         and (not info.st_mode & 0o022 or (not direct and info.st_mode & stat.S_ISVTX)), "unsafe directory boundary")
    if path.parent != path:
        directory(path.parent, owners=owners, direct=False)
    return info


def sealed_directory(path):
    path = Path(path)
    info = path.lstat()
    need(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022,
         "sealed directory must have root-owned nonwritable ancestors")
    if path.parent != path:
        sealed_directory(path.parent)
    return info


def identity(info):
    return [info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid, info.st_nlink]


def authentication_state(key, marker, app_gid):
    result = {}
    for name, path, maximum in (("key", Path(key), 65), ("marker", Path(marker), 65536)):
        if not os.path.lexists(path):
            result[name] = None
            continue
        raw = read_file(path, maximum=maximum, mode=0o640, gid=app_gid)
        if name == "key":
            need(re.fullmatch(rb"[0-9a-f]{64}\n", raw) is not None, "invalid existing authentication key")
        else:
            value = decode(raw)
            need(type(value) is dict and value.get("contract_version") == 1
                 and value.get("status") in {"in_progress", "complete"}, "invalid existing migration marker")
        result[name] = {"path": str(path), "hash": sha(raw), "signature": signature(file_info(path, owners={0}, mode=0o640, gid=app_gid))}
    return result


def copy_completed_archive(source, destination, receipt, maximum, app_uid, app_gid):
    source, destination = Path(source), Path(destination)
    expected = decode(read_file(receipt, mode=0o600))
    need(type(expected) is dict and set(expected) == {"schema", "path", "size", "sha256", "signature"}
         and type(expected["schema"]) is int and expected["schema"] == 1
         and expected["path"] == str(source), "invalid completed archive receipt")
    size = integer(expected["size"])
    if not 0 < size <= maximum:
        raise ContextResourceError("completed archive exceeds admitted byte budget")
    expected_hash = digest(expected["sha256"])
    need(type(expected["signature"]) is list and all(type(value) is int for value in expected["signature"]), "invalid archive signature")
    initial = file_info(source, owners={0, app_uid}, mode=0o600, gid=app_gid)
    need(initial.st_uid == app_uid and signature(initial) == expected["signature"] and initial.st_size == size,
         "archive changed after producer completion")
    directory(destination.parent, owners={0})
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_BINARY", 0)
    input_fd = os.open(source, flags)
    try:
        need(signature(os.fstat(input_fd)) == expected["signature"], "archive replaced before private copy")
        output_fd = os.open(destination, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_BINARY", 0), 0o600)
        try:
            os.fchown(output_fd, 0, 0)
            os.fchmod(output_fd, 0o600)
            created = identity(os.fstat(output_fd))
            remaining, checksum, deadline = size, hashlib.sha256(), time.monotonic() + 600
            with os.fdopen(output_fd, "wb", closefd=False) as output:
                while remaining:
                    if time.monotonic() >= deadline:
                        raise ContextResourceError("private archive copy deadline exceeded")
                    chunk = os.read(input_fd, min(1024 * 1024, remaining))
                    need(bool(chunk), "archive truncated during private copy")
                    remaining -= len(chunk)
                    checksum.update(chunk)
                    output.write(chunk)
                output.flush()
            need(not os.read(input_fd, 1), "archive grew during private copy")
            need(signature(os.fstat(input_fd)) == expected["signature"]
                 and signature(file_info(source, owners={0, app_uid}, mode=0o600, gid=app_gid)) == expected["signature"]
                 and checksum.hexdigest() == expected_hash, "archive changed during private copy")
            os.fsync(output_fd)
            need(identity(os.fstat(output_fd)) == created
                 and identity(file_info(destination, owners={0}, mode=0o600, gid=0)) == created
                 and os.fstat(output_fd).st_size == size, "private archive destination changed")
        finally:
            os.close(output_fd)
    finally:
        os.close(input_fd)


def discard_verified_work_copy(source, destination, receipt, app_uid, app_gid):
    source, destination, receipt = map(Path, (source, destination, receipt))
    need(source.name == "capture.zip" and source.parent.name in
         {"backup-online-work", "backup-quiesced-work"}
         and source.parent.parent == receipt.parent
         and receipt.name == source.parent.name.removesuffix("-work") + "-production.log",
         "not this update's temporary work archive")
    directory(source.parent, owners={0})  # Producer access already revoked.
    before = file_info(source, owners={0, app_uid}, mode=0o600, gid=app_gid)
    need(before.st_uid == app_uid, "work copy has a foreign owner")
    expected = decode(read_file(receipt, mode=0o600))
    need(expected["path"] == str(source) and expected["signature"] == signature(before),
         "work copy no longer matches its capture receipt")
    saved = file_info(destination, owners={0}, mode=0o600, gid=0)
    need(saved.st_size == before.st_size == expected["size"]
         and file_hash(destination) == digest(expected["sha256"])
         and file_hash(source, owners={0, app_uid}) == expected["sha256"],
         "verified recovery archive does not preserve the work copy")
    need(signature(file_info(source, owners={0, app_uid}, mode=0o600, gid=app_gid)) == signature(before),
         "work copy changed before cleanup")
    source.unlink()  # ONLY the newly produced duplicate; fsynced backup remains.


def file_info(path, *, owners, mode=None, gid=None):
    path = Path(path)
    directory(path.parent, owners=owners)
    info = path.lstat()
    need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid in owners
         and not info.st_mode & 0o022, "unsafe file boundary")
    need(mode is None or stat.S_IMODE(info.st_mode) == mode, "unexpected file mode")
    need(gid is None or info.st_gid == gid, "unexpected file group")
    return info


def read_file(path, *, owners=frozenset({0}), maximum=MAX_REPORT, mode=None, gid=None):
    path = Path(path)
    initial = file_info(path, owners=owners, mode=mode, gid=gid)
    need(initial.st_size <= maximum, "bounded file input exceeded")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
    try:
        need(signature(os.fstat(fd)) == signature(initial), "file changed before read")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            raw = handle.read(maximum + 1)
        need(len(raw) <= maximum and signature(os.fstat(fd)) == signature(initial)
             and signature(file_info(path, owners=owners, mode=mode, gid=gid)) == signature(initial), "file changed during read")
        return raw
    finally:
        os.close(fd)


def file_hash(path, *, owners=frozenset({0})):
    path = Path(path)
    before = file_info(path, owners=owners)
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
    try:
        need(signature(os.fstat(fd)) == signature(before), "hash source replaced")
        result = hashlib.sha256()
        with os.fdopen(fd, "rb", closefd=False) as handle:
            while block := handle.read(1024 * 1024):
                result.update(block)
        need(signature(os.fstat(fd)) == signature(before) and
             signature(file_info(path, owners=owners)) == signature(before), "hash source changed")
        return result.hexdigest()
    finally:
        os.close(fd)


def write_new(path, raw, *, gid=0, mode=0o600):
    path = Path(path)
    directory(path.parent, owners={0})
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0), mode)
    try:
        os.fchown(fd, 0, gid)
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb", closefd=False) as handle:
            handle.write(raw)
            handle.flush()
        os.fsync(fd)
    finally:
        os.close(fd)


def write_record(path, value):
    write_new(path, json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode())


def verify_payload(root, manifest_path, revision, app_gid):
    root = Path(root)
    directory(root, owners={0})
    manifest = decode(read_file(manifest_path, maximum=16 * 1024 * 1024, mode=0o640, gid=app_gid))
    need(type(manifest) is dict and set(manifest) == {"revision", "files", "must_be_absent"}
         and manifest["revision"] == revision and type(manifest["files"]) is dict
         and type(manifest["must_be_absent"]) is list, "invalid trusted payload manifest")
    files = manifest["files"]
    for name, entry in files.items():
        # Tracked seed/input paths are allowed here, but never executed as root.
        need(type(name) is str and not name.startswith("/") and ".." not in PurePosixPath(name).parts
             and "\\" not in name and PurePosixPath(name).as_posix() == name
             and all(ord(c) >= 32 for c in name), "unsafe tracked name")
        need(type(entry) is dict and set(entry) == {"mode", "sha256"}
             and entry["mode"] in {"100644", "100755"}, "invalid tracked manifest entry")
        file_info(root / name, owners={0}, mode=0o640, gid=app_gid)
        need(file_hash(root / name) == digest(entry["sha256"]), "trusted payload hash differs")
    actual = set()
    def fail_walk(error):
        raise ValueError("Cannot traverse trusted payload inventory") from error
    for parent, dirs, names in os.walk(root, followlinks=False, onerror=fail_walk):
        for name in dirs:
            directory(Path(parent) / name, owners={0})
        actual.update((Path(parent) / name).relative_to(root).as_posix() for name in names)
    need(actual == set(files), "unmanifested payload import or missing file")
    return files


def configuration(app, env_path, target, previous, app_uid, app_gid, target_manifest, previous_manifest, previous_head, target_head, backup_head):
    app = Path(app)
    directory(app, owners={0, app_uid})
    targets = verify_payload(target, target_manifest, target_head, app_gid)
    predecessors = verify_payload(previous, previous_manifest, previous_head, app_gid)
    need("runtime_paths.py" in targets and "scripts/verify_context_runtime.py" in targets, "target lacks the reviewed context entry")
    path_module = read_file(Path(target) / "runtime_paths.py", mode=0o640, gid=app_gid)
    need(sha(path_module.replace(b"\r\n", b"\n")) == PATH_CONTRACT, "unsupported runtime path contract")
    old_paths = (read_file(Path(previous) / "runtime_paths.py", mode=0o640, gid=app_gid)
                 if "runtime_paths.py" in predecessors else b"")
    legacy = b"CONTEXT_MODEL_DB_PATH" not in old_paths
    if legacy:
        partial_context = PERSISTENCE_FILES.intersection(predecessors) or any(
            name.startswith(("context_models/", "context_sources/"))
            or (name.startswith("context_") and name.endswith(".py"))
            or name in {"tennis/tour_state.py", "scripts/verify_context_runtime.py"}
            for name in predecessors)
        need(not partial_context, "partial legacy context persistence is ambiguous")
    else:
        need("model_artifacts.py" in predecessors and sha(old_paths.replace(b"\r\n", b"\n")) in {PATH_CONTRACT, PREVIOUS_PATH_CONTRACT},
             "previous runtime path contract is unsupported")
    # Existing unit hashes are checked by the installed updater. Additionally
    # bind their actual shared path records, never parse shell or source env.
    expected_units = {
        "deploy/systemd/betboy-app.service",
        "deploy/systemd/betboy-wettfinder.service",
        "deploy/systemd/betboy-quotes.service",
        "deploy/systemd/betboy-football-shadow.service",
        "deploy/systemd/betboy-live-stats.service",
        "deploy/systemd/betboy-tennis.service",
        "deploy/systemd/betboy-esports.service",
        "deploy/systemd/betboy-redcard-settlement.service",
        "deploy/systemd/betboy-redcard-history.service",
    }
    for tree, files in ((Path(target), targets), (Path(previous), predecessors)):
        units = {n for n in files if n.startswith("deploy/systemd/betboy-") and n.endswith(".service") and not n.endswith("betboy-backup.service")}
        need(units == expected_units, "unexpected runtime service inventory")
        for unit in sorted(units):
            lines = configuration_lines(read_file(tree / unit, mode=0o640, gid=app_gid))
            need(not any(line.endswith("\\") for line in lines), "unreviewed multiline unit record")
            records = [(key.strip(" \t"), value.strip(" \t")) for line in lines if line and not line.startswith(("#", ";"))
                       for key, separator, value in [line.partition("=")] if separator]
            need([value for key, value in records if key == "EnvironmentFile"] == ["-/etc/betboy/betboy.env"],
                 "unreviewed environment-file route")
            need(not any(key == "Environment" and ("BETBOY_RUNTIME_STATE_DIR" in value or "\\" in value) for key, value in records)
                 and not any(key in {"PassEnvironment", "UnsetEnvironment"} for key, _ in records), "ambiguous runtime environment override")
    env = Path(env_path)
    directory(env.parent, owners={0})
    raw_env = read_file(env, maximum=65536, mode=0o640, gid=app_gid) if os.path.lexists(env) else None
    override = runtime_override(raw_env) if raw_env is not None else None
    relative = runtime_relative(app.as_posix(), override)
    path = app / relative
    current = path.parent
    while not os.path.lexists(current):
        current = current.parent
    directory(current, owners={0, app_uid})
    presence = live_signature(path, app_uid)
    need(presence or legacy, "context-capable predecessor has a missing database")
    return {"app": str(app), "env": str(env), "env_hash": None if raw_env is None else sha(raw_env),
        "target": str(target), "previous": str(previous), "target_manifest": str(target_manifest),
        "previous_manifest": str(previous_manifest), "previous_head": previous_head, "target_head": target_head, "backup_head": backup_head,
        "app_uid": app_uid, "app_gid": app_gid, "relative": relative, "legacy": legacy, "present": bool(presence)}


def live_signature(path, app_uid):
    found = {}
    for suffix in ("", "-wal", "-shm", "-journal"):
        name = Path(str(path) + suffix)
        if os.path.lexists(name):
            found[suffix] = signature(file_info(name, owners={0, app_uid}))
    need(not found or "" in found, "context sidecars without their database")
    return found


def load_config(hook):
    value = decode(read_file(Path(hook) / "config.json", mode=0o600))
    keys = {"app", "env", "target", "previous", "app_uid", "app_gid", "target_manifest", "previous_manifest", "previous_head", "target_head", "backup_head"}
    need(type(value) is dict and set(value) == keys | {"env_hash", "relative", "legacy", "present"}, "invalid configuration receipt")
    arguments = {key: value[key] for key in keys}
    arguments["env_path"] = arguments.pop("env")
    current = configuration(**arguments)
    need(current == value, "context configuration/presence changed across downtime")
    return value


def extract_and_seal(archive_path, relative, destination, *, source_head, app_gid):
    archive_path, destination = Path(archive_path), Path(destination)
    sealed_directory(destination.parent)
    before = file_info(archive_path, owners={0}, mode=0o600, gid=0)
    archive_hash = file_hash(archive_path)
    fd = os.open(archive_path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
    member_hash = None
    try:
        need(signature(os.fstat(fd)) == signature(before), "archive replaced before single-member read")
        with os.fdopen(fd, "rb", closefd=False) as source, zipfile.ZipFile(source) as archive:
            infos = archive.infolist()
            names = [i.filename for i in infos]
            need(len(names) == len(set(names)), "duplicate archive members")
            for info in infos:
                relative_name(info.filename)
                need(not info.is_dir() and stat.S_IFMT(info.external_attr >> 16) in {0, stat.S_IFREG}, "nonregular archive member")
            manifest_info = archive.getinfo("MANIFEST.json")
            need(manifest_info.file_size <= MAX_REPORT, "oversized backup manifest")
            manifest = decode(archive.read(manifest_info))
            required = {"created_at", "source_head", "database_count", "databases", "integrity_key"}
            need(type(manifest) is dict and set(manifest) in (required, required | {"migration_marker"})
                 and manifest["source_head"] == source_head, "backup source identity differs")
            entries = manifest["databases"]
            need(type(entries) is list and integer(manifest["database_count"]) == len(entries) and entries, "invalid database inventory")
            paths = []
            for entry in entries:
                need(type(entry) is dict and set(entry) == {"path", "source_size", "backup_size", "sha256"}, "invalid database member record")
                paths.append(relative_name(entry["path"]))
                need(Path(entry["path"]).suffix.casefold() in {".db", ".sqlite", ".sqlite3"}, "non-database inventory entry")
                digest(entry["sha256"])
                integer(entry["source_size"])
                need(integer(entry["backup_size"]) == archive.getinfo(entry["path"]).file_size, "database inventory size differs")
            need(paths == sorted(set(paths)), "noncanonical database inventory")
            allowed = {"MANIFEST.json", *paths}
            for key, expected in (("integrity_key", "integrity/challenge-ledger-hmac.key"),
                                  ("migration_marker", "integrity/challenge-ledger-v2-migrated.json")):
                if key not in manifest:
                    continue
                item = manifest[key]
                need(type(item) is dict and set(item) == {"path", "sha256"} and item["path"] == expected, "invalid integrity inventory identity")
                digest(item["sha256"])
                allowed.add(expected)  # Do NOT read these secret members.
            need(set(names) == allowed, "archive and verified inventory differ")
            if relative in paths:
                member = archive.getinfo(relative)
                need(100 <= member.file_size <= MAX_IMAGE, "context image outside bounded SQLite size")
                member_hash = digest(entries[paths.index(relative)]["sha256"])
                output_fd = os.open(destination, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                try:
                    os.fchown(output_fd, 0, 0)
                    os.fchmod(output_fd, 0o600)
                    created = identity(os.fstat(output_fd))
                    total, header, checksum = 0, b"", hashlib.sha256()
                    with archive.open(member) as handle, os.fdopen(output_fd, "wb", closefd=False) as output:
                        while chunk := handle.read(1024 * 1024):
                            total += len(chunk)
                            need(total <= member.file_size and total <= MAX_IMAGE, "context member exceeds sealed budget")
                            if len(header) < 100:
                                header += chunk[:100 - len(header)]
                            checksum.update(chunk)
                            output.write(chunk)
                        output.flush()
                    os.fsync(output_fd)
                    need(total == member.file_size and checksum.hexdigest() == member_hash, "context archive member integrity differs")
                    need(header[:16] == b"SQLite format 3\x00" and header[18:20] in {b"\x01\x01", b"\x02\x02"}, "not a complete SQLite backup image")
                    need(identity(os.fstat(output_fd)) == created and identity(file_info(destination, owners={0}, mode=0o600)) == created,
                         "context extraction destination changed")
                finally:
                    os.close(output_fd)
        need(signature(os.fstat(fd)) == signature(before)
             and signature(file_info(archive_path, owners={0}, mode=0o600, gid=0)) == signature(before)
             and file_hash(archive_path) == archive_hash, "archive changed during extraction")
    finally:
        os.close(fd)
    if member_hash is not None:
        # Only the newly created private copy receives a SQLite filename.
        # Actual SQLite sealing, never raw-header repair or immutable WAL.
        need(not any(os.path.lexists(str(destination) + s) for s in ("-wal", "-shm", "-journal")), "unsealed copy has companions")
        seal_fd = os.open(destination, os.O_RDWR | os.O_NOFOLLOW)
        try:
            # `created` is the original extraction inode, not a new baseline.
            need(identity(os.fstat(seal_fd)) == created
                 and identity(file_info(destination, owners={0}, mode=0o600)) == created,
                 "extracted snapshot identity changed before sealing")
            need(file_hash(destination) == member_hash, "extracted snapshot digest changed before sealing")
            connection = sqlite3.connect(destination.as_uri() + "?mode=rw", uri=True, timeout=30)
            try:
                connection.execute("PRAGMA trusted_schema=OFF")
                need(connection.execute("PRAGMA journal_mode=DELETE").fetchone() == ("delete",), "snapshot could not be sealed")
                need(connection.execute("PRAGMA quick_check").fetchall() == [("ok",)], "sealed snapshot SQLite check failed")
            finally:
                connection.close()
            need(identity(os.fstat(seal_fd)) == created and identity(file_info(destination, owners={0}, mode=0o600)) == created,
                 "snapshot sealing identity changed")
            need(not any(os.path.lexists(str(destination) + s) for s in ("-wal", "-shm", "-journal")), "snapshot sealing left companions")
            need(os.read(seal_fd, 100)[18:20] == b"\x01\x01", "snapshot is not DELETE mode")
            os.fchown(seal_fd, 0, app_gid)
            os.fchmod(seal_fd, 0o440)
            os.fsync(seal_fd)
        finally:
            os.close(seal_fd)
    return {"archive_hash": archive_hash, "archive_signature": signature(before), "member_hash": member_hash}


def main(args):
    need(getattr(os, "geteuid", lambda: -1)() == 0, "installed updater data boundary requires root")
    command, *args = args
    if command == "create-private":
        need(len(args) == 1 and args[0].isdigit() and int(args[0]) > 0, "invalid private-stage group")
        sealed_directory("/var/lib")
        path = Path(tempfile.mkdtemp(prefix="betboy-context-update.", dir="/var/lib"))
        os.chown(path, 0, int(args[0]))
        os.chmod(path, 0o750)
        write_record(path / "identity.json", identity(sealed_directory(path))[:5])
        print(path)
    elif command == "remove-private":
        need(len(args) == 1 and re.fullmatch(r"/var/lib/betboy-context-update\.[a-z0-9_]{8}", args[0]), "not our private stage")
        path = Path(args[0])
        # Directory link counts change when our phase subdirectories are added.
        need(identity(sealed_directory(path))[:5] == decode(read_file(path / "identity.json", mode=0o600)), "private stage replaced")
        need(shutil.rmtree.avoids_symlink_attacks, "safe private cleanup unavailable")
        shutil.rmtree(path)
    elif command == "seal-launcher":
        need(len(args) == 2 and args[1].isdigit() and int(args[1]) > 0, "invalid launcher principal")
        path = Path(args[0])
        need(path.name == "launcher.py", "unknown launcher path")
        sealed_directory(path.parent)
        initial = file_info(path, owners={0}, mode=0o600, gid=0)
        need(0 < initial.st_size < 16384, "invalid launcher size")
        fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW)
        try:
            need(signature(os.fstat(fd)) == signature(initial), "launcher file replaced")
            os.fchown(fd, 0, int(args[1]))
            os.fchmod(fd, 0o440)
            os.fsync(fd)
        finally:
            os.close(fd)
    elif command == "copy-archive":
        need(len(args) == 6 and all(value.isdigit() and int(value) > 0 for value in args[3:]), "invalid private archive copy arguments")
        copy_completed_archive(args[0], args[1], args[2], int(args[3]), int(args[4]), int(args[5]))
    elif command == "discard-work-copy":
        need(len(args) == 5 and all(value.isdigit() and int(value) > 0 for value in args[3:]),
             "invalid work-copy cleanup arguments")
        discard_verified_work_copy(*args[:3], int(args[3]), int(args[4]))
    elif command == "configure":
        app, env, target, previous, target_manifest, previous_manifest, old, new, backup_head, hook, uid, gid = args
        need(uid.isdigit() and gid.isdigit() and int(uid) > 0 and int(gid) > 0, "invalid app principal")
        need(all(re.fullmatch(r"[0-9a-f]{40}", revision) for revision in (old, new, backup_head)), "invalid release identity")
        need(env == "/etc/betboy/betboy.env", "unreviewed production config source")
        value = configuration(app, env, target, previous, int(uid), int(gid), target_manifest, previous_manifest, old, new, backup_head)
        hook = Path(hook)
        if hook.name == "quiesced":
            # Keep the online environment/payload/path receipt across downtime.
            # Authentication is deliberately not copied: marker preparation is
            # an authorized post-quiesce operation with its own recovery proof.
            need(load_config(hook.parent / "online") == value, "cross-phase configuration changed")
        sealed_directory(hook.parent)
        os.mkdir(hook, 0o750)
        os.chown(hook, 0, int(gid))
        os.chmod(hook, 0o750)
        write_record(hook / "config.json", value)
    elif command == "online-auth":
        need(len(args) == 3 and args[1:] == ["/etc/betboy/challenge-ledger-hmac.key", "/etc/betboy/challenge-ledger-v2-migrated.json"], "unknown authentication paths")
        hook = Path(args[0])
        config = load_config(hook)
        auth = authentication_state(args[1], args[2], config["app_gid"])
        if auth["key"] is None:
            need(config["legacy"] and not config["present"] and auth["marker"] is None,
                 "missing authentication is not a keyless contextless legacy installation")
            print("not_present_legacy")
        else:
            write_record(hook / "authentication.json", auth)
            print("authenticated")
    elif command == "stage":
        if len(args) == 2:
            args.append("quiesced")  # Preserve only the old strictly quiesced internal call.
        need(len(args) == 3 and args[2] in {"online", "quiesced"}, "unknown context phase")
        hook, archive = Path(args[0]), Path(args[1])
        phase = args[2]
        config = load_config(hook)
        path = Path(config["app"]) / config["relative"]
        live = live_signature(path, config["app_uid"])
        destination = hook / "context_models.db"
        proof = extract_and_seal(archive, config["relative"], destination, source_head=config["backup_head"], app_gid=config["app_gid"])
        need(bool(live) == (proof["member_hash"] is not None), "live/backup context presence differs")
        need(live or config["legacy"], "missing database is not a proved legacy installation")
        proof.update({"archive": str(archive), "live": live, "phase": phase,
                      "sealed_hash": file_hash(destination) if live else None,
                      "sealed_signature": signature(file_info(destination, owners={0}, mode=0o440, gid=config["app_gid"])) if live else None})
        write_record(hook / "stage.json", proof)
        print("present" if live else "not_present_legacy")
    elif command == "finish":
        if len(args) == 2:
            args.append("quiesced")
        need(len(args) == 3 and args[2] in {"online", "quiesced"}, "unknown context phase")
        hook, code = Path(args[0]), int(args[1])
        config, proof = load_config(hook), decode(read_file(hook / "stage.json", mode=0o600))
        need(set(proof) == {"archive", "archive_hash", "archive_signature", "member_hash", "live", "phase", "sealed_hash", "sealed_signature"}
             and proof["phase"] == args[2], "unknown stage receipt or phase mismatch")
        need(signature(file_info(proof["archive"], owners={0}, mode=0o600, gid=0)) == proof["archive_signature"]
             and file_hash(proof["archive"]) == proof["archive_hash"], "backup changed after verification")
        current_live = live_signature(Path(config["app"]) / config["relative"], config["app_uid"])
        if proof["phase"] == "quiesced":
            need(current_live == proof["live"], "live source changed during verifier")
        else:
            need(current_live.get("", [])[:6] == proof["live"].get("", [])[:6], "live source identity changed during verifier")
            auth = decode(read_file(hook / "authentication.json", mode=0o600))
            need(authentication_state("/etc/betboy/challenge-ledger-hmac.key", "/etc/betboy/challenge-ledger-v2-migrated.json", config["app_gid"]) == auth,
                 "authentication changed during online verification")
        if proof["member_hash"] is None:
            need(config["legacy"] and not config["present"] and code == 0
                 and not os.path.lexists(hook / "context_models.db"), "invalid legacy absence claim")
            print("Context continuity: not_present_legacy; no model/effect certification.")
        else:
            destination = hook / "context_models.db"
            need(not any(os.path.lexists(str(destination) + s) for s in ("-wal", "-shm", "-journal")), "verifier created companions")
            need(signature(file_info(destination, owners={0}, mode=0o440, gid=config["app_gid"])) == proof["sealed_signature"]
                 and file_hash(destination) == proof["sealed_hash"], "sealed source changed during verifier")
            value = validate_report(decode(read_file(hook / "report.json", maximum=MAX_REPORT, mode=0o600)), code)
            print("Context deployment: verified; historical analysis separate; no model/effect certification.")
    elif command == "dependencies":
        need(len(args) == 2 and args[1] == "0" and read_file(args[0], maximum=1024, mode=0o600) == b"context-dependencies-v2:ok\n", "context dependency preflight failed")
    else:
        raise ValueError("unknown context hook action")


if __name__ == "__main__":
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (2147483648, 2147483648))
        resource.setrlimit(resource.RLIMIT_CPU, (300, 300))
        main(sys.argv[1:])
    except (MemoryError, ContextResourceError):
        print("ContextResourceError", file=sys.stderr)
        raise SystemExit(1)
    except Exception:
        # Never print provider/env/archive data or arbitrary exception strings.
        print("Context continuity check failed (configuration, integrity, or capability).", file=sys.stderr)
        raise SystemExit(1)
PY
}

context_hook_command() {
    local output="$1"
    local output_size line
    shift
    local -a codes
    [[ ! -e "${output}" && ! -L "${output}" ]] || die "Context output already exists."
    if as_betboy /usr/bin/env -i PATH=/usr/bin:/bin LANG=C.UTF-8 \
        OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
        NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 \
        /usr/bin/timeout --signal=TERM --kill-after=10s 600s \
        "$@" 2>&1 | /usr/bin/timeout --signal=TERM --kill-after=10s 610s \
        /usr/bin/head -c 1048577 >"${output}"; then
        codes=("${PIPESTATUS[@]}")
    else
        codes=("${PIPESTATUS[@]}")
    fi
    [[ "${#codes[@]}" == 2 && "${codes[1]}" == 0 ]] \
        || die "Context verifier output could not be captured."
    output_size=$(stat -c '%s' "${output}") || die "Verification output size unavailable."
    [[ "${output_size}" =~ ^[0-9]+$ && "${output_size}" -le 1048576 ]] \
        || die "VerificationResourceError: aggregate output budget exceeded."
    case "${codes[0]}" in
        124|137|152|153) die "VerificationResourceError: child time, memory or file-size limit." ;;
    esac
    while IFS= read -r line || [[ -n "${line}" ]]; do
        line=${line%$'\r'}
        case "${line}" in MemoryError|MemoryError:*|ContextResourceError|ContextResourceError:*)
            die "VerificationResourceError: child memory or capacity limit." ;; esac
    done <"${output}"
    CONTEXT_COMMAND_STATUS="${codes[0]}"
}

verification_launcher_source() {
    # Only installed-updater literals are emitted. No application import or
    # caller-supplied executable/code/environment is accepted by this launcher.
    cat <<'PY'
import hashlib
import os
from pathlib import Path
import pwd
import resource
import stat
import sys

resource.setrlimit(resource.RLIMIT_AS, (2147483648, 2147483648))
resource.setrlimit(resource.RLIMIT_CPU, (300, 300))
environment = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "TMPDIR": "/var/tmp",
    "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1",
    "NUMEXPR_NUM_THREADS": "1", "VECLIB_MAXIMUM_THREADS": "1"}
kind, *args = sys.argv[1:]
if ((kind == "backup" and len(args) == 2 and os.geteuid() == 0)
        or (kind == "backup-service" and len(args) == 1
            and os.geteuid() == pwd.getpwnam("betboy-backup").pw_uid != 0)):
    helper, archive = (map(Path, args) if kind == "backup" else
        (Path("/usr/local/libexec/betboy-backup-runtime.py"), Path(args[0])))
    info = helper.lstat()
    if (helper.name != ("backup_runtime_databases.py" if kind == "backup" else "betboy-backup-runtime.py") or not stat.S_ISREG(info.st_mode)
            or info.st_uid != 0 or info.st_nlink != 1 or info.st_mode & 0o022):
        raise SystemExit("invalid trusted backup child")
    with helper.open("rb") as source:
        checksum = hashlib.file_digest(source, "sha256").hexdigest()
    if checksum != "3ded868c0469dd42829e445b3617d92b8f841f03bb6446a8003007d1a11f0503":
        raise SystemExit("backup child pin differs")
    executable = "/usr/bin/python3"
    command = [executable, "-I", "-B", str(helper), "--verify-only", str(archive)]
    if kind == "backup":
        command.append("--recovery-mode")
elif kind == "d4" and len(args) == 2 and os.geteuid() != 0:
    target, database = map(Path, args)
    executable = "/opt/betboy/venv/bin/python"
    command = [executable, "-I", "-B", str(target / "scripts/verify_context_runtime.py"),
        "--sealed-file", "--deployment-check", "--database", str(database)]
elif kind == "dependencies" and len(args) == 1 and os.geteuid() != 0:
    executable = "/opt/betboy/venv/bin/python"
    program = '''import importlib, sqlite3, sys
sys.path.insert(0, sys.argv[1])
for name in ("numpy", "scipy", "pandas", "sklearn", "context_runtime", "context_runtime_input", "context_runtime_deployment",
             "context_runtime_semantics", "context_models.evaluator", "context_models.activation",
             "tennis.tour_state", "context_transport"):
    importlib.import_module(name)
assert sys.platform == "linux"
from context_runtime_input import open_sealed_connection
assert callable(open_sealed_connection)
connection = sqlite3.connect(":memory:")
try:
    connection.execute("PRAGMA query_only=ON")
    assert connection.execute("PRAGMA query_only").fetchone() == (1,)
finally:
    connection.close()
print("context-dependencies-v2:ok")
'''
    command = [executable, "-I", "-B", "-c", program, args[0]]
else:
    raise SystemExit("invalid verification child selection")
os.execve(executable, command, environment)
PY
}

configure_context_phase() {
    local hook="$1"
    local manifest_previous="${PREVIOUS_HEAD}"
    if [[ "${MIGRATION_RESUME_TARGET}" == 1 ]]; then
        manifest_previous="${MIGRATION_MARKER_PREVIOUS_HEAD}"
    fi
    target_payload_file scripts/verify_context_runtime.py >/dev/null
    context_hook_data configure "${APP_DIR}" /etc/betboy/betboy.env \
        "${TARGET_PAYLOAD}" "${PREVIOUS_PAYLOAD}" \
        "${TARGET_MANIFEST}" "${PREVIOUS_MANIFEST}" "${manifest_previous}" "${TARGET_HEAD}" "${PREVIOUS_HEAD}" \
        "${hook}" "$(id -u betboy)" "$(id -g betboy)"
}

prepare_verification_launcher() {
    local launcher="${CONTEXT_STAGE_DIR}/launcher.py"
    [[ ! -e "${launcher}" && ! -L "${launcher}" ]] || die "Launcher already exists."
    # Check the producer status in this shell. An unchecked process-substitution
    # could feed empty/truncated Python to a verifier and lose its failure code.
    ( set -o noclobber; verification_launcher_source >"${launcher}" ) \
        || die "Verification launcher could not be written completely."
    context_hook_data seal-launcher "${launcher}" "$(id -g betboy)"
}

preflight_context_runtime() {
    CONTEXT_STAGE_DIR=$(context_hook_data create-private "$(id -g betboy)")
    local hook="${CONTEXT_STAGE_DIR}/online"
    local authentication
    configure_context_phase "${hook}"
    prepare_verification_launcher
    context_hook_command "${hook}/dependencies.txt" /usr/bin/python3 -I -B \
        "${CONTEXT_STAGE_DIR}/launcher.py" dependencies "${TARGET_PAYLOAD}"
    context_hook_data dependencies "${hook}/dependencies.txt" "${CONTEXT_COMMAND_STATUS}"
    authentication=$(context_hook_data online-auth "${hook}" "${LEDGER_HMAC_KEY}" "${LEDGER_MIGRATION_MARKER}") \
        || die "Online authentication preflight failed."
    if [[ "${authentication}" == not_present_legacy ]]; then
        log "Proven keyless contextless legacy: preserve first-migration post-quiesce backup route."
        return
    fi
    [[ "${authentication}" == authenticated ]] || die "Unknown online authentication state."
    create_online_preflight_backup
    verify_context_runtime_from_archive online "${hook}" "${PREFLIGHT_BACKUP}"
}

verify_context_runtime_before_update() {
    local hook="${CONTEXT_STAGE_DIR}/quiesced"
    configure_context_phase "${hook}"
    verify_context_runtime_from_archive quiesced "${hook}" "${FRESH_BACKUP}"
}

verify_context_runtime_from_archive() {
    local phase="$1" hook="$2" archive="$3"
    local presence
    [[ "${phase}" == online || "${phase}" == quiesced ]] || die "Unknown context phase."
    if [[ "${phase}" == quiesced ]]; then verify_no_betboy_processes; fi
    presence=$(context_hook_data stage "${hook}" "${archive}" "${phase}")
    if [[ "${presence}" == present ]]; then
        context_hook_command "${hook}/report.json" /usr/bin/python3 -I -B "${CONTEXT_STAGE_DIR}/launcher.py" d4 \
            "${TARGET_PAYLOAD}" "${hook}/context_models.db"
    elif [[ "${presence}" == not_present_legacy ]]; then
        CONTEXT_COMMAND_STATUS=0
    else
        die "Context stage returned an unknown state."
    fi
    if [[ "${phase}" == quiesced ]]; then verify_no_betboy_processes; fi
    context_hook_data finish "${hook}" "${CONTEXT_COMMAND_STATUS}" "${phase}"
}

verify_backup_archive() {
    local archive="$1"
    capture_root_verifier "${archive}.inline.log" /usr/bin/python3 -I -B - "${archive}" <<'PY'
import resource
resource.setrlimit(resource.RLIMIT_AS, (2147483648, 2147483648))
resource.setrlimit(resource.RLIMIT_CPU, (300, 300))
import hashlib
import json
import shutil
import sqlite3
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

archive_path = Path(sys.argv[1])
with zipfile.ZipFile(archive_path) as archive:
    infos = archive.infolist()
    names = [info.filename for info in infos]
    if len(names) != len(set(names)):
        raise SystemExit("backup ZIP contains duplicate members")
    for name in names:
        pure = PurePosixPath(name)
        if pure.is_absolute() or ".." in pure.parts or "\\" in name:
            raise SystemExit(f"unsafe backup member: {name}")
    bad = archive.testzip()
    if bad is not None:
        raise SystemExit(f"bad ZIP CRC: {bad}")
    try:
        manifest = json.loads(archive.read("MANIFEST.json"))
    except (KeyError, ValueError) as exc:
        raise SystemExit("backup manifest missing or invalid") from exc
    databases = manifest.get("databases")
    if not isinstance(databases, list) or not databases:
        raise SystemExit("backup manifest has no databases")
    integrity_key = manifest.get("integrity_key")
    if (
        not isinstance(integrity_key, dict)
        or integrity_key.get("path") != "integrity/challenge-ledger-hmac.key"
        or not isinstance(integrity_key.get("sha256"), str)
        or len(integrity_key["sha256"]) != 64
    ):
        raise SystemExit("backup manifest has no valid ledger integrity key")
    migration_marker = manifest.get("migration_marker")
    if migration_marker is not None and (
        not isinstance(migration_marker, dict)
        or migration_marker.get("path")
        != "integrity/challenge-ledger-v2-migrated.json"
        or not isinstance(migration_marker.get("sha256"), str)
        or len(migration_marker["sha256"]) != 64
    ):
        raise SystemExit("backup manifest has an invalid migration marker")
    expected = {entry["path"] for entry in databases} | {integrity_key["path"]}
    if migration_marker is not None:
        expected.add(migration_marker["path"])
    actual = set(names) - {"MANIFEST.json"}
    if expected != actual or manifest.get("database_count") != len(databases):
        raise SystemExit("backup inventory does not match ZIP members")
    key_payload = archive.read(integrity_key["path"])
    if (
        len(key_payload) != 65
        or not key_payload.endswith(b"\n")
        or any(byte not in b"0123456789abcdef" for byte in key_payload[:-1])
        or hashlib.sha256(key_payload).hexdigest() != integrity_key["sha256"]
    ):
        raise SystemExit("backup ledger integrity key is invalid")
    if migration_marker is not None:
        marker_payload = archive.read(migration_marker["path"])
        try:
            marker = json.loads(marker_payload)
        except ValueError as exc:
            raise SystemExit("backup migration marker is invalid JSON") from exc
        if (
            marker.get("contract_version") != 1
            or marker.get("status") not in {"in_progress", "complete"}
            or hashlib.sha256(marker_payload).hexdigest()
            != migration_marker["sha256"]
        ):
            raise SystemExit("backup migration marker is incomplete")

    with tempfile.TemporaryDirectory(prefix="betboy-update-verify-") as temp:
        current_challenge_present = False
        for index, entry in enumerate(databases):
            destination = Path(temp) / f"database-{index}.db"
            digest = hashlib.sha256()
            with archive.open(entry["path"]) as source, destination.open("wb") as output:
                while chunk := source.read(1024 * 1024):
                    digest.update(chunk)
                    output.write(chunk)
            if digest.hexdigest() != entry["sha256"]:
                raise SystemExit(f"backup digest mismatch: {entry['path']}")
            uri = destination.resolve().as_uri() + "?mode=ro"
            with sqlite3.connect(uri, uri=True, timeout=30) as connection:
                result = connection.execute("PRAGMA quick_check").fetchall()
                if connection.execute(
                    """
                    SELECT 1 FROM sqlite_master
                    WHERE type='table'
                      AND name='challenge_integrity_checkpoint'
                    """
                ).fetchone() is not None:
                    current_challenge_present = True
            if result != [("ok",)]:
                raise SystemExit(f"SQLite quick_check failed: {entry['path']}")
        if current_challenge_present and migration_marker is None:
            raise SystemExit("current challenge backup has no migration marker")
PY
    [[ "${CONTEXT_COMMAND_STATUS}" == 0 ]] || die "Full backup verification failed."
}

capture_root_verifier() {
    local output="$1"
    local output_size line
    shift
    local -a codes
    [[ ! -e "${output}" && ! -L "${output}" ]] || die "Root verification output already exists."
    if /usr/bin/env -i PATH=/usr/bin:/bin LANG=C.UTF-8 TMPDIR=/var/tmp \
        OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
        NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 \
        /usr/bin/timeout --signal=TERM --kill-after=10s 600s "$@" 2>&1 \
        | /usr/bin/timeout --signal=TERM --kill-after=10s 610s /usr/bin/head -c 1048577 >"${output}"; then
        codes=("${PIPESTATUS[@]}")
    else
        codes=("${PIPESTATUS[@]}")
    fi
    [[ "${#codes[@]}" == 2 && "${codes[1]}" == 0 ]] || die "Full backup output capture failed."
    output_size=$(stat -c '%s' "${output}") || die "Full backup output size unavailable."
    [[ "${output_size}" =~ ^[0-9]+$ && "${output_size}" -le 1048576 ]] || die "VerificationResourceError: full backup output budget."
    case "${codes[0]}" in
        124|137|152|153) die "VerificationResourceError: full backup child limit." ;;
    esac
    while IFS= read -r line || [[ -n "${line}" ]]; do
        line=${line%$'\r'}
        case "${line}" in MemoryError|MemoryError:*|ContextResourceError|ContextResourceError:*)
            die "VerificationResourceError: full backup memory or capacity limit." ;; esac
    done <"${output}"
    CONTEXT_COMMAND_STATUS="${codes[0]}"
}

create_online_preflight_backup() {
    PREFLIGHT_BACKUP="${RECOVERY_BACKUP_DIR}/betboy-online-$(date -u +%Y%m%dT%H%M%SZ)-${PREVIOUS_HEAD:0:12}-$$.zip"
    produce_update_backup online "${STAGE_DIR}/backup-online-work" "${PREFLIGHT_BACKUP}" "${PREVIOUS_HEAD}"
}

create_fresh_backup() {
    FRESH_BACKUP="${RECOVERY_BACKUP_DIR}/betboy-preupdate-$(date -u +%Y%m%dT%H%M%SZ)-${PREVIOUS_HEAD:0:12}-$$.zip"
    produce_update_backup quiesced "${STAGE_DIR}/backup-quiesced-work" "${FRESH_BACKUP}" "${PREVIOUS_HEAD}"
}

produce_update_backup() {
    local phase="$1" backup_work="$2" destination_archive="$3" source_head="$4"
    local work_archive
    local partial_archive
    [[ "${phase}" == online || "${phase}" == quiesced ]] || die "Unknown backup phase."
    [[ "${backup_work}" == "${STAGE_DIR}/backup-${phase}-work" ]] || die "Unknown backup work path."

    [[ ! -L /var/backups ]] || die "/var/backups must not be a symlink."
    [[ ! -L "${RECOVERY_BACKUP_DIR}" ]] \
        || die "Recovery backup directory must not be a symlink."
    install -d -m 0700 -o root -g root "${RECOVERY_BACKUP_DIR}"
    verify_root_owned_file "${TRUSTED_UPDATER}"
    [[ "$(stat -c '%U:%G' "${RECOVERY_BACKUP_DIR}")" == root:root ]] \
        || die "Recovery backup directory is not root-owned."
    (( (8#$(stat -c '%a' "${RECOVERY_BACKUP_DIR}") & 077) == 0 )) \
        || die "Recovery backup directory is accessible outside root."

    [[ ! -e "${backup_work}" && ! -L "${backup_work}" ]] || die "Backup work already exists."
    install -d -m 0700 -o betboy -g betboy "${backup_work}"
    work_archive="${backup_work}/capture.zip"
    partial_archive="${destination_archive}.partial.$$"
    [[ ! -e "${work_archive}" && ! -e "${destination_archive}" \
        && ! -e "${partial_archive}" ]] \
        || die "Refusing to overwrite an existing recovery backup."

    log "Creating fresh ${phase} backup (online capture consists of per-database snapshots)."
    context_hook_command "${STAGE_DIR}/backup-${phase}-production.log" /usr/bin/python3 -I -B - \
        "${APP_DIR}" "${work_archive}" "${source_head}" \
        "${LEDGER_HMAC_KEY}" "${LEDGER_MIGRATION_MARKER}" "${ARCHIVE_MAX_BYTES}" <<'PY'
import resource
resource.setrlimit(resource.RLIMIT_AS, (2147483648, 2147483648))
resource.setrlimit(resource.RLIMIT_CPU, (300, 300))
import hashlib
import json
import os
import sqlite3
import stat
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from contextlib import closing
from pathlib import Path

maximum_archive = int(sys.argv[6])
if maximum_archive <= 0:
    raise SystemExit("invalid archive admission budget")
resource.setrlimit(resource.RLIMIT_FSIZE, (maximum_archive, maximum_archive))
os.umask(0o077)
root_argument = Path(sys.argv[1])
if root_argument.is_symlink():
    raise SystemExit("application backup root must not be a symlink")
root = root_argument.absolute()
resolved_root = root.resolve(strict=True)
if resolved_root != root:
    raise SystemExit("application backup root must not traverse a symlink")
root = resolved_root
archive_path = Path(sys.argv[2])
source_head = sys.argv[3]
integrity_key_path = Path(sys.argv[4])
integrity_member = Path("integrity/challenge-ledger-hmac.key")
migration_marker_path = Path(sys.argv[5])
migration_marker_member = Path("integrity/challenge-ledger-v2-migrated.json")
excluded = {
    ".codex_test_venv", ".git", ".pytest_cache", ".pytest_tmp",
    ".venv", "__pycache__", "backups_runtime",
}


def stable_identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid, info.st_nlink)


def capture_inventory():
    found, parents = {}, {}
    def fail_walk(error):
        raise SystemExit("Cannot traverse complete database inventory") from error
    for directory, dirnames, filenames in os.walk(root, followlinks=False, onerror=fail_walk):
        current = Path(directory)
        info = current.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in {0, os.getuid()}
                or info.st_mode & 0o022):
            raise SystemExit("unsafe database directory principal")
        parents[current.relative_to(root).as_posix()] = stable_identity(info)
        kept = []
        for name in dirnames:
            child = current / name
            if name in excluded:
                continue
            child_info = child.lstat()
            if child.is_symlink() or not stat.S_ISDIR(child_info.st_mode):
                raise SystemExit("database path traverses an unsafe directory")
            kept.append(name)
        dirnames[:] = kept
        for name in filenames:
            if Path(name).suffix.casefold() not in {".db", ".sqlite", ".sqlite3"}:
                continue
            source = current / name
            info = source.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or info.st_uid not in {0, os.getuid()} or info.st_mode & 0o022):
                raise SystemExit("database is not one safely owned regular file")
            if source.resolve(strict=True) != source:
                raise SystemExit("database path identity is ambiguous")
            found[source.relative_to(root).as_posix()] = stable_identity(info)
    return found, parents


initial_inventory = capture_inventory()
sources = [root / relative for relative in sorted(initial_inventory[0])]
if not sources:
    raise SystemExit("no runtime databases found")

inventory = []


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


with tempfile.TemporaryDirectory(prefix="database-stage-", dir=archive_path.parent) as temp:
    stage = Path(temp)
    snapshot_total = 0
    for source in sources:
        relative = source.relative_to(root)
        destination = stage / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(source, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            expected = initial_inventory[0][relative.as_posix()]
            if stable_identity(os.fstat(descriptor)) != expected or stable_identity(source.lstat()) != expected:
                raise SystemExit("database replaced before online backup")
            uri = source.as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True, timeout=30)) as source_connection:
                page_size = source_connection.execute("PRAGMA page_size").fetchone()[0]
                def snapshot_progress(status, remaining, total):
                    # Compressed ZIP size cannot bound SQLite restore growth.
                    # A callback follows at most 256 pages (16 MiB at SQLite's
                    # largest page size), covered by the disk safety margin.
                    if snapshot_total + total * page_size > maximum_archive:
                        raise SystemExit("ContextResourceError: total snapshot byte budget exceeded")
                with closing(sqlite3.connect(destination)) as destination_connection:
                    source_connection.backup(destination_connection, pages=256, sleep=0.1, progress=snapshot_progress)
            if stable_identity(os.fstat(descriptor)) != expected or stable_identity(source.lstat()) != expected:
                raise SystemExit("database replaced during online backup")
        finally:
            os.close(descriptor)
        with closing(sqlite3.connect(destination.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
            result = connection.execute("PRAGMA quick_check").fetchall()
        if result != [("ok",)]:
            raise SystemExit(f"SQLite quick_check failed: {relative.as_posix()}")
        snapshot_total += destination.stat().st_size
        if snapshot_total > maximum_archive:
            raise SystemExit("ContextResourceError: total snapshot byte budget exceeded")
        inventory.append({
            "path": relative.as_posix(),
            "source_size": source.stat().st_size,
            "backup_size": destination.stat().st_size,
            "sha256": sha256_file(destination),
        })

    key_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    key_descriptor = os.open(integrity_key_path, key_flags)
    try:
        key_info = os.fstat(key_descriptor)
        key_payload = os.read(key_descriptor, 1024)
        key_extra = os.read(key_descriptor, 1)
    finally:
        os.close(key_descriptor)
    if (
        not stat.S_ISREG(key_info.st_mode)
        or key_info.st_nlink != 1
        or key_info.st_uid != 0
        or key_info.st_gid != os.getgid()
        or stat.S_IMODE(key_info.st_mode) != 0o640
        or key_extra
        or len(key_payload) != 65
        or not key_payload.endswith(b"\n")
        or any(byte not in b"0123456789abcdef" for byte in key_payload[:-1])
    ):
        raise SystemExit("ledger HMAC key metadata or format is invalid")
    staged_key = stage / integrity_member
    staged_key.parent.mkdir(parents=True, exist_ok=True)
    staged_key.write_bytes(key_payload)
    staged_key.chmod(0o600)

    marker_record = None
    if os.path.lexists(migration_marker_path):
        marker_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        marker_descriptor = os.open(migration_marker_path, marker_flags)
        try:
            marker_info = os.fstat(marker_descriptor)
            marker_payload = os.read(marker_descriptor, 65537)
            marker_extra = os.read(marker_descriptor, 1)
        finally:
            os.close(marker_descriptor)
        try:
            marker_json = json.loads(marker_payload)
        except ValueError as exc:
            raise SystemExit("ledger migration marker is invalid JSON") from exc
        if (
            not stat.S_ISREG(marker_info.st_mode)
            or marker_info.st_nlink != 1
            or marker_info.st_uid != 0
            or marker_info.st_gid != os.getgid()
            or stat.S_IMODE(marker_info.st_mode) != 0o640
            or marker_extra
            or len(marker_payload) > 65536
            or marker_json.get("contract_version") != 1
            or marker_json.get("status") not in {"in_progress", "complete"}
        ):
            raise SystemExit("ledger migration marker metadata is invalid")
        staged_marker = stage / migration_marker_member
        staged_marker.parent.mkdir(parents=True, exist_ok=True)
        staged_marker.write_bytes(marker_payload)
        staged_marker.chmod(0o600)
        marker_record = {
            "path": migration_marker_member.as_posix(),
            "sha256": hashlib.sha256(marker_payload).hexdigest(),
        }

    manifest = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_head": source_head,
        "database_count": len(inventory),
        "databases": inventory,
        "integrity_key": {
            "path": integrity_member.as_posix(),
            "sha256": hashlib.sha256(key_payload).hexdigest(),
        },
    }
    if marker_record is not None:
        manifest["migration_marker"] = marker_record
    manifest_path = stage / "MANIFEST.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=True, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    with zipfile.ZipFile(
        archive_path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9
    ) as archive:
        archive.write(manifest_path, "MANIFEST.json")
        archive.write(staged_key, integrity_member.as_posix())
        if marker_record is not None:
            archive.write(staged_marker, migration_marker_member.as_posix())
        for entry in inventory:
            archive.write(stage / entry["path"], entry["path"])
    if capture_inventory() != initial_inventory:
        raise SystemExit("database inventory or principal changed during online capture")
    # Existing authentication bytes must bind the capture; never create or
    # complete a migration marker here. Ordinary DB size/time changes are OK.
    for path, payload in ((integrity_key_path, key_payload), (migration_marker_path, marker_payload if marker_record else None)):
        if payload is None:
            if os.path.lexists(path):
                raise SystemExit("authentication appeared during capture")
        else:
            flags = os.O_RDONLY | os.O_NOFOLLOW
            descriptor = os.open(path, flags)
            try:
                info = os.fstat(descriptor)
                original = key_info if path == integrity_key_path else marker_info
                if (stable_identity(info) != stable_identity(original)
                        or stable_identity(path.lstat()) != stable_identity(original)
                        or os.read(descriptor, len(payload) + 1) != payload):
                    raise SystemExit("authentication changed during capture")
            finally:
                os.close(descriptor)
    descriptor = os.open(archive_path, os.O_RDWR | os.O_NOFOLLOW)
    try:
        captured = os.fstat(descriptor)
        def archive_signature(info):
            return [*stable_identity(info), info.st_size, info.st_mtime_ns, info.st_ctime_ns]
        if not 0 < captured.st_size <= maximum_archive:
            raise SystemExit("ContextResourceError: archive exceeds admitted byte budget")
        checksum = hashlib.sha256()
        while chunk := os.read(descriptor, 1024 * 1024):
            checksum.update(chunk)
        if archive_signature(os.fstat(descriptor)) != archive_signature(captured) or archive_signature(archive_path.lstat()) != archive_signature(captured):
            raise SystemExit("produced archive changed before completion")
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    print(json.dumps({"schema": 1, "path": str(archive_path), "size": captured.st_size,
        "sha256": checksum.hexdigest(), "signature": archive_signature(captured)}, sort_keys=True))
PY
    [[ "${CONTEXT_COMMAND_STATUS}" == 0 ]] || die "Fresh backup capture failed before acceptance."
    # The staging parent cannot be renamed by betboy. Revoke its only access
    # before any root pathname operation on the newly-created archive.
    chown root:root "${backup_work}"
    chmod 0700 "${backup_work}"
    [[ -f "${work_archive}" && ! -L "${work_archive}" \
        && "$(stat -c '%U:%G' "${work_archive}")" == betboy:betboy \
        && "$(stat -c '%h' "${work_archive}")" == 1 ]] \
        || die "Backup helper did not produce one regular betboy-owned archive."
    # Copy to a new root-owned inode: revoking the producer directory alone
    # cannot revoke an already-open application file descriptor.
    context_hook_data copy-archive "${work_archive}" "${partial_archive}" "${STAGE_DIR}/backup-${phase}-production.log" \
        "${ARCHIVE_MAX_BYTES}" "$(id -u betboy)" "$(id -g betboy)"
    verify_backup_archive "${partial_archive}"
    capture_root_verifier "${partial_archive}.helper.log" /usr/bin/python3 -I -B "${CONTEXT_STAGE_DIR}/launcher.py" backup \
        "$(trusted_file scripts/backup_runtime_databases.py)" "${partial_archive}"
    [[ "${CONTEXT_COMMAND_STATUS}" == 0 ]] || die "Full backup restore/authentication verification failed."
    /usr/bin/python3 -I - "${partial_archive}" "${destination_archive}" <<'PY'
import os
import stat
import sys
from pathlib import Path

partial = Path(sys.argv[1])
target = Path(sys.argv[2])
if partial.parent != target.parent or os.path.lexists(target):
    raise SystemExit("recovery backup publication target is unsafe")
flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
descriptor = os.open(partial, flags)
try:
    info = os.fstat(descriptor)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or info.st_uid != 0
        or info.st_gid != 0
        or stat.S_IMODE(info.st_mode) != 0o600
    ):
        raise SystemExit("recovery backup partial metadata is unsafe")
    os.fsync(descriptor)
finally:
    os.close(descriptor)
os.rename(partial, target)
directory = os.open(
    target.parent,
    os.O_RDONLY | getattr(os, "O_DIRECTORY", 0),
)
try:
    os.fsync(directory)
finally:
    os.close(directory)
PY
    log "Fresh root-protected ${phase} backup verified: ${destination_archive}"
    context_hook_data discard-work-copy "${work_archive}" "${destination_archive}" \
        "${STAGE_DIR}/backup-${phase}-production.log" "$(id -u betboy)" "$(id -g betboy)"
    log "Removed only the verified duplicate work archive; recovery backup retained."
}

verify_clean_worktree() {
    local revision="$1"
    git_betboy diff --cached --quiet --no-ext-diff --no-textconv \
        --ignore-submodules "${revision}" -- \
        || return 1
}

purge_python_caches() {
    as_betboy env PYTHONNOUSERSITE=1 PYTHONPATH= \
        /usr/bin/python3 -I - "${APP_DIR}" <<'PY'
import os
import shutil
import sys
from pathlib import Path

root = Path(sys.argv[1])
for directory, dirnames, _filenames in os.walk(root, topdown=True, followlinks=False):
    current = Path(directory)
    kept = []
    for name in dirnames:
        candidate = current / name
        if candidate.is_symlink():
            kept.append(name)
        elif name == "__pycache__":
            shutil.rmtree(candidate)
        else:
            kept.append(name)
    dirnames[:] = kept
PY
}

verify_untracked_policy() {
    local inventory="${STAGE_DIR}/untracked-paths.bin"
    local resume_tracked="${STAGE_DIR}/resume-tracked-paths.bin"
    git_betboy ls-files -z --others --exclude-standard >"${inventory}"
    git_betboy ls-files -z --others --ignored --exclude-standard >>"${inventory}"
    : >"${resume_tracked}"
    if [[ "${MIGRATION_RESUME_TARGET}" == 1 ]]; then
        root_git -C "${TRUSTED_TREE}" ls-tree -rz --name-only \
            "${MIGRATION_MARKER_PREVIOUS_HEAD}" >>"${resume_tracked}"
        root_git -C "${TRUSTED_TREE}" ls-tree -rz --name-only \
            "${TARGET_HEAD}" >>"${resume_tracked}"
    fi
    chown root:betboy "${inventory}" "${resume_tracked}"
    chmod 0640 "${inventory}" "${resume_tracked}"

    as_betboy env PYTHONNOUSERSITE=1 PYTHONPATH= \
        /usr/bin/python3 -I - \
        "${APP_DIR}" "${inventory}" "${resume_tracked}" <<'PY'
import os
import re
import stat
import sys
from pathlib import Path, PurePosixPath

root = Path(sys.argv[1])
resolved_root = root.resolve(strict=True)
raw_paths = Path(sys.argv[2]).read_bytes().split(b"\0")
trusted_paths = {
    raw.decode("utf-8", "strict")
    for raw in Path(sys.argv[3]).read_bytes().split(b"\0")
    if raw
}
paths = sorted(
    {
        raw.decode("utf-8", "strict")
        for raw in raw_paths
        if raw and raw.decode("utf-8", "strict") not in trusted_paths
    }
)
dangerous_suffixes = (
    ".py", ".pyc", ".pyo", ".so", ".pth", ".egg-link", ".sh",
)


def is_allowed_data(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return bool(
        path in {"config.ini", ".env", ".streamlit/secrets.toml"}
        or path.startswith(("runtime_state/", "runtime_reports/"))
        or re.fullmatch(r"\.shadow_cache/[^/]+\.pkl", path)
        or re.fullmatch(r"scan_jobs/(?:.*/)?[^/]+\.json", path)
        or re.search(r"\.(?:db|sqlite|sqlite3)(?:-(?:wal|shm))?$", name)
        or re.fullmatch(r"logs/pipeline_[^/]+\.log", path)
        or re.fullmatch(r"reports/weekly_[^/]+\.html", path)
        or path == "tennis/data/calibration_watch_latest.json"
    )


for relative in paths:
    pure = PurePosixPath(relative)
    if pure.is_absolute() or ".." in pure.parts or any(ord(c) < 32 for c in relative):
        raise SystemExit(f"unsafe untracked path: {relative!r}")
    if relative.lower().endswith(dangerous_suffixes):
        raise SystemExit(f"untracked executable/code file is forbidden: {relative}")
    path = root.joinpath(*pure.parts)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o111:
        raise SystemExit(f"untracked non-data entry is forbidden: {relative}")
    resolved = path.resolve(strict=True)
    try:
        resolved.relative_to(resolved_root)
    except ValueError as exc:
        raise SystemExit(f"untracked path escapes app root: {relative}") from exc
    if resolved != path.absolute():
        raise SystemExit(f"untracked path traverses a symlink: {relative}")
    if not is_allowed_data(relative):
        raise SystemExit(f"untracked path is outside the runtime allowlist: {relative}")
PY
}

read_unit_enablement_state() {
    local state
    state=$(systemctl is-enabled "$1" 2>/dev/null || true)
    [[ "${state}" == enabled || "${state}" == disabled ]] \
        || die "Cannot classify unit enablement safely (${state:-error}): $1"
    printf '%s\n' "${state}"
}

read_unit_activity_state() {
    local state
    state=$(systemctl is-active "$1" 2>/dev/null || true)
    [[ "${state}" == active || "${state}" == inactive ]] \
        || die "Cannot classify unit activity safely (${state:-error}): $1"
    printf '%s\n' "${state}"
}

remember_unit_state() {
    local state
    local timer
    state=$(read_unit_activity_state betboy-app.service)
    if [[ "${state}" == active ]]; then
        APP_WAS_ACTIVE=1
    fi
    state=$(read_unit_enablement_state betboy-app.service)
    if [[ "${state}" == enabled ]]; then
        APP_WAS_ENABLED=1
    fi
    for timer in "${BETBOY_TIMERS[@]}"; do
        TIMER_WAS_ACTIVE["${timer}"]=0
        TIMER_WAS_ENABLED["${timer}"]=0
        state=$(read_unit_activity_state "${timer}")
        if [[ "${state}" == active ]]; then
            TIMER_WAS_ACTIVE["${timer}"]=1
        fi
        state=$(read_unit_enablement_state "${timer}")
        if [[ "${state}" == enabled ]]; then
            TIMER_WAS_ENABLED["${timer}"]=1
        fi
    done
}

durable_os_sync() {
    /usr/bin/python3 -I - <<'PY'
import os

os.sync()
PY
}

persist_runtime_autostart_disabled() {
    local failed=0
    local state
    local unit
    local worker

    # Some worker services are intentionally static.  Ignore disable's aggregate
    # status and verify the fail-closed outcome for every unit below.
    systemctl disable betboy-app.service \
        "${BETBOY_TIMERS[@]}" "${BETBOY_WORKERS[@]}" >/dev/null 2>&1 || true
    durable_os_sync || failed=1
    for unit in betboy-app.service "${BETBOY_TIMERS[@]}"; do
        state=$(systemctl is-enabled "${unit}" 2>/dev/null || true)
        if [[ "${state}" != disabled ]]; then
            failed=1
            log "Runtime unit is not exactly disabled (${state:-error}): ${unit}"
        fi
    done
    for worker in "${BETBOY_WORKERS[@]}"; do
        state=$(systemctl is-enabled "${worker}" 2>/dev/null || true)
        if [[ "${state}" != static ]]; then
            failed=1
            log "Worker unit is not exactly static (${state:-error}): ${worker}"
        fi
    done
    return "${failed}"
}

disable_runtime_autostart() {
    persist_runtime_autostart_disabled \
        || die "Runtime autostart could not be disabled durably."
    log "Runtime autostart disabled durably until ledger migration completes."
}

snapshot_backup_principal_state() {
    local group_exists=0
    local user_exists=0

    getent group betboy-backup >/dev/null && group_exists=1
    getent passwd betboy-backup >/dev/null && user_exists=1
    [[ "${group_exists}" == "${user_exists}" ]] \
        || die "Only one of backup user/group exists before migration."
    BACKUP_GROUP_WAS_PRESENT="${group_exists}"
    BACKUP_USER_WAS_PRESENT="${user_exists}"
    if [[ "${user_exists}" == 1 ]]; then
        verify_backup_principal
    fi
    if [[ -e /var/lib/betboy-backup || -L /var/lib/betboy-backup ]]; then
        [[ "${user_exists}" == 1 ]] \
            || die "Backup home exists without its dedicated principal."
        verify_backup_home
        BACKUP_HOME_WAS_PRESENT=1
    fi
}

restore_backup_principal_state() {
    if [[ "${BACKUP_HOME_WAS_PRESENT}" == 0 \
        && ( -e /var/lib/betboy-backup || -L /var/lib/betboy-backup ) ]]; then
        [[ -d /var/lib/betboy-backup && ! -L /var/lib/betboy-backup ]] \
            || return 1
        rmdir -- /var/lib/betboy-backup || return 1
    fi
    if [[ "${BACKUP_USER_WAS_PRESENT}" == 0 ]] \
        && getent passwd betboy-backup >/dev/null; then
        userdel betboy-backup || return 1
    fi
    if [[ "${BACKUP_GROUP_WAS_PRESENT}" == 0 ]] \
        && getent group betboy-backup >/dev/null; then
        groupdel betboy-backup || return 1
    fi
}

verify_restored_backup_principal_state() {
    if [[ "${BACKUP_USER_WAS_PRESENT}" == 1 ]]; then
        ( verify_backup_principal ) || return 1
    elif getent passwd betboy-backup >/dev/null; then
        return 1
    fi
    if [[ "${BACKUP_GROUP_WAS_PRESENT}" == 1 ]]; then
        getent group betboy-backup >/dev/null || return 1
    elif getent group betboy-backup >/dev/null; then
        return 1
    fi
    if [[ "${BACKUP_HOME_WAS_PRESENT}" == 1 ]]; then
        ( verify_backup_home ) || return 1
    elif [[ -e /var/lib/betboy-backup || -L /var/lib/betboy-backup ]]; then
        return 1
    fi
}

snapshot_backup_source_metadata() {
    SOURCE_METADATA_MANIFEST="${ROLLBACK_ROOT}/backup-source-metadata.json"
    /usr/bin/python3 -I - \
        "${APP_DIR}" "${SOURCE_METADATA_MANIFEST}" <<'PY'
import json
import os
import stat
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve(strict=True)
manifest = Path(sys.argv[2])
excluded = {".codex_test_venv", ".git", ".pytest_cache", ".pytest_tmp"}
suffixes = (
    ".db", ".sqlite", ".sqlite3",
    ".db-wal", ".db-shm", ".db-journal",
    ".sqlite-wal", ".sqlite-shm", ".sqlite-journal",
    ".sqlite3-wal", ".sqlite3-shm", ".sqlite3-journal",
)
selected: set[Path] = set()

def fail_walk(error):
    raise SystemExit("Cannot traverse rollback metadata inventory") from error

for current, directories, files in os.walk(root, topdown=True, followlinks=False, onerror=fail_walk):
    current_path = Path(current)
    kept = []
    for name in directories:
        child = current_path / name
        if name in excluded:
            continue
        child_info = child.lstat()
        if child.is_symlink() or not stat.S_ISDIR(child_info.st_mode):
            raise SystemExit(f"metadata path traverses an unsafe directory: {child}")
        kept.append(name)
    directories[:] = kept
    for name in files:
        if not name.casefold().endswith(suffixes):
            continue
        path = current_path / name
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise SystemExit(f"runtime database path is not one regular file: {path}")
        selected.add(path)
        parent = path.parent
        while parent == root or root in parent.parents:
            selected.add(parent)
            if parent == root:
                break
            parent = parent.parent

records = []
for path in sorted(selected, key=lambda item: (len(item.parts), str(item))):
    info = path.lstat()
    kind = "directory" if stat.S_ISDIR(info.st_mode) else "file"
    if kind == "file" and not stat.S_ISREG(info.st_mode):
        raise SystemExit(f"metadata source changed type: {path}")
    records.append({
        "path": str(path),
        "kind": kind,
        "uid": info.st_uid,
        "gid": info.st_gid,
        "mode": stat.S_IMODE(info.st_mode),
    })

temporary = manifest.with_suffix(".partial")
with temporary.open("w", encoding="utf-8") as handle:
    json.dump(records, handle, ensure_ascii=True, sort_keys=True)
    handle.flush()
    os.fsync(handle.fileno())
os.replace(temporary, manifest)
directory_fd = os.open(manifest.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
try:
    os.fsync(directory_fd)
finally:
    os.close(directory_fd)
PY
}

apply_backup_source_metadata() {
    local mode="$1"
    [[ -n "${SOURCE_METADATA_MANIFEST}" \
        && -f "${SOURCE_METADATA_MANIFEST}" \
        && ! -L "${SOURCE_METADATA_MANIFEST}" ]] || return 0
    /usr/bin/python3 -I - \
        "${APP_DIR}" "${SOURCE_METADATA_MANIFEST}" "${mode}" <<'PY'
import json
import os
import stat
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve(strict=True)
manifest = Path(sys.argv[2])
mode = sys.argv[3]
records = json.loads(manifest.read_text(encoding="utf-8"))
if not isinstance(records, list):
    raise SystemExit("invalid source metadata manifest")

for record in sorted(records, key=lambda item: len(Path(item["path"]).parts), reverse=True):
    path = Path(record["path"])
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise SystemExit(f"metadata path escapes app root: {path}") from exc
    info = path.lstat()
    expected_kind = record["kind"]
    actual_kind = "directory" if stat.S_ISDIR(info.st_mode) else "file"
    if actual_kind != expected_kind or (
        actual_kind == "file" and not stat.S_ISREG(info.st_mode)
    ):
        raise SystemExit(f"metadata path changed type: {path}")
    if mode == "restore":
        os.chown(path, int(record["uid"]), int(record["gid"]), follow_symlinks=False)
        os.chmod(path, int(record["mode"]))
        info = path.lstat()
    if (
        info.st_uid != int(record["uid"])
        or info.st_gid != int(record["gid"])
        or stat.S_IMODE(info.st_mode) != int(record["mode"])
    ):
        raise SystemExit(f"metadata mismatch after {mode}: {path}")
PY
}

snapshot_backup_archives() {
    local candidate="${ROLLBACK_ROOT}/backup-archive-snapshot"
    [[ -z "${BACKUP_ARCHIVE_INVENTORY}" ]] \
        || die "Backup rollback snapshot was already published."
    /usr/bin/python3 -I \
        "$(trusted_file scripts/backup_runtime_databases.py)" \
        --snapshot-backup-tree /var/backups/betboy "${candidate}"
    [[ -d "${candidate}" && ! -L "${candidate}" \
        && -f "${candidate}/manifest.json" \
        && ! -L "${candidate}/manifest.json" ]] \
        || die "Backup rollback snapshot was not published safely."
    BACKUP_ARCHIVE_INVENTORY="${candidate}"
}

restore_backup_archives() {
    local helper="${TRUSTED_TREE}/scripts/backup_runtime_databases.py"
    [[ -z "${BACKUP_ARCHIVE_INVENTORY}" ]] && return 0
    [[ -d "${BACKUP_ARCHIVE_INVENTORY}" \
        && ! -L "${BACKUP_ARCHIVE_INVENTORY}" \
        && -f "${BACKUP_ARCHIVE_INVENTORY}/manifest.json" \
        && ! -L "${BACKUP_ARCHIVE_INVENTORY}/manifest.json" ]] \
        || return 1
    [[ -f "${helper}" && ! -L "${helper}" ]] || return 1
    /usr/bin/python3 -I \
        "${helper}" \
        --restore-backup-tree \
        "${BACKUP_ARCHIVE_INVENTORY}" /var/backups/betboy
}

verify_backup_service_migration() {
    local archive
    local exec_status
    local result

    verify_backup_principal
    verify_backup_home
    systemctl start betboy-backup.service
    result=$(systemctl show betboy-backup.service -p Result --value)
    exec_status=$(systemctl show betboy-backup.service -p ExecMainStatus --value)
    [[ "${result}" == success && "${exec_status}" == 0 ]] \
        || die "Hardened backup service did not complete successfully."
    [[ "$(systemctl is-active betboy-backup.service || true)" == inactive ]] \
        || die "Backup oneshot did not return to inactive state."

    archive=$(
        /usr/bin/python3 -I \
            "$(trusted_file scripts/backup_runtime_databases.py)" \
            --verify-backup-tree-update \
            "${BACKUP_ARCHIVE_INVENTORY}" /var/backups/betboy
    )
    BACKUP_PROBE_ARCHIVE="${archive}"
    [[ -f "${archive}" && ! -L "${archive}" \
        && "$(stat -c '%U:%G' "${archive}")" \
            == betboy-backup:betboy-backup \
        && "$(stat -c '%a' "${archive}")" == 600 \
        && "$(stat -c '%h' "${archive}")" == 1 ]] \
        || die "Backup service archive failed owner, mode or link policy."
    capture_backup_service_verifier "${STAGE_DIR}/backup-service-verification.log" "${archive}"
    runuser -u betboy -- /usr/bin/test ! -r "${archive}" \
        || die "Application account can read the protected backup archive."
    runuser -u betboy -- /usr/bin/test ! -w "${archive}" \
        || die "Application account can write the protected backup archive."
    runuser -u betboy -- /usr/bin/test ! -w /var/backups/betboy \
        || die "Application account can write the protected backup directory."
    runuser -u betboy-backup -- \
        /usr/bin/test ! -r /etc/betboy/betboy.env \
        || die "Backup account can read the runtime environment secrets."
}

capture_backup_service_verifier() {
    local output="$1" archive="$2" output_size line
    local -a codes
    [[ ! -e "${output}" && ! -L "${output}" ]] || die "Backup verification output already exists."
    # The backup principal cannot read the app-group private context tree.
    # Supply only this fixed stdlib launcher over stdin and retain its status.
    if verification_launcher_source | runuser -u betboy-backup -- \
        /usr/bin/env -i PATH=/usr/bin:/bin LANG=C.UTF-8 TMPDIR=/var/tmp \
        OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 \
        NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 \
        /usr/bin/timeout --signal=TERM --kill-after=10s 600s \
        /usr/bin/python3 -I -B - backup-service "${archive}" 2>&1 \
        | /usr/bin/timeout --signal=TERM --kill-after=10s 610s /usr/bin/head -c 1048577 >"${output}"; then
        codes=("${PIPESTATUS[@]}")
    else
        codes=("${PIPESTATUS[@]}")
    fi
    [[ "${#codes[@]}" == 3 && "${codes[0]}" == 0 && "${codes[2]}" == 0 ]] \
        || die "Backup verifier launcher or output capture failed."
    output_size=$(stat -c '%s' "${output}") || die "Backup verifier output size unavailable."
    [[ "${output_size}" =~ ^[0-9]+$ && "${output_size}" -le 1048576 ]] \
        || die "VerificationResourceError: backup service output budget."
    case "${codes[1]}" in
        124|137|152|153) die "VerificationResourceError: backup service child limit." ;;
    esac
    while IFS= read -r line || [[ -n "${line}" ]]; do
        line=${line%$'\r'}
        case "${line}" in MemoryError|MemoryError:*|ContextResourceError|ContextResourceError:*)
            die "VerificationResourceError: backup service memory or capacity limit." ;; esac
    done <"${output}"
    [[ "${codes[1]}" == 0 ]] || die "Protected backup archive verification failed."
}

enumerate_backup_sources() {
    # One locale-independent discovery contract for byte admission and DAC.
    # Do not substitute find -iname for Python's Unicode suffix.casefold().
    /usr/bin/python3 -I -B - "${APP_DIR}" "$1" <<'PY'
import os
from pathlib import Path
import stat
import sys

root, mode = Path(sys.argv[1]), sys.argv[2]
if mode not in {"bytes", "paths"}:
    raise SystemExit("Unknown backup source enumeration mode")
if root.is_symlink() or root.absolute() != root.resolve(strict=True):
    raise SystemExit("Unsafe backup source root")
excluded = {".codex_test_venv", ".git", ".pytest_cache", ".pytest_tmp"} if mode == "paths" else set()

def fail_walk(error):
    raise SystemExit("Cannot traverse complete backup source inventory") from error

def database_or_companion(name):
    folded = name.casefold()
    for companion in ("-wal", "-shm", "-journal"):
        if folded.endswith(companion):
            folded = folded[:-len(companion)]
            break
    return Path(folded).suffix in {".db", ".sqlite", ".sqlite3"}

total = 0
for parent, directories, names in os.walk(root, topdown=True, followlinks=False, onerror=fail_walk):
    current = Path(parent)
    kept = []
    for name in directories:
        if name in excluded:
            continue
        if not stat.S_ISDIR((current / name).lstat().st_mode):
            raise SystemExit("Unsafe backup source directory")
        kept.append(name)
    directories[:] = kept
    for name in names:
        if not database_or_companion(name):
            continue
        path = current / name
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise SystemExit("Unsafe backup source file")
        total += info.st_size
        if mode == "paths":
            sys.stdout.buffer.write(os.fsencode(path.as_posix()) + b"\0")
if mode == "bytes":
    print((total + 1023) // 1024)
PY
}

prepare_backup_storage_and_sources() {
    local database
    local owner
    local parent
    local unsafe_path
    local inventory="${STAGE_DIR}/backup-source-preparation.paths"

    [[ -d /var/backups && ! -L /var/backups ]] \
        || die "/var/backups must be a real directory."
    [[ ! -L /var/backups/betboy ]] \
        || die "Backup destination must not be a symlink."
    install -d -m 0700 -o betboy-backup -g betboy-backup \
        /var/backups/betboy

    unsafe_path=$(find -P "${APP_DIR}" \
        \( -path "${APP_DIR}/.git" \
           -o -path "${APP_DIR}/.codex_test_venv" \
           -o -path "${APP_DIR}/.pytest_cache" \
           -o -path "${APP_DIR}/.pytest_tmp" \) -prune -o \
        -type l -print -quit)
    [[ -z "${unsafe_path}" ]] \
        || die "Backup source path must not contain a symlink: ${unsafe_path}"

    # A process substitution loses the producer status. Admit the complete
    # root-private path list before applying any source metadata change.
    ( set -o noclobber
        enumerate_backup_sources paths >"${inventory}"
    ) || die "Cannot traverse complete backup source metadata inventory."
    while IFS= read -r -d '' database; do
        [[ "$(stat -c '%h' "${database}")" == 1 ]] \
            || die "Runtime database has multiple hard links: ${database}"
        owner=$(stat -c '%U' "${database}")
        [[ "${owner}" == betboy ]] \
            || die "Runtime database is not owned by betboy: ${database}"
        chgrp betboy "${database}"
        chmod u=rw,g=r,o= "${database}"
        parent=$(dirname "${database}")
        while [[ "${parent}" == "${APP_DIR}" \
            || "${parent}" == "${APP_DIR}/"* ]]; do
            chgrp betboy "${parent}"
            chmod u=rwx,g=rx,o= "${parent}"
            [[ "${parent}" == "${APP_DIR}" ]] && break
            parent=$(dirname "${parent}")
        done
    done <"${inventory}"
}

verify_backup_source_dac() {
    local database
    local parent
    local inventory="${STAGE_DIR}/backup-source-dac.paths"
    local -a backup_identity=(
        runuser -u betboy-backup -g betboy-backup -G betboy --
    )

    ( set -o noclobber
        enumerate_backup_sources paths >"${inventory}"
    ) || die "Cannot traverse complete backup source DAC inventory."
    while IFS= read -r -d '' database; do
        "${backup_identity[@]}" /usr/bin/test ! -w "${database}" \
            || die "Backup service identity can write live SQLite state: ${database}"
        parent=$(dirname "${database}")
        while [[ "${parent}" == "${APP_DIR}" \
            || "${parent}" == "${APP_DIR}/"* ]]; do
            "${backup_identity[@]}" /usr/bin/test ! -w "${parent}" \
                || die "Backup service identity can write a live parent: ${parent}"
            [[ "${parent}" == "${APP_DIR}" ]] && break
            parent=$(dirname "${parent}")
        done
    done <"${inventory}"
    "${backup_identity[@]}" /usr/bin/test ! -w "${LEDGER_HMAC_KEY}" \
        || die "Backup service identity can write the ledger integrity key."
    if [[ -e "${LEDGER_MIGRATION_MARKER}" ]]; then
        "${backup_identity[@]}" /usr/bin/test \
            ! -w "${LEDGER_MIGRATION_MARKER}" \
            || die "Backup service identity can write the migration marker."
    fi
    "${backup_identity[@]}" /usr/bin/test ! -w /etc/betboy/betboy.env \
        || die "Backup service identity can write runtime environment secrets."
    "${backup_identity[@]}" /usr/bin/test -w /var/backups/betboy \
        || die "Backup service identity cannot write the backup destination."
}

write_trusted_caddy_config() {
    local destination="$1"
    cat >"${destination}" <<EOF
${PUBLIC_HOST} {
    encode zstd gzip

    header {
        Strict-Transport-Security "max-age=31536000; includeSubDomains"
        Content-Security-Policy "frame-ancestors 'self'"
        X-Content-Type-Options "nosniff"
        X-Frame-Options "SAMEORIGIN"
        Referrer-Policy "strict-origin-when-cross-origin"
        -Server
    }

    reverse_proxy 127.0.0.1:8501
}
EOF
}

verify_public_proxy() {
    local body="${STAGE_DIR}/public-health-body"
    local headers="${STAGE_DIR}/public-health-headers"

    curl --fail --silent --show-error \
        --retry 12 --retry-all-errors --retry-delay 2 \
        --connect-timeout 3 --max-time 8 \
        --resolve "${PUBLIC_HOST}:443:127.0.0.1" \
        --dump-header "${headers}" --output "${body}" \
        "https://${PUBLIC_HOST}/_stcore/health"
    grep -qx 'ok' "${body}" \
        || die "Public TLS health response is not exact."
    grep -Eiq \
        "^content-security-policy:[[:space:]]*frame-ancestors 'self'[[:space:]]*$" \
        "${headers}" \
        || die "Public TLS response lacks the exact frame-ancestors policy."
    grep -Eiq \
        '^x-frame-options:[[:space:]]*SAMEORIGIN[[:space:]]*$' \
        "${headers}" \
        || die "Public TLS response lacks SAMEORIGIN frame protection."
}

snapshot_root_files() {
    local backup_parent_mode
    local timer
    ROLLBACK_ROOT="${STAGE_DIR}/root-rollback"
    install -d -m 0700 -o root -g root "${ROLLBACK_ROOT}"
    install -d -m 0700 -o root -g root "${ROLLBACK_ROOT}/systemd"
    verify_root_owned_file "${TRUSTED_UPDATER}"
    verify_root_owned_file "${TRUSTED_BOOTSTRAP}"
    cp -a "${TRUSTED_UPDATER}" "${ROLLBACK_ROOT}/betboy-update"
    cp -a "${TRUSTED_BOOTSTRAP}" "${ROLLBACK_ROOT}/betboy-bootstrap"
    if [[ -e "${TRUSTED_BACKUP_HELPER}" ]]; then
        verify_root_owned_file "${TRUSTED_BACKUP_HELPER}"
        cp -a "${TRUSTED_BACKUP_HELPER}" "${ROLLBACK_ROOT}/backup-helper"
        BACKUP_HELPER_WAS_PRESENT=1
    fi
    if [[ -e "${TRUSTED_BACKUP_STAGE_HELPER}" ]]; then
        verify_root_owned_file "${TRUSTED_BACKUP_STAGE_HELPER}"
        cp -a "${TRUSTED_BACKUP_STAGE_HELPER}" \
            "${ROLLBACK_ROOT}/backup-stage-helper"
        BACKUP_STAGE_HELPER_WAS_PRESENT=1
    fi
    if [[ -e "${TRUSTED_MIGRATION_MARKER_HELPER}" ]]; then
        verify_root_owned_file "${TRUSTED_MIGRATION_MARKER_HELPER}"
        cp -a "${TRUSTED_MIGRATION_MARKER_HELPER}" \
            "${ROLLBACK_ROOT}/migration-marker-helper"
        MIGRATION_MARKER_HELPER_WAS_PRESENT=1
    fi
    verify_root_owned_file /etc/caddy/Caddyfile
    systemctl is-active --quiet caddy \
        || die "Caddy must be active before an in-place update."
    caddy validate --config /etc/caddy/Caddyfile
    cp -a /etc/caddy/Caddyfile "${ROLLBACK_ROOT}/Caddyfile"
    CADDY_UID=$(stat -c '%u' /etc/caddy/Caddyfile)
    CADDY_GID=$(stat -c '%g' /etc/caddy/Caddyfile)
    CADDY_MODE=$(stat -c '%a' /etc/caddy/Caddyfile)
    [[ -d /var/backups && ! -L /var/backups \
        && "$(stat -c '%u' /var/backups)" == 0 ]] \
        || die "Backup parent must be a real root-owned directory."
    backup_parent_mode=$(stat -c '%a' /var/backups)
    (( (8#${backup_parent_mode} & 022) == 0 )) \
        || die "Backup parent is writable by a non-root account."
    [[ -d /var/backups/betboy && ! -L /var/backups/betboy ]] \
        || die "Existing backup destination is not a real directory."
    [[ "$(stat -c '%d' /var/backups/betboy)" \
        == "$(stat -c '%d' /var/backups)" ]] \
        || die "Backup destination must share its parent filesystem."
    ! mountpoint -q /var/backups/betboy \
        || die "Backup destination must not be a separate mountpoint."
    BACKUP_DIR_WAS_PRESENT=1
    BACKUP_DIR_UID=$(stat -c '%u' /var/backups/betboy)
    BACKUP_DIR_GID=$(stat -c '%g' /var/backups/betboy)
    BACKUP_DIR_MODE=$(stat -c '%a' /var/backups/betboy)
    snapshot_backup_principal_state
    verify_installed_previous_unit betboy-app.service
    cp -a /etc/systemd/system/betboy-app.service "${ROLLBACK_ROOT}/systemd/"
    for timer in "${BETBOY_TIMERS[@]}"; do
        verify_installed_previous_unit "${timer}"
        verify_installed_previous_unit "${timer%.timer}.service"
        cp -a "/etc/systemd/system/${timer}" "${ROLLBACK_ROOT}/systemd/"
        cp -a "/etc/systemd/system/${timer%.timer}.service" \
            "${ROLLBACK_ROOT}/systemd/"
    done
}

install_trusted_root_files() {
    local timer
    local caddy_candidate="${STAGE_DIR}/Caddyfile"
    install -d -m 0755 -o root -g root /usr/local/libexec
    install_root_file_atomic \
        "$(trusted_file deploy/update_server.sh)" "${TRUSTED_UPDATER}" \
        0755 root root
    install_root_file_atomic \
        "$(trusted_file deploy/bootstrap_server.sh)" "${TRUSTED_BOOTSTRAP}" \
        0755 root root
    install_root_file_atomic \
        "$(trusted_file scripts/backup_runtime_databases.py)" \
        "${TRUSTED_BACKUP_HELPER}" 0755 root root
    install_root_file_atomic \
        "$(trusted_file scripts/stage_runtime_databases.py)" \
        "${TRUSTED_BACKUP_STAGE_HELPER}" 0755 root root
    install_root_file_atomic \
        "$(trusted_file scripts/manage_challenge_migration_marker.py)" \
        "${TRUSTED_MIGRATION_MARKER_HELPER}" 0755 root root
    install_root_file_atomic \
        "$(trusted_file scripts/betboy_alert.py)" \
        "${TRUSTED_ALERT_HELPER}" 0755 root root
    install_root_file_atomic \
        "$(trusted_file deploy/systemd/templates/betboy-alert@.service)" \
        /etc/systemd/system/betboy-alert@.service 0644 root root
    install_root_file_atomic \
        "$(trusted_file deploy/systemd/betboy-app.service)" \
        /etc/systemd/system/betboy-app.service 0644 root root
    for timer in "${BETBOY_TIMERS[@]}"; do
        install_root_file_atomic \
            "$(trusted_file deploy/systemd/${timer})" \
            "/etc/systemd/system/${timer}" 0644 root root
        install_root_file_atomic \
            "$(trusted_file deploy/systemd/${timer%.timer}.service)" \
            "/etc/systemd/system/${timer%.timer}.service" 0644 root root
    done
    write_trusted_caddy_config "${caddy_candidate}"
    chown root:root "${caddy_candidate}"
    chmod 0600 "${caddy_candidate}"
    caddy validate --config "${caddy_candidate}"
    install_root_file_atomic \
        "${caddy_candidate}" /etc/caddy/Caddyfile 0644 root root
    caddy reload --config /etc/caddy/Caddyfile
    systemctl daemon-reload
    verify_installed_unit betboy-app.service
    for timer in "${BETBOY_TIMERS[@]}"; do
        verify_installed_unit "${timer}"
        verify_installed_unit "${timer%.timer}.service"
    done
}

restore_root_files() {
    local unit
    install_root_file_atomic \
        "${ROLLBACK_ROOT}/betboy-update" "${TRUSTED_UPDATER}" \
        0755 root root || return 1
    install_root_file_atomic \
        "${ROLLBACK_ROOT}/betboy-bootstrap" "${TRUSTED_BOOTSTRAP}" \
        0755 root root || return 1
    for unit in "${ROLLBACK_ROOT}"/systemd/*; do
        install_root_file_atomic \
            "${unit}" "/etc/systemd/system/${unit##*/}" \
            0644 root root || return 1
    done
    if [[ "${BACKUP_HELPER_WAS_PRESENT}" == 1 ]]; then
        install_root_file_atomic \
            "${ROLLBACK_ROOT}/backup-helper" "${TRUSTED_BACKUP_HELPER}" \
            0755 root root || return 1
    else
        rm -f -- "${TRUSTED_BACKUP_HELPER}" || return 1
    fi
    if [[ "${BACKUP_STAGE_HELPER_WAS_PRESENT}" == 1 ]]; then
        install_root_file_atomic \
            "${ROLLBACK_ROOT}/backup-stage-helper" \
            "${TRUSTED_BACKUP_STAGE_HELPER}" 0755 root root || return 1
    else
        rm -f -- "${TRUSTED_BACKUP_STAGE_HELPER}" || return 1
    fi
    if [[ "${MIGRATION_MARKER_HELPER_WAS_PRESENT}" == 1 ]]; then
        install_root_file_atomic \
            "${ROLLBACK_ROOT}/migration-marker-helper" \
            "${TRUSTED_MIGRATION_MARKER_HELPER}" 0755 root root || return 1
    else
        rm -f -- "${TRUSTED_MIGRATION_MARKER_HELPER}" || return 1
    fi
    install_root_file_atomic \
        "${ROLLBACK_ROOT}/Caddyfile" /etc/caddy/Caddyfile \
        "${CADDY_MODE}" root root || return 1
    caddy validate --config /etc/caddy/Caddyfile || return 1
    caddy reload --config /etc/caddy/Caddyfile || return 1
    restore_backup_archives || return 1
    apply_backup_source_metadata restore || return 1
    if [[ "${BACKUP_DIR_WAS_PRESENT}" == 1 ]]; then
        chown "${BACKUP_DIR_UID}:${BACKUP_DIR_GID}" /var/backups/betboy \
            || return 1
        chmod "${BACKUP_DIR_MODE}" /var/backups/betboy || return 1
    fi
    restore_backup_principal_state || return 1
    systemctl daemon-reload || return 1
}

verify_restored_root_files() {
    local timer
    local expected
    cmp -s "${ROLLBACK_ROOT}/betboy-update" "${TRUSTED_UPDATER}" || return 1
    cmp -s "${ROLLBACK_ROOT}/betboy-bootstrap" "${TRUSTED_BOOTSTRAP}" || return 1
    cmp -s "${ROLLBACK_ROOT}/systemd/betboy-app.service" \
        /etc/systemd/system/betboy-app.service || return 1
    expected=$(sha256sum -- "${ROLLBACK_ROOT}/systemd/betboy-app.service" \
        | awk '{print $1}') || return 1
    check_installed_unit betboy-app.service "${expected}" || return 1
    if [[ "${BACKUP_HELPER_WAS_PRESENT}" == 1 ]]; then
        cmp -s "${ROLLBACK_ROOT}/backup-helper" "${TRUSTED_BACKUP_HELPER}" \
            || return 1
    elif [[ -e "${TRUSTED_BACKUP_HELPER}" ]]; then
        return 1
    fi
    if [[ "${BACKUP_STAGE_HELPER_WAS_PRESENT}" == 1 ]]; then
        cmp -s "${ROLLBACK_ROOT}/backup-stage-helper" \
            "${TRUSTED_BACKUP_STAGE_HELPER}" || return 1
    elif [[ -e "${TRUSTED_BACKUP_STAGE_HELPER}" ]]; then
        return 1
    fi
    if [[ "${MIGRATION_MARKER_HELPER_WAS_PRESENT}" == 1 ]]; then
        cmp -s "${ROLLBACK_ROOT}/migration-marker-helper" \
            "${TRUSTED_MIGRATION_MARKER_HELPER}" || return 1
    elif [[ -e "${TRUSTED_MIGRATION_MARKER_HELPER}" ]]; then
        return 1
    fi
    cmp -s "${ROLLBACK_ROOT}/Caddyfile" /etc/caddy/Caddyfile || return 1
    [[ "$(stat -c '%u' /etc/caddy/Caddyfile)" == "${CADDY_UID}" \
        && "$(stat -c '%g' /etc/caddy/Caddyfile)" == "${CADDY_GID}" \
        && "$(stat -c '%a' /etc/caddy/Caddyfile)" == "${CADDY_MODE}" ]] \
        || return 1
    [[ "$(stat -c '%u' /var/backups/betboy)" == "${BACKUP_DIR_UID}" \
        && "$(stat -c '%g' /var/backups/betboy)" == "${BACKUP_DIR_GID}" \
        && "$(stat -c '%a' /var/backups/betboy)" == "${BACKUP_DIR_MODE}" ]] \
        || return 1
    apply_backup_source_metadata verify || return 1
    verify_restored_backup_principal_state || return 1
    if [[ -n "${BACKUP_PROBE_ARCHIVE}" \
        && ( -e "${BACKUP_PROBE_ARCHIVE}" \
             || -L "${BACKUP_PROBE_ARCHIVE}" ) ]]; then
        return 1
    fi
    for timer in "${BETBOY_TIMERS[@]}"; do
        cmp -s "${ROLLBACK_ROOT}/systemd/${timer}" \
            "/etc/systemd/system/${timer}" || return 1
        cmp -s "${ROLLBACK_ROOT}/systemd/${timer%.timer}.service" \
            "/etc/systemd/system/${timer%.timer}.service" || return 1
        expected=$(sha256sum -- "${ROLLBACK_ROOT}/systemd/${timer}" \
            | awk '{print $1}') || return 1
        check_installed_unit "${timer}" "${expected}" || return 1
        expected=$(sha256sum -- \
            "${ROLLBACK_ROOT}/systemd/${timer%.timer}.service" \
            | awk '{print $1}') || return 1
        check_installed_unit "${timer%.timer}.service" "${expected}" \
            || return 1
    done
}

stop_all_runtime_units() {
    local failed=0
    local unit
    systemctl stop "${BETBOY_TIMERS[@]}" || failed=1
    systemctl stop "${BETBOY_WORKERS[@]}" || failed=1
    systemctl stop betboy-app.service || failed=1
    for unit in betboy-app.service "${BETBOY_TIMERS[@]}" "${BETBOY_WORKERS[@]}"; do
        if systemctl is-active --quiet "${unit}"; then
            failed=1
            log "Recovery could not stop ${unit}."
        fi
    done
    if ! check_no_betboy_processes; then
        failed=1
        log "Unexpected betboy-owned process remains outside stopped units."
    fi
    return "${failed}"
}

restore_unit_state() {
    local expected
    local state
    local timer
    local failed=0

    # Configure enablement while everything is still stopped.
    if [[ "${APP_WAS_ENABLED}" == 1 ]]; then
        systemctl enable betboy-app.service >/dev/null 2>&1 || failed=1
    else
        systemctl disable betboy-app.service >/dev/null 2>&1 || failed=1
    fi
    systemctl stop betboy-app.service || failed=1
    for timer in "${BETBOY_TIMERS[@]}"; do
        if [[ "${TIMER_WAS_ENABLED[${timer}]:-0}" == 1 ]]; then
            systemctl enable "${timer}" >/dev/null 2>&1 || failed=1
        else
            systemctl disable "${timer}" >/dev/null 2>&1 || failed=1
        fi
        systemctl stop "${timer}" || failed=1
    done
    /usr/bin/python3 -I - <<'PY'
import os

os.sync()
PY
    [[ "${failed}" == 0 ]] || return 1

    if [[ "${APP_WAS_ACTIVE}" == 1 ]]; then
        systemctl start betboy-app.service || return 1
        curl --fail --silent --show-error \
            --retry 12 --retry-all-errors --retry-delay 2 \
            --connect-timeout 3 --max-time 5 \
            "${HEALTH_URL}" | grep -qx 'ok' || return 1
    else
        systemctl stop betboy-app.service || return 1
    fi
    state=$(systemctl is-enabled betboy-app.service 2>/dev/null || true)
    expected=disabled
    [[ "${APP_WAS_ENABLED}" == 1 ]] && expected=enabled
    [[ "${state}" == "${expected}" ]] || return 1
    for timer in "${BETBOY_TIMERS[@]}"; do
        if [[ "${TIMER_WAS_ACTIVE[${timer}]:-0}" == 1 ]]; then
            systemctl start "${timer}" || return 1
        else
            systemctl stop "${timer}" || return 1
        fi
    done
    state=$(systemctl is-active betboy-app.service 2>/dev/null || true)
    expected=inactive
    [[ "${APP_WAS_ACTIVE}" == 1 ]] && expected=active
    [[ "${state}" == "${expected}" ]] || return 1
    for timer in "${BETBOY_TIMERS[@]}"; do
        state=$(systemctl is-enabled "${timer}" 2>/dev/null || true)
        expected=disabled
        [[ "${TIMER_WAS_ENABLED[${timer}]:-0}" == 1 ]] && expected=enabled
        [[ "${state}" == "${expected}" ]] || return 1
        state=$(systemctl is-active "${timer}" 2>/dev/null || true)
        expected=inactive
        [[ "${TIMER_WAS_ACTIVE[${timer}]:-0}" == 1 ]] && expected=active
        [[ "${state}" == "${expected}" ]] || return 1
    done
}

durable_migration_requires_fail_closed() {
    local helper_info
    local marker_state

    [[ -e "${LEDGER_MIGRATION_MARKER}" \
        || -L "${LEDGER_MIGRATION_MARKER}" ]] || return 1
    [[ -f "${TRUSTED_MIGRATION_MARKER_HELPER}" \
        && ! -L "${TRUSTED_MIGRATION_MARKER_HELPER}" ]] || return 0
    helper_info=$(stat -c '%U:%a' "${TRUSTED_MIGRATION_MARKER_HELPER}" 2>/dev/null) \
        || return 0
    [[ "${helper_info%%:*}" == root \
        && $((8#${helper_info#*:} & 022)) == 0 ]] || return 0
    marker_state=$(
        /usr/bin/python3 -I "${TRUSTED_MIGRATION_MARKER_HELPER}" \
            --marker "${LEDGER_MIGRATION_MARKER}" \
            --application-root "${APP_DIR}" status 2>/dev/null
    ) || return 0
    [[ "${marker_state}" == *'"status":"in_progress"'* ]] && return 0
    [[ "${marker_state}" == *'"status":"complete"'* ]] && return 1
    return 0
}

recover_update() {
    local status="$1"
    local current_head=""
    local fail_closed_required=0
    local recovery_ok=1

    if [[ "${status}" == 0 && "${UPDATE_COMPLETE}" == 1 ]]; then
        safe_remove_stage
        return
    fi
    if [[ "${UPDATE_STARTED}" != 1 ]]; then
        safe_remove_stage
        log "Preflight failed; app and timers were not stopped."
        return
    fi

    trap - EXIT
    set +e
    [[ "${status}" != 0 ]] || status=1
    if [[ "${DATABASE_MIGRATION_STARTED}" == 1 \
        || "${NEW_APP_STARTED}" == 1 ]] \
        || durable_migration_requires_fail_closed; then
        fail_closed_required=1
    fi
    log "Update failed; forcing every app, timer and worker unit down."
    stop_all_runtime_units || recovery_ok=0
    if [[ "${fail_closed_required}" == 1 ]]; then
        persist_runtime_autostart_disabled || recovery_ok=0
        log "FAIL-CLOSED: the target migration/app may have touched databases."
        if [[ "${recovery_ok}" == 1 ]]; then
            log "All runtime units are stopped and durably disabled."
        else
            log "At least one runtime unit could not be confirmed stopped and disabled."
        fi
        log "Inspect/restore ${FRESH_BACKUP:-no-backup-created} before recovery."
        log "Preserved recovery staging: ${STAGE_DIR}"
    else
        current_head=$(git_betboy rev-parse HEAD 2>/dev/null) || recovery_ok=0
        if [[ "${recovery_ok}" == 1 ]]; then
            apply_trusted_payload "${PREVIOUS_MANIFEST}" "${PREVIOUS_PAYLOAD}" \
                || recovery_ok=0
        fi
        if [[ "${recovery_ok}" == 1 && "${current_head}" == "${TARGET_HEAD}" ]]; then
            git_betboy update-ref refs/heads/main \
                "${PREVIOUS_HEAD}" "${TARGET_HEAD}" || recovery_ok=0
        elif [[ "${recovery_ok}" == 1 && "${current_head}" != "${PREVIOUS_HEAD}" ]]; then
            recovery_ok=0
        fi
        if [[ "${recovery_ok}" == 1 ]]; then
            git_betboy read-tree "${PREVIOUS_HEAD}" || recovery_ok=0
        fi
        if [[ "${recovery_ok}" == 1 ]]; then
            [[ "$(git_betboy rev-parse HEAD 2>/dev/null)" == "${PREVIOUS_HEAD}" ]] \
                || recovery_ok=0
            verify_clean_worktree "${PREVIOUS_HEAD}" || recovery_ok=0
            verify_app_bytes "${PREVIOUS_MANIFEST}" || recovery_ok=0
        fi
        if [[ "${recovery_ok}" == 1 && -n "${ROLLBACK_ROOT}" \
            && -d "${ROLLBACK_ROOT}" ]]; then
            restore_root_files || recovery_ok=0
            verify_restored_root_files || recovery_ok=0
        else
            recovery_ok=0
        fi
        if [[ "${recovery_ok}" == 1 ]]; then
            restore_unit_state || recovery_ok=0
        fi
        if [[ "${recovery_ok}" == 1 ]]; then
            log "Previous code, root files and remembered unit state restored."
            safe_remove_stage
        else
            stop_all_runtime_units
            persist_runtime_autostart_disabled
            log "FAIL-CLOSED: rollback verification failed; all runtime units remain stopped."
            log "Preserved recovery staging: ${STAGE_DIR}"
            log "Recovery backup: ${FRESH_BACKUP:-not-created}"
        fi
    fi
    exit "${status}"
}

trap 'recover_update "$?"' EXIT

wait_for_workers() {
    local deadline=$((SECONDS + WORKER_WAIT_SECONDS))
    local worker
    local running

    while true; do
        running=0
        for worker in "${BETBOY_WORKERS[@]}"; do
            if systemctl is-active --quiet "${worker}"; then
                running=1
                log "A worker won the preflight race; waiting for ${worker}."
            fi
        done
        [[ "${running}" == 0 ]] && return 0
        (( SECONDS < deadline )) || return 1
        sleep 2
    done
}

prepare_challenge_migration_boundary() {
    local marker_previous
    local marker_state
    local marker_status
    local marker_target

    install -d -m 0755 -o root -g root /usr/local/libexec
    install_root_file_atomic \
        "$(trusted_file scripts/manage_challenge_migration_marker.py)" \
        "${TRUSTED_MIGRATION_MARKER_HELPER}" 0755 root root
    verify_root_owned_file "${TRUSTED_MIGRATION_MARKER_HELPER}"
    marker_state=$(
        /usr/bin/python3 -I "${TRUSTED_MIGRATION_MARKER_HELPER}" \
            --marker "${LEDGER_MIGRATION_MARKER}" \
            --application-root "${APP_DIR}" \
            --group betboy \
            prepare \
            --previous-head "${PREVIOUS_HEAD}" \
            --previous-writer-blob "${PREVIOUS_CHALLENGE_WRITER_BLOB}" \
            --target-head "${TARGET_HEAD}"
    )
    read -r marker_previous marker_status marker_target \
        < <(parse_marker_state "${marker_state}") \
        || die "Prepared migration marker status cannot be parsed safely."
    if [[ "${marker_status}" == in_progress ]]; then
        [[ "${marker_target}" == "${TARGET_HEAD}" ]] \
            || die "Prepared migration marker targets another rollout."
        [[ "${PREVIOUS_HEAD}" == "${marker_previous}" \
            || "${PREVIOUS_HEAD}" == "${marker_target}" ]] \
            || die "Prepared migration marker does not match the deployed checkout."
        MIGRATION_MARKER_PREVIOUS_HEAD="${marker_previous}"
        MIGRATION_MARKER_STATUS="${marker_status}"
        DATABASE_MIGRATION_STARTED=1
        log "Durable fail-closed migration boundary published for ${marker_target:0:12}."
    elif [[ "${marker_status}" == complete ]]; then
        MIGRATION_MARKER_PREVIOUS_HEAD="${marker_previous}"
        MIGRATION_MARKER_STATUS="${marker_status}"
        log "Existing completed migration boundary verified."
    else
        die "Prepared migration marker returned an unexpected state."
    fi
}

migrate_challenge_integrity_offline() {
    local helper
    local marker_state
    local _marker_previous
    local _marker_status
    local _marker_target
    local receipt="${STAGE_DIR}/challenge-ledger-migration-receipt.json"

    # ChallengeLedger construction and verify-only reconciliation are allowed to
    # persist authenticated state. From this point an automatic code rollback is
    # therefore never safe, even when the durable marker was already complete.
    DATABASE_MIGRATION_STARTED=1
    [[ -x "${VENV_DIR}/bin/python" ]] \
        || die "Application Python is unavailable for offline ledger migration."
    helper=$(target_payload_file scripts/migrate_challenge_ledgers.py)
    verify_root_owned_file "${TRUSTED_MIGRATION_MARKER_HELPER}"
    [[ ! -e "${receipt}" && ! -L "${receipt}" ]] \
        || die "Challenge migration receipt path already exists."

    if [[ "${MIGRATION_MARKER_STATUS}" == in_progress ]]; then
        log "Migrating legacy v0 challenge ledgers under the root policy marker."
        as_betboy env PYTHONNOUSERSITE=1 PYTHONPATH= \
            "${VENV_DIR}/bin/python" -I "${helper}" \
            --root "${APP_DIR}" \
            --integrity-key "${LEDGER_HMAC_KEY}" \
            --offline-confirmed \
            --migration-policy-file "${LEDGER_MIGRATION_MARKER}" \
            >"${receipt}"
        /usr/bin/python3 -I "${TRUSTED_MIGRATION_MARKER_HELPER}" \
            --marker "${LEDGER_MIGRATION_MARKER}" \
            --application-root "${APP_DIR}" \
            --group betboy \
            complete \
            --target-head "${TARGET_HEAD}" \
            --receipt "${receipt}" >/dev/null
    elif [[ "${MIGRATION_MARKER_STATUS}" == complete ]]; then
        log "Migration marker is complete; verifying current HMAC ledgers only."
        as_betboy env PYTHONNOUSERSITE=1 PYTHONPATH= \
            "${VENV_DIR}/bin/python" -I "${helper}" \
            --root "${APP_DIR}" \
            --integrity-key "${LEDGER_HMAC_KEY}" \
            --offline-confirmed \
            --verify-only >"${receipt}"
    else
        die "Challenge migration marker returned an unexpected state."
    fi
    marker_state=$(
        /usr/bin/python3 -I "${TRUSTED_MIGRATION_MARKER_HELPER}" \
            --marker "${LEDGER_MIGRATION_MARKER}" \
            --application-root "${APP_DIR}" status
    )
    read -r _marker_previous _marker_status _marker_target \
        < <(parse_marker_state "${marker_state}") \
        || die "Completed migration marker status cannot be parsed safely."
    [[ "${_marker_status}" == complete ]] \
        || die "Challenge migration marker was not completed."
    MIGRATION_MARKER_STATUS=complete
}

verify_runtime() {
    local state
    local timer
    local worker
    systemctl is-active --quiet betboy-app.service
    state=$(systemctl is-enabled betboy-app.service 2>/dev/null || true)
    [[ "${state}" == enabled ]]
    for timer in "${BETBOY_TIMERS[@]}"; do
        systemctl is-active --quiet "${timer}"
        state=$(systemctl is-enabled "${timer}" 2>/dev/null || true)
        [[ "${state}" == enabled ]]
    done
    for worker in "${BETBOY_WORKERS[@]}"; do
        state=$(systemctl is-enabled "${worker}" 2>/dev/null || true)
        [[ "${state}" == static ]]
    done
    curl --fail --silent --show-error \
        --retry 12 --retry-all-errors --retry-delay 2 \
        --connect-timeout 3 --max-time 5 \
        "${HEALTH_URL}" | grep -qx 'ok'
    verify_public_proxy
}

check_capacity_space() {
    /usr/bin/python3 -I -B - "$1" "$2" <<'PY'
import os
import stat
import sys

backup, databases = (int(value) * 1024 for value in sys.argv[1:])
if min(backup, databases) < 0:
    raise SystemExit("invalid capacity inventory")
# Capture enforces this same bound on total snapshots and archive file size.
# Peak temporary use: one producer archive + its snapshot; after verification
# the duplicate producer archive is removed before the next capture begins.
# Recovery keeps two published archives; context keeps two sealed snapshots.
# Existing backup metadata/rollback copies and fixed margins are additional.
maximum = databases + 64 * 1024 * 1024
recovery = "/var/backups/betboy-update"
if not os.path.lexists(recovery):
    recovery = "/var/backups"
recovery_info = os.stat(recovery, follow_symlinks=False)
if not stat.S_ISDIR(recovery_info.st_mode) or recovery_info.st_uid != 0 or recovery_info.st_mode & 0o022:
    raise SystemExit("unsafe recovery capacity path")
requests = (("/var/tmp", backup + maximum * 2 + 512 * 1024 * 1024),
            (recovery, backup + maximum * 2 + 512 * 1024 * 1024),
            ("/var/lib", min(maximum, 4 * 1024 * 1024 * 1024) * 2 + 256 * 1024 * 1024))
devices = {}
for path, required in requests:
    device = os.stat(path, follow_symlinks=False).st_dev
    free = os.statvfs(path).f_bavail * os.statvfs(path).f_frsize
    previous, available = devices.get(device, (0, free))
    devices[device] = (previous + required, min(available, free))
if any(required > free for required, free in devices.values()):
    raise SystemExit("VerificationResourceError: insufficient combined snapshot/restore/seal disk capacity")
PY
}

preflight() {
    local required_command
    local worker
    local available_kib
    local backup_apparent_kib
    local database_apparent_kib

    verify_invocation "$@"
    for required_command in \
        git runuser systemctl systemd-analyze install curl awk sort comm \
        bash df du grep sleep readlink stat date mktemp cp mv rm cmp chown chmod \
        chgrp sha256sum find pgrep getent groupadd groupdel useradd userdel \
        passwd id dirname rmdir caddy flock mountpoint timeout head; do
        command -v "${required_command}" >/dev/null \
            || die "Missing command: ${required_command}"
    done
    [[ -x /usr/bin/python3 ]] || die "Missing trusted /usr/bin/python3."
    acquire_deploy_lock
    [[ ! -L /opt/betboy && ! -L "${APP_DIR}" ]] \
        || die "Application path must not traverse a symlink."
    getent passwd betboy >/dev/null \
        || die "The betboy service account is missing."
    verify_no_unit_dropin_paths
    prepare_trusted_tree
    prepare_app_checkout
    available_kib=$(df -Pk "${APP_DIR}" | awk 'NR == 2 {print $4}')
    [[ "${available_kib}" =~ ^[0-9]+$ ]] || die "Cannot determine free disk space."
    (( available_kib >= 2097152 )) || die "Less than 2 GiB free for safe staging."
    backup_apparent_kib=$(du -skx --apparent-size /var/backups/betboy \
        | awk 'NR == 1 {print $1}')
    database_apparent_kib=$(
        enumerate_backup_sources bytes
    )
    [[ "${backup_apparent_kib}" =~ ^[0-9]+$ \
        && "${database_apparent_kib}" =~ ^[0-9]+$ ]] \
        || die "Cannot determine rollback snapshot capacity."
    check_capacity_space "${backup_apparent_kib}" "${database_apparent_kib}"
    ARCHIVE_MAX_BYTES=$((database_apparent_kib * 1024 + 67108864))
    for worker in "${BETBOY_WORKERS[@]}"; do
        if systemctl is-active --quiet "${worker}"; then
            die "Worker ${worker} is active; retry after it finishes."
        fi
    done
    prepare_dependencies
    preflight_context_runtime
}

preflight "$@"
remember_unit_state
snapshot_root_files
UPDATE_STARTED=1
ensure_backup_principal

log "Stopping all ${#BETBOY_TIMERS[@]} BetBoy timers."
systemctl stop "${BETBOY_TIMERS[@]}"
wait_for_workers || die "Timed out waiting for a raced BetBoy worker."

APP_STOPPED=1
systemctl stop betboy-app.service
wait_for_workers || die "A worker remained active after application shutdown."
verify_no_betboy_processes
disable_runtime_autostart
ensure_ledger_hmac_key
purge_python_caches
verify_untracked_policy
if [[ "${MIGRATION_RESUME_TARGET}" == 1 ]]; then
    verify_resume_app_bytes
else
    verify_clean_worktree "${PREVIOUS_HEAD}" \
        || die "Tracked files or index changed after quiescing runtime writers."
    verify_app_bytes "${PREVIOUS_MANIFEST}"
fi
snapshot_backup_source_metadata
snapshot_backup_archives
prepare_challenge_migration_boundary
create_fresh_backup
verify_context_runtime_before_update

# Materialize only root-verified Git blobs as the unprivileged service user.
# update-ref/read-tree move repository metadata without checkout filters/hooks.
apply_trusted_payload "${TARGET_MANIFEST}" "${TARGET_PAYLOAD}"
git_betboy update-ref refs/heads/main "${TARGET_HEAD}" "${PREVIOUS_HEAD}"
git_betboy read-tree "${TARGET_HEAD}"
[[ "$(git_betboy rev-parse HEAD)" == "${TARGET_HEAD}" ]] \
    || die "App checkout did not reach the authorized target."
verify_clean_worktree "${TARGET_HEAD}" \
    || die "Tracked files or index differ from the authorized target."
verify_app_bytes "${TARGET_MANIFEST}"

install_trusted_root_files
prepare_backup_storage_and_sources
verify_backup_source_dac
verify_no_betboy_processes
verify_untracked_policy
verify_clean_worktree "${TARGET_HEAD}" \
    || die "Git index changed after target installation."
verify_app_bytes "${TARGET_MANIFEST}"

migrate_challenge_integrity_offline
verify_no_betboy_processes
verify_backup_service_migration

NEW_APP_STARTED=1
systemctl start betboy-app.service
curl --fail --silent --show-error \
    --retry 12 --retry-all-errors --retry-delay 2 \
    --connect-timeout 3 --max-time 5 \
    "${HEALTH_URL}" | grep -qx 'ok'

systemctl start "${BETBOY_TIMERS[@]}"
systemctl is-active --quiet betboy-app.service
for timer in "${BETBOY_TIMERS[@]}"; do
    systemctl is-active --quiet "${timer}"
done
verify_public_proxy

# Enablement is the final mutation.  Until the app and all timers have started
# and passed their health checks, a reboot therefore remains fail-closed.
systemctl enable betboy-app.service "${BETBOY_TIMERS[@]}"
durable_os_sync
verify_runtime

UPDATE_COMPLETE=1
log "BetBoy updated to ${TARGET_HEAD}; all seven timers are active and enabled."
