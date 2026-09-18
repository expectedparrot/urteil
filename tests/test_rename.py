"""The rename must preserve legacy imports and archived project contracts."""
import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

import urteil
from urteil.cli import main
from urteil.core import project_spec_path, urteil_dir
from urteil.provenance import check_current_contract


def invoke(capsys, *argv, code=0):
    actual = main(list(argv))
    captured = capsys.readouterr()
    assert actual == code, captured.out + captured.err
    return json.loads(captured.out)


def test_new_project_uses_urteil_layout(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'data.csv').write_text('id,text\na,Example\n')
    result = invoke(capsys, 'init', '.', '--csv', 'data.csv', '--id-column', 'id')
    assert result['artifacts']['spec'] == 'urteil.yaml'
    assert (tmp_path / 'urteil.yaml').exists()
    assert (tmp_path / '.urteil').is_dir()
    assert not (tmp_path / '.labeling').exists()
    assert invoke(capsys, 'next')['next'][0]['argv'][0] == 'urteil'


def test_legacy_project_can_generate_export_and_score_without_renaming(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / '.labeling').mkdir()
    (tmp_path / 'data.csv').write_text('id,text\na,Strong evidence\nb,Weak evidence\n')
    initialized = invoke(capsys, 'init', '.', '--csv', 'data.csv', '--id-column', 'id', '--columns-used', 'text')
    assert initialized['artifacts']['spec'] == 'labeling.yaml'
    assert not (tmp_path / 'urteil.yaml').exists()
    rubric = {'domain': 'ideas', 'questions': [{'name': 'quality', 'text': 'Evidence quality?', 'kind': 'linear_scale', 'min_value': 0, 'max_value': 4}]}
    (tmp_path / 'rubric.json').write_text(json.dumps(rubric))
    invoke(capsys, 'scoring', 'configure', 'rubric.json', '--fields', 'text')
    spec_path = tmp_path / 'labeling.yaml'
    spec = yaml.safe_load(spec_path.read_text())
    spec['model'] = {'name': 'test', 'service': 'test'}
    spec_path.write_text(yaml.safe_dump(spec))
    original_spec = spec_path.read_bytes()
    generated = invoke(capsys, 'generate')
    assert generated['artifacts']['generated'].startswith('.labeling/')
    plan = invoke(capsys, 'plan', 'full')
    assert plan['contract']['spec_snapshot'].startswith('.labeling/')
    assert plan['record_after']['argv'][0] == 'urteil'
    check_current_contract(tmp_path, plan['contract'])
    (tmp_path / 'ratings.csv').write_text('id,quality\na,4\nb,1\n')
    invoke(capsys, 'labels', 'import', 'human', 'ratings.csv', '--id-column', 'id')
    invoke(capsys, 'scoring', 'scorecard', 'create', 'rubric.json', '--weight', 'quality=2', '--output', 'card.json')
    scored = invoke(capsys, 'scoring', 'apply', 'card.json', '--source', 'human')
    assert scored['artifacts']['scores'].startswith('.labeling/scores/')
    invoke(capsys, 'export', '--final-label-source', 'human', '--output', 'export.csv')
    assert 'Strong evidence' in (tmp_path / 'export.csv').read_text()
    invoke(capsys, 'report', 'context')
    invoke(capsys, 'next')
    assert spec_path.read_bytes() == original_spec
    assert not (tmp_path / '.urteil').exists()
    assert not (tmp_path / 'urteil.yaml').exists()
    # Nested working directories discover the same legacy root.
    nested = tmp_path / 'analysis'
    monkeypatch.chdir(nested)
    assert invoke(capsys, 'status')['project_root'] == str(tmp_path)


def test_both_layouts_are_rejected_without_mutation(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'labeling.yaml').write_text('version: 1\n')
    (tmp_path / 'urteil.yaml').write_text('version: 1\n')
    result = invoke(capsys, 'status', code=1)
    assert result['errors'][0]['code'] == 'ambiguous_project'
    assert not (tmp_path / '.urteil').exists()
    assert not (tmp_path / '.labeling').exists()


def test_legacy_module_aliases_share_implementation(tmp_path):
    for name in ['cli', 'core', 'spec', 'inference', 'scoring.model', 'scoring.cli']:
        assert importlib.import_module('labeling.' + name) is importlib.import_module('urteil.' + name)
    from labeling.core import LabelingError, labeling_dir
    from labeling.scoring import Scorecard as legacy_card
    from urteil.core import UrteilError
    from urteil.scoring import Scorecard
    assert legacy_card is Scorecard
    assert LabelingError is UrteilError
    assert labeling_dir is urteil_dir
    assert project_spec_path(tmp_path).name == 'urteil.yaml'


@pytest.mark.parametrize('module', ['labeling', 'labeling.cli'])
def test_legacy_module_entrypoint_has_clean_json_stdout(module, tmp_path):
    env = dict(os.environ)
    env['PYTHONPATH'] = str(Path(urteil.__file__).resolve().parent.parent) + os.pathsep + env.get('PYTHONPATH', '')
    result = subprocess.run([sys.executable, '-m', module, 'scoring', 'version'],
                            cwd=tmp_path, env=env, capture_output=True, text=True)
    assert result.returncode == 0
    assert json.loads(result.stdout)['ok']
    assert 'Labeling is now Urteil' in result.stderr
