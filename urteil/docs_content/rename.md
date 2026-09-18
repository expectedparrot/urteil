# Labeling is now Urteil

Urteil is the new name for the package, CLI, and Python namespace. It includes
rubric construction, LLM labeling, quality evaluation, and scoring formerly
provided by Labeling and Rudin.

| Before | Now |
|---|---|
| Distribution `research-labeling` | `urteil` |
| Command `labeling …` | `urteil …` |
| Python `labeling.*` | `urteil.*` |
| New project `labeling.yaml` | `urteil.yaml` |
| New audit store `.labeling/` | `.urteil/` |
| Rudin functionality | `urteil scoring …` / `urteil.scoring.*` |

## Existing projects

Run `urteil next` in an existing Labeling project. Urteil discovers
`labeling.yaml` and `.labeling/`, reads them in place, and continues writing to
that layout. Stored relative paths, archived jobs, specifications, and contracts
are preserved. Do not manually rename the audit store or spec: earlier contracts
may contain those paths. No migration command or inference rerun is required.

New projects created with `urteil init` use `urteil.yaml` and `.urteil/`.
The legacy `labeling` entry point delegates to Urteil and also creates the new
layout when no project exists. Avoid mixing old and new project markers in one
directory. If both layouts are present, `ambiguous_project` prevents choosing
one silently; separate the projects or restore the layout from before the mix.

## Commands and Python imports

The Urteil distribution provides both `urteil` and the deprecated `labeling`
command. The old command emits its rename notice on stderr; JSON stdout stays
machine-readable. `python -m labeling` remains available. Returned instructions
and action argument vectors use `urteil`.

Old Python module paths delegate to the canonical implementation. Prefer:

```python
from urteil.cli import main
from urteil.scoring import Rubric, Scorecard, score_answers
```

The former `labeling.core.LabelingError` and `labeling.core.labeling_dir` names
remain aliases for `urteil.core.UrteilError` and `urteil.core.urteil_dir`.
Rudin's deprecated package delegates directly to `urteil.scoring` and retains
its legacy `status/data` command envelope. Its stored scorecard formats and
`rudin_score` / `rudin_classification` question names remain unchanged.

## Distribution and repository transition

Install the current checkout with `pip install -e .` to get Urteil. Optional extras
remain `urteil[modeling]`, `urteil[manual]`, and `urteil[dev]`.
The source repository is [expectedparrot/urteil](https://github.com/expectedparrot/urteil),
and hosted documentation is at [expectedparrot.github.io/urteil](https://expectedparrot.github.io/urteil/).
GitHub redirects the former repository address to the new name.
Existing example results and provenance are historical records; they retain their
original Labeling names and paths.

Publish `urteil` 0.2 first. The metadata-only compatibility distribution in
`compat/research-labeling/` depends on it and owns no Python files or commands.
Publish that distribution and the updated Rudin shim afterward. New work should
install Urteil directly. Publishing the source repository does not publish a Python package release
or change globally installed tools.
