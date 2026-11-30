import hashlib

import pytest

from test_layer8_canonical_executor import TEST_PATH, make_proposal, new_executor


NOTE = "# Project\n## Notes\nExisting.\n## History\nPast.\n"


def save(store, proposals):
    plan = {"plan_id": "same-note-batch", "origin": "PRODUCTION", "proposals": proposals}
    store.record_plan(plan)
    store.record_proposals(proposals, plan_id=plan["plan_id"])
    return plan


def proposals():
    return [make_proposal(current_content=NOTE, proposed_content="First fact."),
            make_proposal(current_content=NOTE, section="History", proposed_content="Second fact.")]


def test_same_note_batch_uses_verified_intermediate_snapshot_and_recovery():
    executor, store, mcp = new_executor(initial_files={TEST_PATH: NOTE})
    plan = save(store, proposals())
    results = executor.execute_plan(plan, "APPLY")
    assert [r["status"] for r in results] == ["COMMITTED", "COMMITTED"]
    intermediate = "# Project\n## Notes\nExisting.\nFirst fact.\n## History\nPast.\n"
    assert mcp.files[TEST_PATH] == intermediate + "Second fact.\n"
    assert results[1]["pre_hash"] == results[0]["post_hash"]
    for result, pre in zip(results, [NOTE, intermediate]):
        restore = executor.enforcer.determine_restore_operation(result["transaction_id"])
        assert restore["content"] == pre
    event = next(e for e in store.get_transaction_events(results[1]["transaction_id"])
                 if e["event"] == "BATCH_SNAPSHOT_VALIDATED")
    assert results[0]["transaction_id"] in event["detail_json"]
    assert store.get_plan(plan["plan_id"]) == plan
    assert [r["status"] for r in executor.execute_plan(plan, "APPLY")] == ["ALREADY_APPLIED", "ALREADY_APPLIED"]
    assert len(mcp.calls) == 2


def test_multiple_appends_to_one_section_preserve_both_facts():
    executor, store, mcp = new_executor(initial_files={TEST_PATH: NOTE})
    items = proposals()
    items[1]["section"] = "Notes"
    assert [r["status"] for r in executor.execute_plan(save(store, items), "APPLY")] == ["COMMITTED", "COMMITTED"]
    assert mcp.files[TEST_PATH] == "# Project\n## Notes\nExisting.\nFirst fact.\nSecond fact.\n## History\nPast.\n"


def test_external_edit_between_batch_writes_is_preserved():
    executor, store, mcp = new_executor(initial_files={TEST_PATH: NOTE})
    plan = save(store, proposals())
    read = mcp.read
    changed = False

    def external_edit(path):
        nonlocal changed
        # The first transaction is fully committed before the second read.
        if not changed and store.get_committed_transaction_for_fingerprint(plan["proposals"][0]["fingerprint"]):
            mcp.files[path] += "User edit.\n"
            changed = True
        return read(path)

    mcp.read = external_edit
    assert [r["status"] for r in executor.execute_plan(plan, "APPLY")] == ["COMMITTED", "STALE"]
    assert mcp.files[TEST_PATH].endswith("User edit.\n")
    assert "Second fact." not in mcp.files[TEST_PATH]
    assert len(mcp.calls) == 1


def test_edit_during_recovery_preparation_is_not_overwritten():
    executor, store, mcp = new_executor(initial_files={TEST_PATH: NOTE})
    plan = save(store, proposals()[:1])
    create = executor.enforcer.create_recovery_point

    def edit(*args, **kwargs):
        create(*args, **kwargs)
        mcp.files[TEST_PATH] = NOTE + "User edit.\n"

    executor.enforcer.create_recovery_point = edit
    assert executor.execute_plan(plan, "APPLY")[0]["status"] == "STALE"
    assert mcp.calls == []
    assert mcp.files[TEST_PATH] == NOTE + "User edit.\n"


def test_failed_second_write_restores_its_own_prestate_and_skips_later_changes():
    executor, store, mcp = new_executor(initial_files={TEST_PATH: NOTE})
    items = proposals() + [make_proposal(current_content=NOTE, proposed_content="Third fact.")]
    plan = save(store, items)
    append = mcp.append_to_section

    def corrupt_second(path, section, content):
        append(path, section, content)
        if content == "Second fact.":
            mcp.files[path] += "Unrequested corruption.\n"
        return True

    mcp.append_to_section = corrupt_second
    results = executor.execute_plan(plan, "APPLY")
    assert [r["status"] for r in results] == ["COMMITTED", "ROLLED_BACK", "SKIPPED_TARGET_FAILED"]
    assert "First fact." in mcp.files[TEST_PATH]
    assert all(text not in mcp.files[TEST_PATH] for text in ("Second fact.", "Third fact.", "corruption"))
    assert hashlib.sha256(mcp.files[TEST_PATH].encode()).hexdigest() == results[0]["post_hash"]


@pytest.mark.parametrize("mode", ["PLAN_ONLY", "DRY_RUN", "APPLY"])
@pytest.mark.parametrize("mixed", ["snapshot", "create"])
def test_incompatible_batch_is_rejected_before_any_execution(mode, mixed):
    executor, store, mcp = new_executor(initial_files={TEST_PATH: NOTE})
    items = proposals()
    if mixed == "snapshot":
        items[1]["current_content"] += "Other baseline.\n"
    else:
        items[0]["action"] = "CREATE"
        items[0]["current_content"] = None
    plan = save(store, items)
    assert all(r["status"] == "VALIDATION_FAILED" for r in executor.execute_plan(plan, mode))
    assert store._conn.execute("SELECT count(*) FROM transactions").fetchone()[0] == 0
    assert mcp.calls == []


def test_dry_run_does_not_invent_intermediate_canonical_content():
    executor, store, mcp = new_executor(initial_files={TEST_PATH: NOTE})
    results = executor.execute_plan(save(store, proposals()), "DRY_RUN")
    assert [r["status"] for r in results] == ["DRY_RUN_VALIDATED", "DRY_RUN_VALIDATED"]
    assert results[0]["pre_hash"] == results[1]["pre_hash"]
    assert mcp.files[TEST_PATH] == NOTE
    assert mcp.calls == []


@pytest.mark.parametrize("actions", [("APPEND", "UPDATE"), ("REPLACE_SECTION", "APPEND"), ("UPDATE", "UPDATE")])
def test_overlapping_replacements_are_rejected_before_writes(actions):
    executor, store, mcp = new_executor(initial_files={TEST_PATH: NOTE})
    items = [make_proposal(action=action, current_content=NOTE) for action in actions]
    results = executor.execute_plan(save(store, items), "APPLY")
    assert all(r["status"] == "VALIDATION_FAILED" for r in results)
    assert mcp.calls == []
    assert store._conn.execute("SELECT count(*) FROM transactions").fetchone()[0] == 0
