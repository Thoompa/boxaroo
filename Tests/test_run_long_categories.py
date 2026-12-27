"""Runs Scripts/run_long_categories.sh with a stand-in for the scraper."""

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "Scripts" / "run_long_categories.sh"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None, reason="needs bash"
)

# Stands in for .venv/bin/python: runs the script's own JSON snippet for real, and
# records each scrape, exiting with the code named after its category.
FAKE_PYTHON = """#!/usr/bin/env bash
if [[ "$1" == "-" ]]; then exec "{python}" -; fi
shift
echo "start $*" >> "{log}"
sleep {seconds}
echo "end $*" >> "{log}"
case "$*" in
    *blocked*) exit 3 ;;
    *broken*) exit 1 ;;
esac
"""


@pytest.fixture
def batch(tmp_path):
    """Returns batch(lists, seconds) -> a repo folder ready to run the script in."""

    def build(lists: dict[str, list[str]], seconds: float = 0) -> Path:
        (tmp_path / "Scripts").mkdir()
        shutil.copy(SCRIPT, tmp_path / "Scripts")
        python = tmp_path / ".venv" / "bin" / "python"
        python.parent.mkdir(parents=True)
        python.write_text(
            FAKE_PYTHON.format(
                python=sys.executable, log=tmp_path / "log", seconds=seconds
            )
        )
        python.chmod(0o755)
        cache = tmp_path / "Data" / "category_lists"
        cache.mkdir(parents=True)
        for supermarket, names in lists.items():
            (cache / f"{supermarket}-category-lists.json").write_text(
                json.dumps({"long": names})
            )
        return tmp_path

    return build


def start(repo: Path, *args: str) -> subprocess.Popen:
    return subprocess.Popen(
        ["bash", str(repo / "Scripts" / SCRIPT.name), *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def run(repo: Path, *args: str) -> tuple[int, str, list[str]]:
    """Run the batch and return (exit code, stderr, the scrapes it started)."""
    process = start(repo, *args)
    _, stderr = process.communicate(timeout=60)
    log = repo / "log"
    lines = log.read_text().splitlines() if log.exists() else []
    return process.returncode, stderr, [x for x in lines if x.startswith("start")]


def test_woolworths_is_scraped_when_no_supermarket_is_named(batch):
    # GIVEN: the scheduled job installed before Coles was added, which names none
    repo = batch({"woolworths": ["deli", "bakery"], "coles": ["pantry"]})

    # WHEN: the batch is run
    code, _, started = run(repo)

    # THEN: every Woolworths category is scraped, and nothing else
    assert code == 0
    assert started == [
        "start --supermarket woolworths --category deli --headless",
        "start --supermarket woolworths --category bakery --headless",
    ]


def test_a_failed_category_does_not_stop_the_batch(batch):
    # GIVEN: a Coles list in which one category fails
    repo = batch({"coles": ["broken", "bakery"]})

    # WHEN: the batch is run
    code, stderr, started = run(repo, "coles")

    # THEN: the rest are still scraped and the failure is reported at the end
    assert len(started) == 2
    assert code == 1
    assert "failed or partial runs: broken" in stderr


def test_a_refusal_stops_the_batch(batch):
    # GIVEN: a site that refuses the scraper at the second category
    repo = batch({"coles": ["deli", "blocked", "bakery"]})

    # WHEN: the batch is run
    code, stderr, started = run(repo, "coles")

    # THEN: no further category is requested and the exit code says why
    assert len(started) == 2
    assert code == 3
    assert "coles is blocking us" in stderr


def test_a_missing_category_list_is_explained(batch):
    # GIVEN: a host on which Coles has never been scraped
    repo = batch({"woolworths": ["deli"]})

    # WHEN: the Coles batch is run
    code, stderr, started = run(repo, "coles")

    # THEN: nothing is scraped and the command that builds the list is shown
    assert (code, started) == (1, [])
    assert "--supermarket coles" in stderr
    assert "--refresh_category_lists" in stderr


def test_an_unknown_supermarket_is_rejected(batch):
    # GIVEN: a mistyped supermarket
    repo = batch({"coles": ["deli"]})

    # WHEN: the batch is run
    code, stderr, started = run(repo, "cole")

    # THEN: nothing is scraped
    assert (code, started) == (2, [])
    assert "Unknown supermarket" in stderr


@pytest.mark.skipif(shutil.which("flock") is None, reason="needs flock (Linux)")
def test_two_batches_never_scrape_at_the_same_time(batch):
    # GIVEN: a host with memory for one browser, and a batch for each supermarket
    repo = batch({"woolworths": ["deli", "pet"], "coles": ["deli", "pet"]}, 0.3)

    # WHEN: both batches are run together
    first = start(repo, "woolworths")
    time.sleep(0.1)
    second = start(repo, "coles")
    first.communicate(timeout=60)
    second.communicate(timeout=60)

    # THEN: every scrape finishes before the next one starts
    events = [line.split()[0] for line in (repo / "log").read_text().splitlines()]
    assert events == ["start", "end"] * 4
