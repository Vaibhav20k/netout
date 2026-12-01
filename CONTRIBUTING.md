# Contributing

The most useful contribution is a new corruption class that makes the matcher fail.

## Add a held-out class

1. Read `inject/SCHEMA.md` and `inject/inject.py`. Say in the pull request who wrote the classes and what they had read; that claim is process trust, and the repo records it as such. Do not read `match/matcher.py` before writing the class. The point is to test the matcher on faults its author did not design for.
2. Write a module under `inject/heldout/` that exports a dict of classes and a dict of parameters, as `classes_heldout3.py` does (`HELDOUT3_CLASSES`, `HELDOUT3_PARAMS`).
3. Each class is `fn(ctx, rng, params)` and mutates `ctx` in place. Call `ctx["tag"](settlement_id, class_name)` whenever you change a settlement. Keep truth consistent: every bank line's truth entities must sum to its amount, unless the corruption itself breaks that. In that case say so in the docstring.
4. Describe the real-world fault in the docstring: what happens, which settlements are eligible, what the truth is.
5. Open a pull request with the class and its first-look result. Do not change the matcher in the same pull request.

## Change the matcher

Say which held-out sets you have seen. If a change was made after seeing a failure, record it in `docs/CHANGELOG.md` and mark that set as no longer held out. Never overwrite a first-look file in `results/firstlook/`.

## Rules for results

* Report recall and precision for both profiles, and the baseline next to them.
* Report failures. A class the matcher fails on is a result, not a bug in the report.
* Set `NETOUT_RESULTS=<folder>` to keep a run from overwriting the committed results. `run_all`, `eval.seeds`, `eval.explain_eval` and `eval.make_summary` all honour it.
* State the seed. `python -m eval.run_all 20000 1` uses seed 1 for the own set and seed + 1000, + 2000, + 3000 for the held-out sets.
* A number from a matcher you tuned on the same set is not a generalisation number.

## Keep it honest and simple

* The pipeline uses the standard library only. pytest is the only dev dependency.
* New simulator constants need a PUBLIC or ASSUMED tag in `sim/calibration.py`, with a source URL for PUBLIC.
* Do not add private or real merchant data. Do not commit keys. `.env` is git-ignored; use environment variables for `OPENROUTER_API_KEY`, `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET`.
* Do not run `testmode` with live keys. The script refuses them, and a patch that removes that check will not be merged.

## Tests

```
python -m pytest -q tests
```

Add a test when you change the simulator, the injector or the scorer. The first nine tests check that generation is deterministic, that settlement nets add up, that the business-day rules hold, that a clean world is matched perfectly and that no truth column reaches the matcher. Two of them (`tests/test_invariance.py`) check that relabelling bank line ids and shuffling the input leaves the matcher's output unchanged, and that no id in the views embeds a hidden settlement id. Fourteen more in `tests/test_agent.py` cover the investigator's tools and grounding guard with a mocked model.

The matcher must not read anything a real reconciler would not have. Order lines by observable fields only (`_obs_key` in `match/matcher.py`) and keep generated ids opaque.
