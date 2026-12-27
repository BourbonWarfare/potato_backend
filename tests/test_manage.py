import hashlib
import subprocess
import sys
from pathlib import Path

import pytest
import tomli_w

from bw.environment import ENVIRONMENT
from manage import main


@pytest.fixture
def mods_config(tmp_path):
    mods_dir = tmp_path / 'downloads'
    server_mods_dir = tmp_path / 'server downloads'
    config = tmp_path / 'mods.toml'
    config.write_text(
        tomli_w.dumps(
            {
                'defaults': {'mod_directory': str(mods_dir), 'server_mod_directory': str(server_mods_dir)},
                'mod': {
                    'example-mod': {
                        'filename': 'example',
                        'workshop_id': 123,
                        'kind': 'server_mod',
                        'file_hashes': {'addons/example.pbo': 'an old pin'},
                    },
                },
            }
        ),
        encoding='utf-8',
    )
    file = server_mods_dir / 'steamapps/workshop/content/107410/123/addons/example.pbo'
    file.parent.mkdir(parents=True)
    file.write_bytes(b'current PBO bytes')
    return config


def test__mod_hash__prints_current_hash_using_config_override(mods_config):
    script = Path(__file__).resolve().parents[1] / 'manage.py'
    result = subprocess.run(
        [sys.executable, str(script), 'mod-hash', 'example-mod', 'addons/example.pbo', '--config', str(mods_config)],
        cwd=script.parent,
        check=True,
        capture_output=True,
        text=True,
    )

    assert result.stdout.strip() == hashlib.sha256(b'current PBO bytes').hexdigest()


def test__mod_hash__uses_configured_mods_file(mods_config, monkeypatch, capsys):
    monkeypatch.setattr(ENVIRONMENT, 'arma_mod_config_path', lambda: mods_config)

    main(['mod-hash', 'example-mod', 'addons/example.pbo'])

    assert capsys.readouterr().out.strip() == hashlib.sha256(b'current PBO bytes').hexdigest()


@pytest.mark.parametrize(
    ('mod', 'file', 'error'),
    [
        ('unknown', 'addons/example.pbo', 'is not defined'),
        ('example-mod', 'missing.pbo', 'Not a file'),
        ('example-mod', '../outside.pbo', 'must be a relative path within the mod'),
    ],
)
def test__mod_hash__reports_errors_without_printing_a_hash(mods_config, capsys, mod, file, error):
    with pytest.raises(SystemExit) as exc:
        main(['mod-hash', mod, file, '--config', str(mods_config)])

    assert exc.value.code == 1
    output = capsys.readouterr()
    assert error in output.err
    assert not output.out
