import argparse
from pathlib import Path


def _mod_hash(args: argparse.Namespace) -> str:
    from bw.environment import ENVIRONMENT
    from bw.server_ops.arma.mod import read_mod_configs

    config = args.config if args.config is not None else ENVIRONMENT.arma_mod_config_path()
    mods = read_mod_configs(config)
    mod = mods.get(args.mod.replace('-', ' ').strip())
    if mod is None:
        raise ValueError(f'Mod {args.mod!r} is not defined in {config}')
    return mod.hash_file(args.file)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description='Run local Potato DB management commands.')
    commands = parser.add_subparsers(required=True)
    mod_hash = commands.add_parser('mod-hash', help='Print the SHA-256 of a file in a configured Arma mod.')
    mod_hash.add_argument('mod', help='Mod key from the TOML configuration.')
    mod_hash.add_argument('file', type=Path, help='Path relative to the mod download directory.')
    mod_hash.add_argument('--config', type=Path, help='Mods TOML path (defaults to arma_mod_configs).')
    mod_hash.set_defaults(run=_mod_hash)
    args = parser.parse_args(argv)

    from bw.error import BwServerError

    try:
        result = args.run(args)
    except (BwServerError, OSError, ValueError) as exc:
        parser.exit(1, f'{parser.prog}: {exc}\n')
    print(result)


if __name__ == '__main__':
    main()
