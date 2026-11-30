"""Section writes checked against independent, literal expected notes."""
import pytest

from freya.markdown_sections import section_parts
from test_layer8_canonical_executor import TEST_PATH, make_proposal, new_executor, persist


NOTE = "---\nproject: test\n---\n# Project\nIntro.\n\n## Notes\nExisting.\n\n## History\nPast.\n"


@pytest.mark.parametrize("action", ["APPEND", "ADD_RELATIONSHIP", "MARK_HISTORICAL", "MARK_SUPERSEDED",
                                    "UPDATE", "REPLACE_SECTION", "REMOVE_RELATIONSHIP"])
def test_middle_section_write_commits_and_preserves_other_bytes(action):
    executor, store, mcp = new_executor(initial_files={TEST_PATH: NOTE})
    proposal = make_proposal(action=action, current_content=NOTE, proposed_content="New fact.")
    persist(store, proposal)
    result = executor.execute_proposal(proposal, "APPLY")
    assert result["status"] == "COMMITTED"
    replacement = "Existing.\nNew fact.\n" if action in {"APPEND", "ADD_RELATIONSHIP", "MARK_HISTORICAL", "MARK_SUPERSEDED"} else "New fact.\n"
    assert mcp.files[TEST_PATH] == NOTE.replace("Existing.\n\n", replacement)


@pytest.mark.parametrize("mutation", [
    lambda s: s.replace("Intro.", "Changed intro."),
    lambda s: s.replace("Past.", "Changed history."),
    lambda s: s.replace("Existing.", "Changed old content."),
    lambda s: s.replace("## Notes", "## Renamed"),
    lambda s: s + "## Extra\nUnrequested.\n",
    lambda s: s.replace("New fact.", "New fact.\nUnrequested."),
    lambda s: s.replace("## History\nPast.\n", ""),
])
def test_append_corruption_rolls_back(mutation):
    executor, store, mcp = new_executor(initial_files={TEST_PATH: NOTE})
    append = mcp.append_to_section

    def corrupted(*args):
        append(*args)
        mcp.files[TEST_PATH] = mutation(mcp.files[TEST_PATH])
        return True

    mcp.append_to_section = corrupted
    proposal = make_proposal(current_content=NOTE, proposed_content="New fact.")
    persist(store, proposal)
    assert executor.execute_proposal(proposal, "APPLY")["status"] == "ROLLED_BACK"
    assert mcp.files[TEST_PATH] == NOTE


@pytest.mark.parametrize("text,section", [
    (NOTE, "Missing"), (NOTE, None), (NOTE + "## Notes\nDuplicate.\n", "Notes"),
    (NOTE + "### Notes\nDuplicate at another level.\n", "Notes"),
    ("# Notes\nWrong level.\n", "Notes"),
    ("```markdown\n## Notes\nFake heading.\n```\n", "Notes"),
])
def test_invalid_section_is_rejected_before_recovery_or_write(text, section):
    executor, store, mcp = new_executor(initial_files={TEST_PATH: text})
    proposal = make_proposal(current_content=text, section=section)
    persist(store, proposal)
    result = executor.execute_proposal(proposal, "APPLY")
    assert result["status"] == "VALIDATION_FAILED"
    assert mcp.calls == []
    assert store.get_transaction(result["transaction_id"])["enforcer_state"] is None


@pytest.mark.parametrize("fence", ["```", "~~~~"])
def test_fenced_headings_are_body_text(fence):
    note = "## Notes\nExample:\n" + fence + "markdown\n## History\nexample\n" + fence + "\n\n## History\nActual.\n"
    parts = section_parts(note, "Notes")
    assert "## History\nexample" in parts.body
    assert parts.suffix == "## History\nActual.\n"
    executor, store, mcp = new_executor(initial_files={TEST_PATH: note})
    proposal = make_proposal(current_content=note)
    persist(store, proposal)
    assert executor.execute_proposal(proposal, "APPLY")["status"] == "COMMITTED"
    assert mcp.files[TEST_PATH].endswith("## History\nActual.\n")


def test_frontmatter_and_subheadings_preserve_boundaries():
    note = "---\n## Notes\n---\n## Notes\nBody.\n### Detail\nNested.\n# Next document\nOutside.\n"
    parts = section_parts(note, "Notes")
    assert parts.prefix == "---\n## Notes\n---\n## Notes\n"
    assert parts.body == "Body.\n### Detail\nNested.\n"
    assert parts.suffix == "# Next document\nOutside.\n"


def test_replace_verifies_target_body_not_global_marker():
    executor, _, _ = new_executor()
    old = "## Notes\nOld.\n## History\nNew fact.\n"
    assert executor._verify_write("REPLACE_SECTION", {"section": "Notes", "proposed_content": "New fact."}, old, old)


def test_empty_append_cannot_claim_an_unperformed_write():
    executor, _, _ = new_executor()
    assert executor._verify_write("APPEND", {"section": "Notes", "proposed_content": "New fact."}, NOTE, NOTE)
