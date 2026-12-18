"""Worker roles: one domain, all of them, or a comma-separated group."""

import argparse

import pytest

from infra import workers


def test_group_runs_each_domain_once():
    group = workers.entries_for("journeys,profile,offers")
    assert [d for d, _ in group] == ["journeys", "profile", "offers"]
    assert [d for d, _ in workers.entries_for("profile,profile")] == ["profile"]


def test_labels():
    assert workers.label_for("all") == "monolith"
    assert workers.label_for("profile") == "profile worker"
    assert workers.label_for("journeys,profile,offers") == "group journeys+profile+offers"


@pytest.mark.parametrize("bad", ["", "billing", "all,profile"])
def test_rejects_bad_roles(bad):
    with pytest.raises(argparse.ArgumentTypeError):
        workers.parse_roles(bad)
