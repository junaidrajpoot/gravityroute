#!/bin/sh
set -eu

# Filled from the selected release before installation; placeholders are for dry-run.
PYTHON_VERSION="<release-python>"
MIN_UV_VERSION="<release-uv-minimum>"
GR_WHEEL_STEM="gravityroute"
UV_INSTALL_URL="https://astral.sh/uv/install.sh"
# Include retired entry points so updates reject older GravityRoute processes before replacement.
GR_COMMANDS="gr-desktop gr-server gr-agy gr-doctor gr-update gravityroute"

dry_run=0
update_only=0
gr_install_version=${GR_INSTALL_VERSION:-}
temporary_file=""
tool_bin=""
install_log=""
install_log_warning=0
install_report_started=0
install_report=""
pending_steps=""
current_install_step=""
install_step_outcome=Completed
install_stage_number=0
install_stage_count=0
install_cancelled=0
gr_verified=0
desktop_ready=0
installer_path=$0
# With a piped installer, $0 names the shell, which may be an existing binary.
case "${installer_path##*/}" in
    sh|-sh|bash|-bash|dash|ksh|zsh) installer_path="" ;;
esac

show_usage() {
    cat <<'USAGE'
Usage: install.sh [options]

Installs or updates GravityRoute.

Options:
  --update                 Skip when GravityRoute is already this release or newer.
  --dry-run                Print commands without running them.
  --help                   Show this help text.
USAGE
}

fail() {
    write_install_log "error: $*"
    printf 'error: %s\n' "$*" >&2
    exit 1
}

write_install_log() {
    [ -n "$install_log" ] || return 0
    if { printf '%s %s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$*" >>"$install_log"; } 2>/dev/null; then
        return 0
    fi
    install_log=""
    if [ "$install_log_warning" -eq 0 ]; then
        install_log_warning=1
        printf 'warning: Could not write the installer log. Installation will continue.\n' >&2
    fi
}

initialize_install_log() {
    [ "$dry_run" -eq 0 ] || return 0
    log_timestamp=$(date '+%Y%m%d-%H%M%S' 2>/dev/null) || log_timestamp=unknown
    install_log="${HOME:-}/.gravityroute/logs/install-$log_timestamp-$$.log"
    if [ -n "${HOME:-}" ] && (umask 077; mkdir -p "$HOME/.gravityroute/logs" && set -C && : >"$install_log") 2>/dev/null; then
        write_install_log "Starting GravityRoute installer"
    else
        install_log=""
        install_log_warning=1
        printf 'warning: Could not create the installer log. Installation will continue.\n' >&2
    fi
}

complete_install_step() {
    [ -n "$current_install_step" ] || return 0
    install_step_result="${1:-$install_step_outcome}: $current_install_step"
    install_report="${install_report}${install_step_result}
"
    write_install_log "$install_step_result"
    current_install_step=""
}

start_install_step() {
    if [ "$dry_run" -eq 1 ]; then step "${2:-$1}"; return 0; fi
    [ "$install_report_started" -eq 1 ] || return 0
    complete_install_step
    current_install_step=$1
    install_step_outcome=Completed
    install_newline='
'
    case "$pending_steps" in
        "$1") pending_steps="" ;;
        "$1$install_newline"*) pending_steps=${pending_steps#*'
'} ;;
    esac
    write_install_log "Starting: $1"
    if [ "$install_stage_count" -gt 0 ]; then
        install_stage_number=$((install_stage_number + 1))
        printf '\n[%s/%s] %s\n' "$install_stage_number" "$install_stage_count" "${2:-$1}"
    fi
}

print_installer_retry() {
    printf 'Retry: '
    if [ -f "$installer_path" ]; then
        if [ -n "$gr_install_version" ]; then
            printf 'GR_INSTALL_VERSION='
            shell_quote "$gr_install_version"
            printf ' '
        fi
        printf 'sh '
        shell_quote "$installer_path"
    else
        installer_ref=main
        [ -z "$gr_install_version" ] || installer_ref="v$gr_install_version"
        printf "curl -fsSL 'https://raw.githubusercontent.com/junaidrajpoot/gravityroute/%s/scripts/install.sh' | " "$installer_ref"
        if [ -n "$gr_install_version" ]; then
            printf 'GR_INSTALL_VERSION='
            shell_quote "$gr_install_version"
            printf ' '
        fi
        printf 'sh -s --'
    fi
    printf '\n'
}

finish_install() {
    install_exit_code=$1
    trap - EXIT
    set +e
    if [ "$install_report_started" -eq 1 ]; then
        if [ "$install_cancelled" -eq 1 ]; then
            complete_install_step Cancelled
        elif [ "$install_exit_code" -ne 0 ]; then
            complete_install_step Failed
        else
            complete_install_step
        fi
        if [ "$install_exit_code" -ne 0 ]; then
            if [ "$install_cancelled" -eq 1 ]; then
                printf '\nInstallation cancelled.\n'
            else
                printf '\nInstallation did not finish.\n'
            fi
            printf '%s' "$install_report"
            if [ -n "$pending_steps" ]; then
                printf '%s\n' "$pending_steps" | while IFS= read -r pending; do
                    printf 'Not attempted: %s\n' "$pending"
                done
            fi
            printf 'Completed changes have been kept. Rerun the installer to try again.\n'
            print_installer_retry
            if [ "$install_cancelled" -eq 0 ]; then
                printf 'For help, include the terminal error and the installer log.\n'
            fi
        fi
        [ -z "$install_log" ] || printf 'Installer log: %s\n' "$install_log"
        if [ "$gr_verified" -eq 1 ]; then show_installer_next_steps; fi
    fi
    cleanup
    exit "$install_exit_code"
}

step() {
    printf '\n==> %s\n' "$1"
}

quote_arg() {
    case "$1" in
        *[!A-Za-z0-9_./:@%+=,-]*|"")
            escaped=$(printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g')
            printf '"%s"' "$escaped"
            ;;
        *)
            printf '%s' "$1"
            ;;
    esac
}

print_command() {
    printf '+'
    for arg in "$@"; do
        printf ' '
        quote_arg "$arg"
    done
    printf '\n'
}

run() {
    print_command "$@"
    if [ "$dry_run" -eq 1 ]; then
        return 0
    fi

    run_started=$(date +%s)
    write_install_log "$(print_command "$@")"
    if "$@"; then
        write_install_log "Exit code 0 after $(($(date +%s) - run_started))s: $1"
        return 0
    else
        status=$?
    fi

    fail "Command failed with exit code $status: $1"
}

cleanup() {
    if [ -n "$temporary_file" ] && [ -e "$temporary_file" ]; then
        rm -f "$temporary_file"
    fi
}

trap 'finish_install "$?"' EXIT
trap 'install_cancelled=1; exit 130' INT
trap 'install_cancelled=1; exit 143' HUP TERM

add_path_entry() {
    [ -n "$1" ] || return 0
    case ":$PATH:" in
        *":$1:"*) ;;
        *) PATH="$1:$PATH" ;;
    esac
}

prioritize_path_entry() {
    [ -n "$1" ] || return 0
    PATH="$1:$PATH"
    export PATH
    hash -r 2>/dev/null || true
}

add_known_bin_directories() {
    if [ -n "${XDG_BIN_HOME:-}" ]; then
        add_path_entry "$XDG_BIN_HOME"
    fi

    if [ -n "${HOME:-}" ]; then
        add_path_entry "$HOME/.local/bin"
        add_path_entry "$HOME/.cargo/bin"
    fi

    export PATH
    hash -r 2>/dev/null || true
}

add_uv_tool_bin_directory() {
    print_command uv tool dir --bin
    if tool_bin=$(uv tool dir --bin); then
        :
    else
        status=$?
        fail "Could not determine the uv tool bin directory (exit code $status)."
    fi
    [ -n "$tool_bin" ] || fail "uv returned an empty tool bin directory."

    add_path_entry "$tool_bin"
    export PATH
    hash -r 2>/dev/null || true
}

gr_process_ids() {
    command_name=$1

    # Match the program itself (or the script Python runs), never a mention of the
    # name elsewhere on a command line, such as a GitHub URL ending in /gravityroute.
    if command -v pgrep >/dev/null 2>&1; then
        {
            pgrep -x "$command_name" 2>/dev/null || true
            pgrep -f "^([^[:space:]]*/)?([^[:space:]]*python[0-9.]*[[:space:]]+(-[^[:space:]]+[[:space:]]+)?([^[:space:]]*/)?)?${command_name}([[:space:]]|$)" 2>/dev/null || true
        } | sort -nu
        return 0
    fi

    ps -A -o pid= -o args= 2>/dev/null |
        awk -v command_name="$command_name" '
            BEGIN {
                pattern = "^([^[:space:]]*/)?([^[:space:]]*python[0-9.]*[[:space:]]+(-[^[:space:]]+[[:space:]]+)?([^[:space:]]*/)?)?" command_name "([[:space:]]|$)"
            }
            {
                process_id = $1
                sub(/^[[:space:]]*[0-9]+[[:space:]]+/, "")
                if ($0 ~ pattern) {
                    print process_id
                }
            }
        ' || true
}

# An update stops GravityRoute's own background server first (Antigravity CLI
# sessions, which gr-agy runs, are left alone) and reopens the app afterwards.
GR_SERVER_COMMANDS="gr-desktop gr-server"
restart_desktop_after_update=0

stop_gr_servers_for_update() {
    [ "$update_only" -eq 1 ] || return 0
    stopped=""
    for command_name in $GR_SERVER_COMMANDS; do
        for process_id in $(gr_process_ids "$command_name"); do
            kill "$process_id" 2>/dev/null || continue
            stopped="$stopped $process_id"
            [ "$command_name" != gr-desktop ] || restart_desktop_after_update=1
        done
    done
    [ -n "$stopped" ] || return 0
    step "Stopping the running GravityRoute so it can be updated"
    waited=0
    while [ "$waited" -lt 15 ]; do
        alive=""
        for process_id in $stopped; do
            ! kill -0 "$process_id" 2>/dev/null || alive="$alive $process_id"
        done
        [ -n "$alive" ] || return 0
        sleep 1
        waited=$((waited + 1))
    done
}

restart_desktop_app_after_update() {
    [ "$restart_desktop_after_update" -eq 1 ] || return 0
    [ "$(uname -s)" = "Darwin" ] || return 0
    for app in "/Applications/GravityRoute.app" "$HOME/Applications/GravityRoute.app"; do
        # On a shared Mac, the first one can be another user's copy.
        if [ "$app" = "/Applications/GravityRoute.app" ] &&
            [ "$(cat "$app/Contents/Resources/.gravityroute-home" 2>/dev/null)" != "$HOME" ]; then
            continue
        fi
        if [ -d "$app" ]; then
            step "Reopening GravityRoute"
            open "$app" 2>/dev/null || true
            return 0
        fi
    done
}

assert_no_gr_processes_running() {
    running=""
    for command_name in $GR_COMMANDS; do
        process_ids=$(gr_process_ids "$command_name")
        [ -n "$process_ids" ] || continue

        for process_id in $process_ids; do
            process="$command_name (PID $process_id)"
            if [ -n "$running" ]; then
                running="$running, $process"
            else
                running=$process
            fi
        done
    done

    if [ -n "$running" ]; then
        fail "GravityRoute is still running ($running). Stop those processes, then rerun the installer."
    fi
}

require_command() {
    if [ "$dry_run" -eq 0 ] && ! command -v "$1" >/dev/null 2>&1; then
        fail "$1 is required. Install it first, then rerun this installer."
    fi
}

download_and_run() {
    url=$1
    interpreter=$2
    label=$3
    shift 3

    if [ "$dry_run" -eq 1 ]; then
        print_command curl -fsSL "$url" -o "<temporary-script>"
        print_command "$interpreter" "<temporary-script>" "$@"
        return 0
    fi

    temporary_file=$(mktemp "${TMPDIR:-/tmp}/gr-install.XXXXXX") || fail "Unable to create a temporary file for $label."
    print_command curl -fsSL "$url" -o "$temporary_file"
    if curl -fsSL "$url" -o "$temporary_file"; then
        :
    else
        status=$?
        fail "Could not download the $label installer (curl exit code $status)."
    fi

    if [ ! -s "$temporary_file" ]; then
        fail "The downloaded $label installer was empty."
    fi

    installer_started=$(date +%s)
    write_install_log "$(print_command "$interpreter" "$temporary_file" "$@")"
    print_command "$interpreter" "$temporary_file" "$@"
    if "$interpreter" "$temporary_file" "$@"; then
        :
    else
        status=$?
        fail "$label installation failed with exit code $status."
    fi

    write_install_log "$label installer completed after $(($(date +%s) - installer_started))s"
    rm -f "$temporary_file"
    temporary_file=""
}

verify_command() {
    command_name=$1
    display_name=$2

    if [ "$dry_run" -eq 1 ]; then
        print_command "$command_name" --version
        return 0
    fi

    command_path=$(command -v "$command_name" 2>/dev/null) || fail "$display_name was installed, but '$command_name' is not available on PATH."
    run "$command_path" --version
}

current_uv_version() {
    if output=$(uv --version); then
        :
    else
        return 1
    fi

    case "$output" in
        uv\ *) version=${output#uv } ;;
        *) version=$output ;;
    esac
    version=${version%% *}

    case "$version" in
        [0-9]*.[0-9]*.[0-9]*) printf '%s\n' "$version" ;;
        *) return 1 ;;
    esac
}

stable_version_is_supported() {
    case "$1" in
        *-*) return 1 ;;
    esac

    current=${1%%+*}
    minimum=${2%%+*}

    old_ifs=$IFS
    IFS=.
    set -- $current
    current_major=${1:-0}
    current_minor=${2:-0}
    current_patch=${3:-0}
    set -- $minimum
    minimum_major=${1:-0}
    minimum_minor=${2:-0}
    minimum_patch=${3:-0}
    IFS=$old_ifs

    case "$current_major$current_minor$current_patch$minimum_major$minimum_minor$minimum_patch" in
        *[!0-9]*) return 1 ;;
    esac

    [ "$current_major" -gt "$minimum_major" ] && return 0
    [ "$current_major" -lt "$minimum_major" ] && return 1
    [ "$current_minor" -gt "$minimum_minor" ] && return 0
    [ "$current_minor" -lt "$minimum_minor" ] && return 1
    [ "$current_patch" -ge "$minimum_patch" ]
}

verify_uv() {
    if [ "$dry_run" -eq 1 ]; then
        print_command uv --version
        return 0
    fi

    command -v uv >/dev/null 2>&1 || fail "uv was installed, but it is not available on PATH."
    version=$(current_uv_version) || fail "uv is present, but 'uv --version' did not return a valid version."
    if ! stable_version_is_supported "$version" "$MIN_UV_VERSION"; then
        fail "Stable uv $MIN_UV_VERSION or newer is required; found uv $version after installation."
    fi

    printf 'Verified uv %s.\n' "$version"
}

uv_installer_home_directory() {
    if [ -n "${HOME:-}" ]; then
        printf '%s\n' "$HOME"
        return 0
    fi

    if [ -n "${USER:-}" ]; then
        user_name=$USER
    else
        user_name=$(id -un) || fail "Could not determine the current user for uv installation."
    fi
    home_directory=$(getent passwd "$user_name" | cut -d: -f6)
    [ -n "$home_directory" ] || fail "Could not determine the home directory for uv installation."
    printf '%s\n' "$home_directory"
}

uv_install_bin_directory() {
    force_install_directory=""
    if [ -n "${UV_INSTALL_DIR:-}" ]; then
        force_install_directory=$UV_INSTALL_DIR
    elif [ -n "${UV_UNMANAGED_INSTALL:-}" ]; then
        force_install_directory=$UV_UNMANAGED_INSTALL
    fi

    if [ -n "$force_install_directory" ]; then
        inferred_home=$(uv_installer_home_directory)
        cargo_home=${CARGO_HOME:-$inferred_home/.cargo}
        if [ "$force_install_directory" = "$cargo_home" ]; then
            printf '%s/bin\n' "$force_install_directory"
        else
            printf '%s\n' "$force_install_directory"
        fi
    elif [ -n "${XDG_BIN_HOME:-}" ]; then
        printf '%s\n' "$XDG_BIN_HOME"
    elif [ -n "${XDG_DATA_HOME:-}" ]; then
        printf '%s/../bin\n' "$XDG_DATA_HOME"
    else
        inferred_home=$(uv_installer_home_directory)
        printf '%s/.local/bin\n' "$inferred_home"
    fi
}

ensure_uv() {
    if [ "$dry_run" -eq 1 ]; then
        if command -v uv >/dev/null 2>&1; then
            print_command uv --version
            printf 'A compatible existing uv will be left unchanged; an obsolete one will be replaced by the standalone installer.\n'
        else
            printf 'uv is not installed; the current standalone uv would be installed.\n'
            download_and_run "$UV_INSTALL_URL" sh "uv"
            verify_uv
        fi
        return 0
    fi

    if command -v uv >/dev/null 2>&1; then
        version=$(current_uv_version) || fail "uv is present, but 'uv --version' did not return a valid version."
        if stable_version_is_supported "$version" "$MIN_UV_VERSION"; then
            install_step_outcome=Reused
            printf 'uv %s already satisfies >=%s; leaving it unchanged.\n' "$version" "$MIN_UV_VERSION"
            return 0
        fi
        printf 'uv %s does not satisfy stable >=%s; installing the current standalone uv.\n' "$version" "$MIN_UV_VERSION"
    else
        printf 'uv is not installed; installing the current standalone uv.\n'
    fi

    download_and_run "$UV_INSTALL_URL" sh "uv"
    uv_bin=$(uv_install_bin_directory) || return $?
    prioritize_path_entry "$uv_bin"
    verify_uv
}

parse_args() {
    while [ "$#" -gt 0 ]; do
        case "$1" in
            --dry-run)
                dry_run=1
                ;;
            --update)
                update_only=1
                ;;
            --help|-h)
                show_usage
                exit 0
                ;;
            *)
                show_usage >&2
                fail "unknown option: $1"
                ;;
        esac
        shift
    done
}

validate_args() {
    if [ -n "$gr_install_version" ]; then
        case "$gr_install_version" in
            *[!0-9.]*) fail "GR_INSTALL_VERSION must be a canonical major.minor.patch release." ;;
        esac
        printf '%s\n' "$gr_install_version" | grep -Eq '^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$' ||
            fail "GR_INSTALL_VERSION must be a canonical major.minor.patch release."
    fi
}

package_spec() {
    # This fork is not on PyPI: install the release tag straight from GitHub.
    printf '%s' 'gravityroute'
    # The wheel attached to the GitHub release includes the macOS launcher.
    version=${gr_install_version:-<selected-release>}
    printf ' @ https://github.com/junaidrajpoot/gravityroute/releases/download/v%s/%s-%s-py3-none-any.whl' \
        "$version" "$GR_WHEEL_STEM" "$version"
}

install_gravityroute() {
    assert_no_gr_processes_running
    spec=$(package_spec)

    set -- uv tool install --refresh-package gravityroute
    if [ "$(uname -s)" = "Darwin" ]; then
        # Keep interpreter discovery outside the caller's project. uv can select
        # an installed +gil build but needs the plain version to download it.
        if [ "$dry_run" -eq 1 ] || ! env -u UV_PYTHON_PREFERENCE uv python find \
            --project / --system --managed-python --no-python-downloads "$PYTHON_VERSION+gil" >/dev/null 2>&1; then
            run env -u UV_PYTHON_PREFERENCE uv python install --project / --no-bin "$PYTHON_VERSION"
        fi
        set -- env -u UV_PYTHON_PREFERENCE "$@" --managed-python --python "$PYTHON_VERSION+gil"
    else
        set -- "$@" --python "$PYTHON_VERSION"
    fi
    run "$@" "$spec"
}

configure_and_verify_gravityroute() {
    start_install_step "PATH configuration"
    run uv tool update-shell

    if [ "$dry_run" -eq 1 ]; then
        print_command uv tool dir --bin
        printf '+ verify gr-desktop, gr-server, gr-agy, gr-doctor, and gr-update in the uv tool bin directory\n'
        print_command gr-server --version
        return 0
    fi

    add_uv_tool_bin_directory
    start_install_step "GravityRoute verification"

    for command_name in gr-desktop gr-server gr-agy gr-doctor gr-update; do
        [ -x "$tool_bin/$command_name" ] || fail "GravityRoute installation did not create $tool_bin/$command_name."
    done

    run "$tool_bin/gr-server" --version
    gr_verified=1
}

shell_quote() {
    escaped=$(printf '%s' "$1" | sed "s/'/'\\\\''/g")
    printf "'%s'" "$escaped"
}

install_macos_desktop_app() {
    [ "$(uname -s)" = "Darwin" ] || return 0
    if [ "$dry_run" -eq 1 ]; then
        print_command gr-desktop --install-macos-app
        return 0
    fi
    run "$tool_bin/gr-desktop" --install-macos-app
}

show_installer_next_steps() {
    if [ "$desktop_ready" -eq 1 ]; then
        printf '\nGravityRoute is installed and verified.\n\n'
        printf 'To start it: press Cmd+Space, type GravityRoute, and press Return.\n'
        printf 'It is also in your Applications folder, with a shortcut on your desktop.\n'
        printf 'It has no window: look for its icon in the menu bar, at the top right of\n'
        printf 'the screen. Click the icon to open Admin, restart, or quit.\n\n'
        printf 'For terminal use, start the proxy with: gr-server\n'
    else
        printf '\nGravityRoute is installed and verified. Start the proxy with: gr-server\n'
    fi
    printf 'Then add your provider keys in Admin and press Connect on the Antigravity page.\n'
}

installed_gr_version() {
    # Look where uv usually lives without changing the PATH the installer preserves.
    listing=$(
        add_known_bin_directories
        command -v uv >/dev/null 2>&1 || exit 1
        uv tool list 2>/dev/null
    ) || return 1
    version=$(printf '%s\n' "$listing" | awk '$1 == "gravityroute" && $2 ~ /^v/ { print substr($2, 2); exit }')
    [ -n "$version" ] || return 1
    printf '%s\n' "$version"
}

compare_gr_versions() {
    # Prints older, current, or newer for an installed version against a release.
    printf '%s %s\n' "$1" "$2" | awk '
        function parse(value, parts) {
            if (!match(value, /^[0-9]+[.][0-9]+[.][0-9]+/)) return 0
            split(substr(value, 1, RLENGTH), parts, ".")
            parts[4] = substr(value, RLENGTH + 1)
            return 1
        }
        {
            if (!parse($1, installed) || !parse($2, release) || release[4] != "") exit 1
            for (i = 1; i <= 3; i++) {
                if (installed[i] + 0 > release[i] + 0) { print "newer"; exit }
                if (installed[i] + 0 < release[i] + 0) { print "older"; exit }
            }
            # Local and post builds follow the release; dev and pre-releases precede it.
            if (installed[4] == "") print "current"
            else if (installed[4] ~ /^([+]|[.]post)/) print "newer"
            else print "older"
        }
    '
}

gr_update_is_needed() {
    installed=$(installed_gr_version) || return 0
    comparison=$(compare_gr_versions "$installed" "$gr_install_version") || return 0
    case "$comparison" in
        current)
            printf 'GravityRoute %s is already up to date.\n' "$installed"
            return 1
            ;;
        newer)
            printf 'GravityRoute %s is newer than the published version %s. No update needed.\n' "$installed" "$gr_install_version"
            return 1
            ;;
    esac
    printf 'GravityRoute update available: %s -> %s.\n' "$installed" "$gr_install_version"
}

dispatch_release() {
    release_base="https://github.com/junaidrajpoot/gravityroute/releases"
    if [ -z "$gr_install_version" ]; then
        selected_url=$(curl -fsSL --max-time 10 --max-redirs 5 -o /dev/null -w '%{url_effective}' "$release_base/latest") ||
            fail "Could not resolve the latest completed GravityRoute release."
        case "$selected_url" in
            "$release_base/tag/v"[0-9]*) gr_install_version=${selected_url#"$release_base/tag/v"} ;;
            # GitHub sends /releases/latest back to /releases until a release exists.
            "$release_base" | "$release_base/") fail "No GravityRoute release has been published yet. Try again in a few minutes." ;;
            *) fail "GitHub returned an unexpected GravityRoute release URL." ;;
        esac
        validate_args
    fi
    if ! selected_installer=$(curl -fsSL --max-time 10 --max-redirs 5 "https://raw.githubusercontent.com/junaidrajpoot/gravityroute/v$gr_install_version/scripts/install.sh") ||
        [ -z "$selected_installer" ] || ! sh -n -c "$selected_installer"; then
        print_installer_retry >&2
        fail "Could not load the installer for GravityRoute $gr_install_version."
    fi
    GR_INSTALL_VERSION=$gr_install_version _GR_INSTALLER_RELEASE=$gr_install_version exec sh -c "$selected_installer" sh "$@"
}

parse_toolchain_requirements() {
    # Only the two supported scalar requirements in our own pyproject schema.
    awk -v single_quote="'" '
        BEGIN { number = "(0|[1-9][0-9]*)"; version = number "[.]" number "[.]" number }
        {
            line = $0
            sub(/^[ \t]+/, "", line)
            sub(/[ \t\r]+$/, "", line)
            if (line ~ /^\[/) {
                section = ""
                if (line ~ /^\[project\][ \t]*(#.*)?$/) section = "project"
                if (line ~ /^\[tool\.uv\][ \t]*(#.*)?$/) section = "uv"
                if (section != "" && ++sections[section] != 1) invalid = 1
                next
            }
            if ((section == "project" && line ~ /^requires-python[ \t]*=/) ||
                (section == "uv" && line ~ /^required-version[ \t]*=/)) {
                if (++keys[section] != 1) invalid = 1
                sub(/^[^=]*=[ \t]*/, "", line)
                quote = substr(line, 1, 1)
                operator = section == "project" ? "==" : ">="
                if ((quote != "\"" && quote != single_quote) ||
                    line !~ ("^" quote operator version quote "[ \t]*(#.*)?$")) {
                    invalid = 1
                    next
                }
                value = substr(line, 4)
                sub(quote ".*$", "", value)
                values[section] = value
            }
        }
        END {
            if (invalid || keys["project"] != 1 || keys["uv"] != 1) exit 1
            print values["project"], values["uv"]
        }
    '
}

load_toolchain() {
    metadata_url="https://raw.githubusercontent.com/junaidrajpoot/gravityroute/v$gr_install_version/pyproject.toml"
    if ! toolchain_text=$(curl -fsSL --max-time 10 --max-redirs 5 "$metadata_url"); then
        print_installer_retry >&2
        fail "Could not fetch toolchain requirements for GravityRoute $gr_install_version."
    fi
    if ! toolchain_versions=$(printf '%s\n' "$toolchain_text" | parse_toolchain_requirements); then
        print_installer_retry >&2
        fail "Invalid Python or uv requirement in GravityRoute $gr_install_version pyproject.toml."
    fi
    PYTHON_VERSION=${toolchain_versions%% *}
    MIN_UV_VERSION=${toolchain_versions#* }
}

parse_args "$@"
validate_args
if [ "$dry_run" -eq 0 ]; then
    # Consume this invocation's handoff before any prerequisite processes run.
    installer_release=${_GR_INSTALLER_RELEASE:-}
    [ -z "$installer_release" ] || [ "$installer_release" = "$gr_install_version" ] || fail "Invalid GravityRoute release handoff."
    unset _GR_INSTALLER_RELEASE
    [ -n "$installer_release" ] || dispatch_release "$@"
    if [ "$update_only" -eq 1 ] && ! gr_update_is_needed; then
        exit 0
    fi
    load_toolchain
fi
initialize_install_log
if [ "$dry_run" -eq 0 ]; then install_report_started=1; fi
start_install_step Preflight
add_known_bin_directories
step "Checking for running GravityRoute processes"
[ "$dry_run" -eq 1 ] || stop_gr_servers_for_update
assert_no_gr_processes_running

printf '\nInstallation plan:\n  Install or update GravityRoute.\n'
printf 'Press Ctrl+C to cancel. You can rerun the installer afterward.\n'
pending_steps=$(
    printf 'uv\n'
    printf 'GravityRoute package\nPATH configuration\nGravityRoute verification\n'
    [ "$(uname -s)" != Darwin ] || printf 'Desktop integration\n'
)
install_stage_count=$(printf '%s\n' "$pending_steps" | wc -l | tr -d ' ')

step "Checking installation prerequisites"
require_command curl
require_command sh
require_command mktemp

start_install_step uv "Ensuring uv $MIN_UV_VERSION or newer is installed"
ensure_uv

start_install_step "GravityRoute package" "Installing or updating GravityRoute"
install_gravityroute

configure_and_verify_gravityroute

if [ "$(uname -s)" = "Darwin" ]; then
    start_install_step "Desktop integration" "Installing the GravityRoute desktop launcher"
    install_macos_desktop_app
    desktop_ready=1
fi
complete_install_step
[ "$dry_run" -eq 1 ] || restart_desktop_app_after_update

if [ "$dry_run" -eq 1 ]; then
    printf '\nDry run complete. No changes were made.\n'
fi
