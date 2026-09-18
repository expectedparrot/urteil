"""Exercise the migrated CLI through real Urteil specs, artifacts, and labels."""
import json
from dataclasses import replace

import pytest
import yaml
from edsl import Agent, Jobs, Results, Scenario, Survey
from edsl.results import Result

from urteil.cli import main
from urteil.scoring import AnswerPoints, FeatureWeight, Rubric, Scorecard, Threshold
from urteil.scoring.export import build_edsl_survey, edsl_python
from urteil.scoring.rubric import CriterionExample, OptionSpec, QuestionSpec


def run(capsys, *argv, code=0):
    assert main(list(argv)) == code
    captured = capsys.readouterr()
    value = json.loads(captured.out)
    assert value['ok'] is (code == 0), captured.out
    return value


@pytest.fixture
def study(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'items.csv').write_text('id,memo\na,Repeat paid usage\nb,No customers\n')
    run(capsys, 'init', '.', '--csv', 'items.csv', '--id-column', 'id', '--columns-used', 'memo')
    rubric = Rubric('investments', 'invest', [
        QuestionSpec('traction', 'How strong is the traction?', 'linear_scale', min_value=0, max_value=4,
                     labels={0: 'None', 4: 'Strong'}, examples=[CriterionExample(4, 4, 'Repeat paid usage')]),
        QuestionSpec('moat', 'Is there a moat?', 'yes_no'),
        QuestionSpec('stage', 'Which stage?', 'multiple_choice',
                     options=[OptionSpec('Idea', 'idea'), OptionSpec('Live', 'live')]),
        QuestionSpec('risks', 'Which risks?', 'checkbox',
                     options=[OptionSpec('Legal', 'legal'), OptionSpec('Capital', 'capital')]),
    ], [Threshold('invest', 8)])
    card = Scorecard(rubric, [FeatureWeight('traction', 2), FeatureWeight('moat', 1)], rubric.thresholds,
                     [AnswerPoints('stage', {'idea': 0, 'live': 2}), AnswerPoints('risks', {'legal': -3, 'capital': -2})])
    (tmp_path / 'rubric.json').write_text(json.dumps(rubric.to_dict()))
    (tmp_path / 'card.json').write_text(json.dumps(card.to_dict()))
    run(capsys, 'scoring', 'configure', 'rubric.json', '--fields', 'memo')
    spec_path = tmp_path / 'urteil.yaml'
    spec = yaml.safe_load(spec_path.read_text())
    spec['model'] = {'name': 'test', 'service': 'test'}
    spec_path.write_text(yaml.safe_dump(spec))
    return tmp_path, card


def import_labels(capsys, tmp_path, *, name='human', incomplete=False):
    ratings = 'id,traction,moat,stage,risks\na,4,Yes,live,[]\nb,1,No,idea,"[""legal""]"\n'
    if incomplete:
        ratings = ratings.replace('a,4,Yes', 'a,,Yes')
    (tmp_path / f'{name}.csv').write_text(ratings)
    run(capsys, 'labels', 'import', name, f'{name}.csv', '--id-column', 'id')


def test_codebook_generates_jobs_with_anchors_and_constrained_types(study, capsys):
    root, card = study
    run(capsys, 'validate')
    generated = run(capsys, 'generate')
    jobs = Jobs.load(str(root / generated['artifacts']['jobs']))
    assert len(jobs.scenarios) == 2
    assert [q.question_type for q in jobs.survey.questions] == ['linear_scale', 'multiple_choice', 'multiple_choice', 'checkbox']
    assert jobs.survey.questions[1].question_options == [0, 1]
    text = jobs.survey.questions[0].question_text
    assert 'Repeat paid usage' in text and 'scenario.memo' in text
    assert 'Repeat paid usage' in edsl_python(card)
    namespace = {}
    exec(edsl_python(card), namespace)
    assert len(namespace['survey'].questions) == 6
    assert 'Repeat paid usage' in build_edsl_survey(card, mode='respondent').questions[0].question_text
    # Adopting a revision preserves previous spec snapshots, including its anchors.
    before = list((root / '.urteil/specs').iterdir())
    run(capsys, 'scoring', 'configure', 'rubric.json', '--fields', 'memo')
    assert len(list((root / '.urteil/specs').iterdir())) > len(before)


def test_scoring_saved_labels_preserves_breakdown_and_allows_reweighting(study, capsys):
    root, card = study
    import_labels(capsys, root)
    scored = run(capsys, 'scoring', 'apply', 'card.json', '--source', 'human', '--output', 'scores.csv')
    detail_path = root / scored['artifacts']['details']
    original = detail_path.read_bytes()
    details = json.loads(original)
    assert [(r['score'], r['classification']) for r in details] == [(11, 'invest'), (-1, 'negative')]
    assert details[0]['contributions'] == {'traction': 8, 'moat': 1, 'stage': 2, 'risks': 0}
    assert scored['warnings']  # Human import has no verified model codebook.
    (root / 'card2.json').write_text(json.dumps(replace(card, weights=[FeatureWeight('traction', 1), FeatureWeight('moat', 1)]).to_dict()))
    second = run(capsys, 'scoring', 'apply', 'card2.json', '--source', 'human')
    assert json.loads((root / second['artifacts']['details']).read_text())[0]['score'] == 7
    assert original == detail_path.read_bytes()
    status = run(capsys, 'next')
    assert len(status['scoring_runs']) == 2
    assert any(action['argv'][:3] == ['urteil', 'scoring', 'apply'] for action in status['next'])
    context = run(capsys, 'report', 'context')['context']
    assert len(context['scoring_runs']) == 2


def test_incomplete_ratings_are_rejected_without_partial_scoring_record(study, capsys):
    root, _ = study
    import_labels(capsys, root, incomplete=True)
    error = run(capsys, 'scoring', 'apply', 'card.json', '--source', 'human', code=1)
    assert error['errors'][0]['code'] == 'invalid_scoring_rating'
    assert not list((root / '.urteil/scores').iterdir())


def test_scoring_outputs_cannot_overwrite_inputs_or_audit_store(study, capsys):
    root, _ = study
    import_labels(capsys, root)
    for target in ['card.json', 'items.csv', 'urteil.yaml', '.urteil/evil.csv']:
        error = run(capsys, 'scoring', 'apply', 'card.json', '--source', 'human', '--output', target, '--replace-output', code=1)
        assert error['errors'][0]['code'] == 'protected_output'
    original = (root / 'card.json').read_bytes()
    error = run(capsys, 'scoring', 'scorecard', 'create', 'rubric.json', '--output', 'card.json', code=1)
    assert error['errors'][0]['code'] == 'would_overwrite'
    assert (root / 'card.json').read_bytes() == original


def test_invalid_configure_preserves_spec(study, capsys):
    root, _ = study
    original = (root / 'urteil.yaml').read_bytes()
    run(capsys, 'scoring', 'configure', 'rubric.json', '--fields', 'absent', code=1)
    assert (root / 'urteil.yaml').read_bytes() == original


def test_recorded_codebook_blocks_changed_criteria_but_allows_new_weights(study, capsys):
    root, card = study
    run(capsys, 'generate')
    plan = run(capsys, 'plan', 'full')
    jobs = Jobs.load(str(root / plan['contract']['jobs']))
    results = Results(survey=jobs.survey, data=[
        Result(agent=Agent(), scenario=Scenario(dict(scenario)), model=jobs.models[0], iteration=0,
               answer={'traction': 4, 'moat': 1, 'stage': 'live', 'risks': []}, survey=jobs.survey)
        for scenario in jobs.scenarios
    ])
    results.git.save(str(root / 'results.ep'))
    recorded = run(capsys, 'record', 'run', '--kind', 'full', '--results', 'results.ep', '--plan', plan['artifacts']['plan'])
    source = recorded['label_sources'][0]
    scored = run(capsys, 'scoring', 'apply', 'card.json', '--source', source)
    assert not scored['warnings']
    new_weights = replace(card, weights=[FeatureWeight('traction', 3)])
    (root / 'reweighted.json').write_text(json.dumps(new_weights.to_dict()))
    run(capsys, 'scoring', 'apply', 'reweighted.json', '--source', source)
    changed = card.to_dict()
    changed['rubric']['questions'][0]['text'] = 'Different meaning'
    (root / 'changed.json').write_text(json.dumps(changed))
    error = run(capsys, 'scoring', 'apply', 'changed.json', '--source', source, code=1)
    assert error['errors'][0]['code'] == 'scoring_codebook_mismatch'


def test_native_exports_and_threshold_parity(tmp_path, monkeypatch, capsys):
    from jinja2 import Template

    from urteil.scoring.export import classification_template
    monkeypatch.chdir(tmp_path)
    card = Scorecard(Rubric('x', 'y', [QuestionSpec('x', 'X?', 'yes_no')]), [FeatureWeight('x', 1)], [])
    (tmp_path / 'card.json').write_text(json.dumps(card.to_dict()))
    run(capsys, 'scoring', 'export-survey', 'card.json', '--mode', 'respondent', '--output', 'survey.ep')
    assert Survey.load(str(tmp_path / 'survey.ep')).questions[-1].question_type == 'compute'
    assert Template(classification_template(card, True)).render(x=1).strip() == 'negative'


def test_scoring_documentation_and_version(capsys):
    assert run(capsys, 'scoring', '--version')['data']['version'] == '0.2.0'
    assert 'configure' in run(capsys, 'docs', 'show', 'scoring')['markdown']


def test_all_export_formats_build_without_inference(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    card = Scorecard(Rubric('x', 'y', [QuestionSpec('x', 'X?', 'yes_no')]), [FeatureWeight('x', 1)], [Threshold('accept', 1)])
    (tmp_path / 'card.json').write_text(json.dumps(card.to_dict()))
    (tmp_path / 'items.csv').write_text('x\n1\n0\n')
    for format in ['spec', 'edsl-py', 'edsl-json', 'ep']:
        run(capsys, 'scoring', 'export-survey', 'card.json', '--format', format, '--output', f'survey-{format}')
    for format in ['edsl-py', 'edsl-json']:
        run(capsys, 'scoring', 'export-job', 'card.json', 'items.csv', '--format', format, '--output', f'job-{format}')
    jobs = Jobs.from_dict(json.loads((tmp_path / 'job-edsl-json').read_text()))
    assert len(jobs.scenarios) == 2
    assert {q.question_type for q in jobs.survey.questions} == {'compute'}


def test_present_matches_point_map_precedence_and_empty_thresholds():
    from urteil.scoring.report import plain_rule, scoring_rule_markdown
    card = Scorecard(Rubric('x', 'y', [QuestionSpec('x', 'X?', 'yes_no')]), [FeatureWeight('x', 3)], [],
                     [AnswerPoints('x', {'1': 5})])
    assert '3 * x' not in plain_rule(card)
    assert '`negative`: no classification thresholds' in scoring_rule_markdown(card)
