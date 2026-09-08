# Research on LLM annotation

This is a selected reading map, not a systematic review. The practical workflow
is in `labeling docs show validation`; derivations and references are also in the
offline PDF manual.

## Annotation quality and workflow

- Gilardi, Alizadeh, and Kubli (2023), [ChatGPT outperforms crowd workers for
  text-annotation tasks](https://doi.org/10.1073/pnas.2305016120), *PNAS*.
  Evidence that LLMs can annotate effectively and cheaply on tested tasks. This
  motivates task-specific validation rather than universal replacement claims.
- Törnberg (2024), [Best Practices for Text Annotation with Large Language
  Models](https://sociologica.unibo.it/article/view/19461), *Sociologica*.
  Practical guidance on prompts, model choices, and evaluation.
- Barrie, Palaiologou, and Törnberg (2024; revised 2026), [Prompt Stability Scoring
  for Text Annotation with Large Language Models](https://arxiv.org/abs/2407.02039).
  Evaluates sensitivity to semantically similar prompts. Labeling's descriptive
  variant comparison is related in motivation, but is not their PSS estimator.

## Measurement and downstream inference

- Ludwig, Mullainathan, and Rambachan (2025 working paper), [Large Language Models:
  An Applied Econometric Framework](https://www.nber.org/papers/w33344).
  Distinguishes prediction from estimation and explains the role of validation
  in controlling measurement errors in substantive research.
- Egami, Hinck, Stewart, and Wei (2026 manuscript), [Using Large Language Model
  Annotations for the Social Sciences](https://brandonstewart.org/publication/using-large-language-model-annotations-social-sciences/).
  Their design-based supervised learning framework addresses biased downstream
  estimates from imperfect predictions, even when classification accuracy is high.
- Angelopoulos, Bates, Fannjiang, Jordan, and Zrnic (2023), [Prediction-Powered
  Inference](https://arxiv.org/abs/2301.09633), *Science*.
  Combines predictions and reference observations for statistical inference.
  Labeling implements the fixed-frame, SRS generalized difference mean, with a
  conservative bounded-residual interval; it does not implement all PPI/DSL methods.
- Hoeffding (1963), [Probability Inequalities for Sums of Bounded Random
  Variables](https://doi.org/10.1080/01621459.1963.10500830).
  Provides the concentration bound, including sampling without replacement,
  underlying Labeling's conservative interval.

## Independent reference judgments and subjectivity

- Schroeder, Roy, and Kabbara (2025 preprint), [Just Put a Human in the
  Loop?](https://arxiv.org/abs/2507.15821).
  Model suggestions influence annotators and can inflate apparent model
  performance when assisted judgments become evaluation references.
- Davani, Díaz, and Prabhakaran (2022), [Dealing with Disagreements: Looking Beyond
  the Majority Vote in Subjective Annotations](https://transacl.org/index.php/tacl/article/view/3173),
  *TACL*. Disagreement can reflect substantive differences in perspective. Retain
  individual ratings and distinguish disagreement from mechanical annotation errors.

## Adjacent work on evaluation judges

- Zheng et al. (2023), [Judging LLM-as-a-Judge with MT-Bench and Chatbot
  Arena](https://arxiv.org/abs/2306.05685). Position, verbosity, and self-enhancement
  effects matter for rating and comparing generated answers; their relevance to
  any particular classification task must be assessed separately.
- Soboroff (2025), [Don't Use LLMs to Make Relevance
  Judgments](https://www.nist.gov/publications/dont-use-llms-make-relevance-judgments).
  A skeptical perspective on replacing human relevance assessments in information
  retrieval evaluation.

Labeling's design choices are a synthesis of these readings. Auditable files do
not establish construct validity, high agreement does not prove correctness, and
accurate individual predictions do not automatically justify treating predicted
variables as error-free observations.
