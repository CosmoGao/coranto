import argparse
import sys

import httpx

from coranto_cli.client import Client, CliError, safe_message
from coranto_cli.commands import articles_cmd, config_cmd, packs_cmd, reports_cmd, sources_cmd
from coranto_cli.config import (
    ConfigError,
    ConfigStore,
    check_http,
    config_path,
    effective_profile,
    profile_name,
    server_url,
    validate_key,
)
from coranto_cli.formatters import print_result


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        super().error(safe_message(message))


def _timeout(value: str) -> float:
    try:
        seconds = float(value)
        if 0 < seconds <= 600:
            return seconds
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("Use a timeout above 0 and up to 600 seconds.")


def parser() -> ArgumentParser:
    common = ArgumentParser(add_help=False, argument_default=argparse.SUPPRESS)
    common.add_argument("--server", help="Coranto base URL.")
    common.add_argument("--profile", help="Named configuration profile.")
    common.add_argument("--config", help="Path to the JSON configuration file.")
    common.add_argument("-o", "--output", choices=("table", "json"), help="Output format.")
    common.add_argument("--timeout", type=_timeout, help="HTTP I/O timeout in seconds.")
    common.add_argument(
        "--allow-insecure-http", action="store_true", help="Allow cleartext HTTP outside loopback."
    )

    root = ArgumentParser(
        prog="coranto", parents=[common], description="command-line client for Coranto."
    )

    def add(parsers, name, handler=None, *, help, columns=(), markdown=False):
        command = parsers.add_parser(name, help=help, description=help, parents=[common])
        if handler is not None:
            command.set_defaults(handler=handler, columns=columns, markdown=markdown)
        return command

    commands = root.add_subparsers(dest="group", required=True)
    for module in (config_cmd, sources_cmd, articles_cmd, reports_cmd, packs_cmd):
        module.register(commands, add)
    return root


def _remote(args, transport: httpx.BaseTransport | None):
    selection = effective_profile(args, ConfigStore(config_path(args)), profile_name(args))
    url = server_url(selection.server)
    key = validate_key(selection.api_key)
    if check_http(url, args):
        print("Warning: sending the API key over cleartext HTTP.", file=sys.stderr)
    timeout = getattr(args, "timeout", None)
    with httpx.Client(
        base_url=url,
        headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
        timeout=timeout or 30,
        follow_redirects=False,
        trust_env=False,
        transport=transport,
    ) as http:
        return args.handler(args, Client(http, timeout or 600))


def main(argv: list[str] | None = None, *, transport: httpx.BaseTransport | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        result = args.handler(args) if args.group == "config" else _remote(args, transport)
        print_result(
            result, getattr(args, "output", "table"), columns=args.columns, markdown=args.markdown
        )
    except CliError as error:
        print(safe_message(str(error)), file=sys.stderr)
        return error.exit_code
    except ConfigError as error:
        print(safe_message(str(error)), file=sys.stderr)
        return 2
    except httpx.TimeoutException:
        print("The request timed out.", file=sys.stderr)
        return 1
    except httpx.RequestError:
        print("Unable to reach the Coranto server.", file=sys.stderr)
        return 1
    except (OSError, RuntimeError):
        print("Unable to read or write a local file or configuration path.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 1
    return 0
