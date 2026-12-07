import getpass
import sys
import warnings

from coranto_cli.config import (
    ConfigError,
    ConfigStore,
    Profile,
    check_http,
    config_path,
    effective_profile,
    mask_key,
    profile_name,
    server_url,
    validate_key,
)


def set_profile(args):
    name = profile_name(args)
    store = ConfigStore(config_path(args))
    profile = effective_profile(args, store, name)
    url = server_url(profile.server)
    check_http(url, args)
    if args.api_key_stdin:
        key = sys.stdin.readline(4096).strip()
    else:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            try:
                key = getpass.getpass("Coranto API key: ").strip()
            except (getpass.GetPassWarning, EOFError):
                raise ConfigError(
                    "Use --api-key-stdin when a secure terminal is unavailable."
                ) from None
    store.set(name, Profile(str(url).rstrip("/"), validate_key(key)))
    return {"profile": name, "server": str(url).rstrip("/"), "api_key": mask_key(key)}


def show(args):
    name = profile_name(args)
    selected = effective_profile(args, ConfigStore(config_path(args)), name)
    server = str(server_url(selected.server)).rstrip("/") if selected.server else None
    return {"profile": name, "server": server, "api_key": mask_key(selected.api_key)}


def clear(args):
    name = profile_name(args)
    return {"profile": name, "cleared": ConfigStore(config_path(args)).clear(name)}


def whoami(_args, client):
    return client.request("GET", "/auth/me")


def register(commands, add):
    config = add(commands, "config", help="Manage local profiles.")
    sub = config.add_subparsers(required=True)
    add(sub, "set", set_profile, help="Store a server and API key.").add_argument(
        "--api-key-stdin", action="store_true", help="Read the API key from standard input."
    )
    add(sub, "show", show, help="Show the effective profile with the API key masked.")
    add(sub, "clear", clear, help="Remove the selected local profile.")
    add(commands, "whoami", whoami, help="Show the API key owner's account.")
