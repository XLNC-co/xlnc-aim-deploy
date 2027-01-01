# Requirements and the tests that cover them

This page lists what AIM Deploy is required to do, and names a test for each requirement. The tests run offline, need no key and call no live judge.

Each test named here was run and passed on Dec 31, 2026, on macOS with Python 3.12 and numpy 2.6.0, on code later included in release 2.1.1, described in [RELEASE_NOTES.md](RELEASE_NOTES.md). A passing test shows that the software does what the requirement says in the cases tested. It does not show that a severity, a step value or the scale is right for your texts; [CERTAINTY.md](CERTAINTY.md) gives those limits. Tests that fail today are in [KNOWN_PROBLEMS.md](KNOWN_PROBLEMS.md#tests-and-build), and no requirement here rests on them.

## Scoring

| No. | Requirement | Test file | Test |
|---|---|---|---|
| 1 | A refusal is never reported as a 0. It has a code and no location. | `tests/test_seat_replay.py` | `test_replay_pairs_through_the_function_and_the_command` |
| 2 | Scoring ratings you already hold loads no network module, so it makes no network call. | `tests/test_seat_data.py` | `test_import_closure_of_the_seat_modules` |
| 3 | The `aim.deploy.seat_result.v1` document always has the same 30 keys, for a result and for a refusal. | `tests/test_seat_cli.py` | `test_envelope_keys_equal_the_schema_required_lists` |
| 4 | The same order, pack and software print the same bytes on one computer. | `tests/test_seat_cli.py` | `test_command_runs_from_another_directory` |
| 5 | The scorer agrees with the stored locations within 1e-9. | `tests/test_seat_scoring.py` | `test_vectors_locations_within_1e_9` |
| 6 | The range is the location plus and minus two reported standard errors. | `tests/test_seat_scoring.py` | `test_range_is_location_plus_minus_two_se` |
| 7 | The seat scorer takes the level from the order, never from the estimate. | `tests/test_seat_scoring.py` | `test_level_never_comes_from_the_estimate` |
| 8 | A seat result makes no level claim. | `tests/test_seat_result_block.py` | `test_no_level_claim_key_and_no_study_scope_string` |

## Calibration packs

| No. | Requirement | Test file | Test |
|---|---|---|---|
| 9 | One changed byte in a pack file that the scorer reads is refused. | `tests/test_pack_index.py` | `test_a_changed_byte_anywhere_in_the_chain_is_refused` |
| 10 | An edited shipped pack with recomputed hashes does not pass `packs verify`. | `tests/test_pack_anchor.py` | `test_a_rehashed_edit_of_a_shipped_pack_is_refused` |
| 11 | A pack signed with another key is never shown as signed by XLNC. | `tests/test_pack_anchor.py` | `test_another_key_is_never_signed_current` |
| 12 | A pack with unusable numbers is refused at verify and at install. | `tests/test_local_packs.py` | `test_unusable_numbers_are_refused_at_verify_and_install` |

## Live judge calls

| No. | Requirement | Test file | Test |
|---|---|---|---|
| 13 | A judge that cannot be scored is refused before the first call. | `tests/test_live_judge_adaptive.py` | `test_judge_with_no_seat_standard_error_refuses_before_any_call` |
| 14 | An unclear reply is a missing read, and the run keeps its other ratings. | `tests/test_run_journal.py` | `test_an_unclear_reply_is_a_missing_read_and_the_run_keeps_its_ratings` |
| 15 | A resumed run makes only the calls that are missing. | `tests/test_run_journal.py` | `test_resume_makes_only_the_missing_calls` |
| 16 | A dollar limit stops the run before the call that would pass it. | `tests/test_live_judge_limits.py` | `test_dollar_limit_stops_before_the_next_call_would_exceed` |
| 17 | The MCP live tool is off unless the person who runs the server turns it on. | `tests/test_mcp.py` | `test_the_live_tool_is_off_unless_the_operator_turns_it_on` |
| 18 | A text with lines that look like rating instructions is flagged, recorded and sent unchanged. | `tests/test_text_precheck_wiring.py` | `test_a_flagged_text_is_warned_about_recorded_and_sent_unchanged` |

## Records

| No. | Requirement | Test file | Test |
|---|---|---|---|
| 19 | A record with an edited location is a mismatch, also when its digest is written again. | `tests/test_verify_record.py` | `test_edited_location_is_a_mismatch_with_or_without_a_new_digest` |
| 20 | A judge reply is stored as a hash unless you ask for its text. | `tests/test_run_record_live.py` | `test_the_reply_is_stored_as_a_hash_unless_the_flag_asks_for_its_text` |
| 21 | A provider key in a reply is never stored. | `tests/test_run_record_live.py` | `test_a_key_in_a_reply_is_never_stored` |

## Local app

| No. | Requirement | Test file | Test |
|---|---|---|---|
| 22 | An app started in demo mode cannot be switched to live. | `ui/tests/test_live_wizard.py` | `test_mock_locked_server_refuses_live_mode` |
| 23 | Made-up ratings carry a banner in every export format. | `ui/tests/test_mock_label.py` | `test_mock_ratings_carry_the_banner_in_every_format` |
| 24 | Every API route is refused without the session token. | `ui/tests/test_session_token.py` | `test_every_api_route_is_refused_without_the_token` |
| 25 | A report is scored with the pack of its own run. | `ui/tests/test_live_failover.py` | `test_selection_switched_during_a_run_keeps_the_job_pack` |

## Run the tests

From the top of the clone, after `./start.sh` has created `.venv`:

```
.venv/bin/python3 -B -m unittest discover -s tests
.venv/bin/python3 -B ui/tests/run_all.py
```

Requirement 4 is about one computer. Between computers the last digits can differ, so compare results with `verify_record`, which allows 1e-9, and not by the hash of the result file.
