"""``GET /leaderboard`` -- the task-first results view, and its trust tell.

The tests that matter here are not "does it return rows".  They are the ones
that pin the *honesty* properties: a missing score never reads as a zero, an
AI-judged score never reads like a program-checked one, and the winner of a
leaderboard is never a test stub.
"""

from __future__ import annotations

import pytest
from _dashboard_helpers import (
    GRADING_TASK,
    QUIZ_TASK,
    SUBJECTIVE_TASK,
    VERIFIABLE_TASK,
    seed_run,
)
from fastapi.testclient import TestClient

from ida_api.deps import AppContext
from ida_api.leaderboard import (
    TaskLeaderboard,
    _ordered_slos,
    data_residency,
    task_axes,
    task_family,
)
from ida_api.slo import CurriculumView, OutcomeView, load_curriculum_view
from ida_api.trust import assess
from ida_core.config import repo_root
from ida_core.contracts import (
    SYNTHETIC_HARNESS_VERSION,
    SYNTHETIC_MARKER,
    RunStatus,
    ScorerKind,
    TaskKind,
)


def board_for(body: dict, task_id: str) -> dict:
    return next(t for t in body["tasks"] if t["task_id"] == task_id)


class TestEmptyState:
    """A fresh install must say "nothing measured yet" -- never render a zero."""

    def test_reports_no_results_without_hiding_the_catalog(self, client: TestClient) -> None:
        body = client.get("/leaderboard").json()
        assert body["has_any_results"] is False
        assert body["measured_task_count"] == 0
        # The tasks still appear. An unbenchmarked task and a task that does not
        # exist must not look the same to the UI.
        assert body["task_count"] > 0
        assert all(task["has_results"] is False for task in body["tasks"])
        assert all(task["results"] == [] for task in body["tasks"])

    def test_no_task_claims_a_best_model(self, client: TestClient) -> None:
        body = client.get("/leaderboard").json()
        assert all(task["best_model_key"] is None for task in body["tasks"])


class TestAggregation:
    def test_a_measured_pair_appears_with_its_run_id(
        self, client: TestClient, context: AppContext
    ) -> None:
        run_id = seed_run(context, task_id=VERIFIABLE_TASK, model_key="luna", mean_score=0.8)
        board = board_for(client.get("/leaderboard").json(), VERIFIABLE_TASK)

        assert board["has_results"] is True
        assert len(board["results"]) == 1
        result = board["results"][0]
        assert result["model_key"] == "luna"
        assert result["mean_score"] == 0.8
        # D-3: the receipt. Every number is one click from the run that made it.
        assert result["run_id"] == run_id

    def test_the_newest_finished_run_wins_for_a_pair(
        self, client: TestClient, context: AppContext
    ) -> None:
        """Runs of one pair are not samples of one quantity -- see the repository.

        Two runs of the same (task, model) can measure different task text or a
        different serving config. Averaging them would describe neither, so the
        newest is the one reported.
        """
        seed_run(
            context,
            task_id=VERIFIABLE_TASK,
            model_key="luna",
            mean_score=0.2,
            created_offset_minutes=0,
        )
        newest = seed_run(
            context,
            task_id=VERIFIABLE_TASK,
            model_key="luna",
            mean_score=0.95,
            created_offset_minutes=60,
        )
        board = board_for(client.get("/leaderboard").json(), VERIFIABLE_TASK)

        assert len(board["results"]) == 1, "one row per (task, model), not one per run"
        assert board["results"][0]["run_id"] == newest
        assert board["results"][0]["mean_score"] == 0.95

    def test_unfinished_runs_are_not_read(self, client: TestClient, context: AppContext) -> None:
        """A queued run has no score, and a blank next to real numbers would be
        read as "nothing was measured" rather than "still going"."""
        seed_run(
            context,
            task_id=VERIFIABLE_TASK,
            model_key="luna",
            status=RunStatus.QUEUED,
            mean_score=None,
            scored_count=0,
            with_results=False,
        )
        board = board_for(client.get("/leaderboard").json(), VERIFIABLE_TASK)
        assert board["has_results"] is False

    def test_ranking_is_best_first_and_unscored_rows_sink(
        self, client: TestClient, context: AppContext
    ) -> None:
        seed_run(context, task_id=VERIFIABLE_TASK, model_key="luna", mean_score=0.4)
        seed_run(context, task_id=VERIFIABLE_TASK, model_key="mock", mean_score=0.9)
        seed_run(
            context,
            task_id=VERIFIABLE_TASK,
            model_key="sparks-local",
            status=RunStatus.FAILED,
            mean_score=None,
            scored_count=0,
            error_count=5,
            with_results=False,
        )
        board = board_for(client.get("/leaderboard").json(), VERIFIABLE_TASK)

        assert [r["model_key"] for r in board["results"]] == ["mock", "luna", "sparks-local"]

    def test_the_test_stub_never_wins_but_is_still_shown(
        self, client: TestClient, context: AppContext
    ) -> None:
        """`mock` is a deterministic echo server.

        Hiding its row would be a results page editing its own data; letting it
        top the leaderboard would be a results page whose winner is a fixture.
        It is shown and it is not ranked.
        """
        seed_run(context, task_id=VERIFIABLE_TASK, model_key="mock", mean_score=1.0)
        seed_run(context, task_id=VERIFIABLE_TASK, model_key="luna", mean_score=0.5)
        board = board_for(client.get("/leaderboard").json(), VERIFIABLE_TASK)

        assert "mock" in [r["model_key"] for r in board["results"]]
        assert board["best_model_key"] == "luna"

    def test_a_failed_run_is_visible_and_is_not_a_zero(
        self, client: TestClient, context: AppContext
    ) -> None:
        seed_run(
            context,
            task_id=VERIFIABLE_TASK,
            model_key="luna",
            status=RunStatus.FAILED,
            mean_score=None,
            scored_count=0,
            error_count=5,
            with_results=False,
        )
        result = board_for(client.get("/leaderboard").json(), VERIFIABLE_TASK)["results"][0]

        assert result["mean_score"] is None
        assert result["trust"]["confidence"] == "none"
        assert "not a score of zero" in " ".join(result["trust"]["caveats"])
        assert "failed" in result["trust"]["confidence_reason"]


class TestTrustTell:
    """Verifiable vs subjective, rendered -- the differentiator, tested."""

    def test_a_verifiable_score_says_no_ai_judged_it(
        self, client: TestClient, context: AppContext
    ) -> None:
        seed_run(context, task_id=VERIFIABLE_TASK, model_key="luna", scored_count=5)
        trust = board_for(client.get("/leaderboard").json(), VERIFIABLE_TASK)["results"][0]["trust"]

        assert trust["kind"] == "verifiable"
        assert trust["tier_label"] == "Verifiable"
        assert trust["confidence"] == "high"
        assert "No AI judged this score" in trust["headline"]

    def test_thin_evidence_is_labelled_thin_however_good_the_score(self) -> None:
        """Confidence is a claim about the measurement, never about the model."""
        trust = assess(
            kind=TaskKind.VERIFIABLE,
            scorer="numeric_match",
            scorable=True,
            unscorable_reason=None,
            mean_score=1.0,
            scored_count=2,
            sample_count=2,
            error_count=0,
        )
        assert trust.confidence == "low"
        assert "too few samples" in trust.confidence_reason

    def test_a_judged_score_can_never_be_high_confidence(self) -> None:
        """However many samples, the grader is still a language model whose
        agreement with real professors this project has not yet measured."""
        trust = assess(
            kind=TaskKind.SUBJECTIVE,
            scorer="llm_judge",
            scorable=True,
            unscorable_reason=None,
            mean_score=0.99,
            scored_count=500,
            sample_count=500,
            error_count=0,
        )
        assert trust.confidence == "moderate"
        assert trust.tier_label == "Subjective (AI-scored)"
        assert any("not by a professor" in c for c in trust.caveats)

    def test_a_score_is_never_contradicted_by_the_scorable_flag(
        self, client: TestClient, context: AppContext
    ) -> None:
        """REGRESSION. Seen live on the results page.

        A subjective run carrying ``mean_score: 0.86`` rendered the number AND
        the sentence "No score exists for this pair — this is not a score of
        zero", because ``scorable`` was tested before the score. ``scorable`` is
        a property of the task AND THIS DEPLOYMENT (no judge model configured);
        the run's number is a fact that already happened. Context does not get
        to contradict the fact -- it becomes a caveat.
        """
        seed_run(
            context,
            task_id=SUBJECTIVE_TASK,
            model_key="luna",
            mean_score=0.86,
            scored_count=5,
            scorer=ScorerKind.LLM_JUDGE,
        )
        result = board_for(client.get("/leaderboard").json(), SUBJECTIVE_TASK)["results"][0]

        assert result["mean_score"] == 0.86
        assert result["trust"]["confidence"] != "none"
        assert result["trust"]["confidence_label"] != "Not scored"
        assert not any("No score exists" in c for c in result["trust"]["caveats"])
        # ...and the tension is stated rather than hidden.
        assert any("cannot grade this task today" in c for c in result["trust"]["caveats"])
        assert any("would not reproduce it" in c for c in result["trust"]["caveats"])

    def test_not_yet_scorable_says_so_rather_than_showing_nothing(
        self, client: TestClient, context: AppContext
    ) -> None:
        seed_run(
            context,
            task_id=SUBJECTIVE_TASK,
            model_key="luna",
            mean_score=None,
            scored_count=0,
            with_results=False,
        )
        result = board_for(client.get("/leaderboard").json(), SUBJECTIVE_TASK)["results"][0]
        assert result["trust"]["confidence"] == "none"
        assert result["trust"]["confidence_label"] == "Not scored"

    def test_a_partial_run_caveats_the_excluded_samples(
        self, client: TestClient, context: AppContext
    ) -> None:
        seed_run(
            context,
            task_id=VERIFIABLE_TASK,
            model_key="luna",
            status=RunStatus.PARTIAL,
            mean_score=1.0,
            sample_count=10,
            scored_count=6,
            error_count=4,
        )
        trust = board_for(client.get("/leaderboard").json(), VERIFIABLE_TASK)["results"][0]["trust"]
        assert trust["confidence"] == "moderate"
        assert any("excluded from this average" in c for c in trust["caveats"])


class TestResidency:
    """The FERPA angle, surfaced from the registry rather than typed into a page."""

    def test_campus_models_are_marked_on_campus(self, client: TestClient) -> None:
        """Repointed from `sparks-local` to `qwen-local` on 2026-11-12: the two
        entries described the SAME box and were consolidated, so `qwen-local` is
        now the only on-campus entry -- and, unlike the deleted placeholder, it
        is one that actually answers."""
        entries = {m["key"]: m for m in client.get("/models?include_disabled=true").json()}
        assert "campus" in entries["qwen-local"]["tags"]

    def test_residency_is_derived_from_registry_tags(self, context: AppContext) -> None:
        by_key = {e.key: e for e in context.registry.models}
        assert data_residency(by_key["qwen-local"]) == "on_campus"
        assert data_residency(by_key["luna"]) == "third_party"
        assert data_residency(by_key["mock"]) == "not_a_real_model"

    def test_the_row_carries_a_human_readable_residency_label(
        self, client: TestClient, context: AppContext
    ) -> None:
        seed_run(context, task_id=VERIFIABLE_TASK, model_key="luna")
        result = board_for(client.get("/leaderboard").json(), VERIFIABLE_TASK)["results"][0]
        assert result["data_residency"] == "third_party"
        assert result["data_residency_label"] == "Sends data to a third party"


class TestFilters:
    def test_task_id_filter_narrows_to_one_task(self, client: TestClient) -> None:
        body = client.get(f"/leaderboard?task_id={QUIZ_TASK}").json()
        assert [t["task_id"] for t in body["tasks"]] == [QUIZ_TASK]

    def test_family_filter_uses_the_id_prefix_convention(self, client: TestClient) -> None:
        body = client.get("/leaderboard?family=conceptual-grading").json()
        assert body["task_count"] == 5
        assert all(t["family"] == "conceptual-grading" for t in body["tasks"])

    def test_domain_filter(self, client: TestClient) -> None:
        body = client.get("/leaderboard?domain=assessment").json()
        assert body["task_count"] > 0
        assert all(t["domain"] == "assessment" for t in body["tasks"])

    def test_unknown_filter_value_yields_an_empty_but_valid_board(self, client: TestClient) -> None:
        body = client.get("/leaderboard?family=does-not-exist").json()
        assert body["tasks"] == []
        assert body["has_any_results"] is False

    def test_family_is_the_id_prefix(self, context: AppContext) -> None:
        assert task_family(context.catalog.get(GRADING_TASK)) == "conceptual-grading"


class TestSloAxes:
    """The SLO-benchmark tag contract, as the dashboard consumes it.

    The contract itself lives in ``ida_core.curriculum`` and is enforced by the
    ``task-schema`` CI gate. What these pin is that the dashboard reads it the
    same way -- and, in particular, that it never invents an outcome.
    """

    def test_the_two_axes_and_benchmark_membership_come_off_the_tags(
        self, context: AppContext
    ) -> None:
        spec = context.catalog.get(QUIZ_TASK).model_copy(
            update={
                "tags": [
                    "slo-benchmark",
                    "slo:SLO2",
                    "use-mode:capability",
                    "ladder-l1",
                    "unit-economics",
                ]
            }
        )
        assert task_axes(spec) == ("SLO2", "capability", True)

    def test_a_value_containing_a_colon_survives_the_split(self, context: AppContext) -> None:
        """Split on the FIRST colon -- the rule ida_core.curriculum documents."""
        spec = context.catalog.get(QUIZ_TASK).model_copy(
            update={"tags": ["slo-benchmark", "slo:SLO2:draft", "use-mode:capability"]}
        )
        assert task_axes(spec)[0] == "SLO2:draft"

    def test_two_outcome_tags_group_under_neither(self, context: AppContext) -> None:
        """Ambiguity is not a claim.

        Picking one of two would file a real score under a heading the author
        did not choose. The validator reports it; the dashboard declines to
        guess, which is why `slo_of` returns None rather than `values[0]`.
        """
        spec = context.catalog.get(QUIZ_TASK).model_copy(
            update={"tags": ["slo-benchmark", "slo:SLO2", "slo:SLO9", "use-mode:capability"]}
        )
        assert task_axes(spec)[0] is None

    def test_an_untagged_task_claims_no_outcome(self, context: AppContext) -> None:
        """The exemplar and demo families predate the benchmark and stay clean."""
        assert task_axes(context.catalog.get(QUIZ_TASK)) == (None, None, False)

    def test_the_benchmark_tag_is_one_filter_over_the_whole_benchmark(
        self, client: TestClient
    ) -> None:
        body = client.get("/leaderboard?benchmark=true").json()
        assert all(t["in_benchmark"] for t in body["tasks"])
        assert body["benchmark_task_count"] == len(body["tasks"])

    def test_slo_and_use_mode_filters_are_served(self, client: TestClient) -> None:
        for query in ("slo=SLO2", "use_mode=capability"):
            response = client.get(f"/leaderboard?{query}")
            assert response.status_code == 200
            body = response.json()
            # Whether anything matches depends on whether this checkout carries
            # the SLO task families; either way the shape is valid and nothing
            # is invented.
            assert all(t["slo"] == "SLO2" for t in body["tasks"] if query.startswith("slo="))

    def test_outcome_ids_are_listed_in_curriculum_order_not_alphabetical(self) -> None:
        """SLO10 sorts before SLO2 alphabetically, and that is not the order the
        programme publishes its outcomes in."""
        curriculum = CurriculumView(
            available=True,
            outcomes=[
                OutcomeView(
                    id=f"SLO{n}",
                    title=f"Outcome {n}",
                    statement="...",
                    text_benchmarkable=True,
                    benchmark_note="...",
                )
                for n in (1, 2, 9, 10)
            ],
        )
        boards = [
            TaskLeaderboard(
                task_id=f"t{n}",
                title="t",
                description="d",
                kind=TaskKind.VERIFIABLE,
                domain="statistics",
                scorer="numeric_match",
                family="f",
                slo=slo,
                sample_count=1,
                scorable=True,
                has_results=False,
            )
            for n, slo in enumerate(["SLO10", "SLO2", "SLO1", "SLO-UNKNOWN"])
        ]
        assert _ordered_slos(boards, curriculum) == ["SLO1", "SLO2", "SLO10", "SLO-UNKNOWN"]

    def test_an_id_the_curriculum_does_not_know_is_surfaced_not_dropped(self) -> None:
        """It is a tagging error the CI gate reports. Hiding the row here would
        hide it from the person who has to fix it."""
        curriculum = CurriculumView(available=False, unavailable_reason="none here")
        boards = [
            TaskLeaderboard(
                task_id="t",
                title="t",
                description="d",
                kind=TaskKind.VERIFIABLE,
                domain="statistics",
                scorer="numeric_match",
                family="f",
                slo="SL02",  # a zero, not a letter O — the classic typo
                sample_count=1,
                scorable=True,
                has_results=False,
            )
        ]
        assert _ordered_slos(boards, curriculum) == ["SL02"]


class TestCurriculum:
    """``curriculum/slo.yaml`` is read, never retyped."""

    def test_the_curriculum_is_served_so_no_ui_holds_its_own_copy(self, client: TestClient) -> None:
        response = client.get("/curriculum")
        assert response.status_code == 200
        body = response.json()
        assert "available" in body
        if body["available"]:
            # Real map present: every outcome carries the registrar's wording,
            # and the un-benchmarkable ones are surfaced rather than filtered.
            assert body["outcomes"]
            assert all(o["statement"] for o in body["outcomes"])
            assert any(o["text_benchmarkable"] is False for o in body["outcomes"]), (
                "SLO5 and SLO8 are not text-benchmarkable; a map that hid them "
                "would read as though the programme has seven outcomes"
            )
        else:
            # Absent map: a legitimate state that must carry its reason.
            assert body["unavailable_reason"]
            assert body["outcomes"] == []

    def test_the_leaderboard_carries_the_curriculum_for_the_ui(self, client: TestClient) -> None:
        body = client.get("/leaderboard").json()
        assert body["curriculum"] == client.get("/curriculum").json()

    def test_the_coverage_grid_is_served_so_a_course_view_needs_no_second_copy(
        self, client: TestClient
    ) -> None:
        """The drill-down's two middle levels exist only in the coverage grid.

        Programme -> course -> outcome -> evidence: the course level and the
        "which outcomes does this course teach" level are readable from nothing
        else. Without this on the wire a client would have to retype the
        registrar's map, which is the failure this module exists to prevent.
        """
        body = client.get("/curriculum").json()
        if not body["available"]:
            assert body["coverage"] == []
            return

        assert body["coverage"], "an available map has courses"
        known = {o["id"] for o in body["outcomes"]}
        for row in body["coverage"]:
            assert row["course"] and row["title"]
            assert set(row["outcomes"]) <= known, (
                f"{row['course']} names an outcome the map does not declare"
            )
            assert all(
                level in {"I", "R", "M", "A", "M+A"} for level in row["outcomes"].values()
            ), "a level outside the published legend"

    def test_a_course_the_map_does_not_list_is_none_not_an_empty_row(
        self, client: TestClient
    ) -> None:
        """ "No such course" and "this course teaches nothing" are different answers."""
        view = load_curriculum_view(repo_root())
        if not view.available:
            pytest.skip("no curriculum map in this checkout")
        assert view.course("MIS 999") is None
        mis200 = view.course("MIS 200")
        assert mis200 is not None
        assert mis200.outcomes == {"SLO1": "R", "SLO2": "A", "SLO9": "I"}

    def test_an_absent_cell_is_omitted_rather_than_levelled_zero(self, client: TestClient) -> None:
        """A blank cell in the published map means "not marked", never a level.

        Emitting every outcome for every course with a falsy level would let a
        UI draw a full grid where the registrar drew a sparse one.
        """
        view = load_curriculum_view(repo_root())
        if not view.available:
            pytest.skip("no curriculum map in this checkout")
        mis200 = view.course("MIS 200")
        assert mis200 is not None
        assert "SLO5" not in mis200.outcomes

    def test_a_missing_curriculum_never_invents_statements(self) -> None:
        view = CurriculumView(available=False, unavailable_reason="not here")
        assert view.outcomes == []
        assert view.outcome("SLO2") is None
        # And it names no courses either -- a deployment with no map has no
        # curriculum to draw a course grid from.
        assert view.coverage == []
        assert view.course("MIS 200") is None

    def test_the_loader_degrades_rather_than_raising_on_a_bad_path(self, tmp_path) -> None:
        """A malformed or missing map is `make lint-tasks`'s problem to fail a PR
        over. Taking the results page down would swap a visible data error for an
        invisible outage."""
        view = load_curriculum_view(tmp_path)
        assert view.available is False
        assert view.unavailable_reason


class TestMajorsTaxonomy:
    """``curriculum/majors.yaml`` on the wire.

    ⚠ SERVED BECAUSE THE READER IS A PROFESSOR OF A MAJOR. The drill-down used
    to open on the single programme the curriculum map describes, and nobody is
    a professor of "the core". Which classes exist and whose they are lives in
    the course catalog -- a different document from the curriculum map -- and it
    is served for the same reason the coverage grid is: so no client ships its
    own transcription of a registrar's list.
    """

    def test_the_taxonomy_is_served_beside_the_coverage_grid(self, client: TestClient) -> None:
        body = client.get("/leaderboard").json()["curriculum"]
        if not body["available"]:
            pytest.skip("no curriculum map in this checkout")
        assert body["majors"], "the leaderboard served no majors"
        for major in body["majors"]:
            assert major["id"] and major["name"] and major["department"]
            assert major["class_source"] in {"catalog", "core-only", "none"}
            assert major["class_source_label"]

    def test_every_class_can_name_itself_on_the_wire(self, client: TestClient) -> None:
        """A titleless class would render as a nameless column.

        The title is resolved server-side -- catalog first, curriculum map
        second -- so no client re-implements the precedence and no two clients
        disagree about a course's name.
        """
        body = client.get("/leaderboard").json()["curriculum"]
        if not body["available"]:
            pytest.skip("no curriculum map in this checkout")
        for major in body["majors"]:
            for entry in major["classes"]:
                assert entry["course"], major["id"]
                assert entry["title"], f"{major['id']}/{entry['course']} has no title"

    def test_the_catalog_title_wins_over_the_maps_abbreviation(self, client: TestClient) -> None:
        view = load_curriculum_view(repo_root())
        if not view.available or not view.majors:
            pytest.skip("no majors taxonomy in this checkout")
        mis = view.major("management-information-systems")
        assert mis is not None
        mis200 = next(c for c in mis.classes if c.course == "MIS 200")
        assert mis200.title == "Fundamentals of Management Information Systems"
        # The curriculum map still says what IT says; neither file was edited to
        # agree with the other.
        assert view.course("MIS 200").title == "Fundamentals of MIS"  # type: ignore[union-attr]

    def test_task_families_reach_the_client(self, client: TestClient) -> None:
        """⚠ WITHOUT THIS FIELD ONE EXAM'S SCORE APPEARS UNDER A DOZEN COURSES.

        Results are filed by outcome -- a task carries ``slo:SLO2``, never
        ``course:MIS 200`` -- so a client that scored a class from "the outcomes
        it teaches" would give AC 210, ST 260, GBA 300, OM 300 and FI 302 each a
        number produced by an MIS 200 exam.
        """
        view = load_curriculum_view(repo_root())
        if not view.available or not view.majors:
            pytest.skip("no majors taxonomy in this checkout")
        mis = view.major("management-information-systems")
        assert mis is not None
        mis200 = next(c for c in mis.classes if c.course == "MIS 200")
        assert mis200.task_families, "MIS 200 claims no task family, so it can never score"

        ops = view.major("operations-management")
        assert ops is not None
        om300 = next(c for c in ops.classes if c.course == "OM 300")
        assert om300.task_families, "OM 300 claims no task family, so it can never score"

        stats = view.major("business-statistics")
        assert stats is not None
        st260 = next(c for c in stats.classes if c.course == "ST 260")
        assert st260.task_families, "ST 260 claims no task family, so it can never score"

        # And every OTHER class in the college claims none, so none of them can
        # display a number it did not earn. MIS 200, OM 300 and ST 260 are the
        # three measured classes.
        others = [
            (major.id, entry.course)
            for major in view.majors
            for entry in major.classes
            if entry.task_families and entry.course not in {"MIS 200", "OM 300", "ST 260"}
        ]
        assert others == []

    def test_a_major_the_taxonomy_does_not_list_is_none_not_a_blank(self) -> None:
        """ "No such major" and "this major has no classes" are different answers.

        A caller handed a blank major for an id that does not exist would render
        a page for it.
        """
        view = load_curriculum_view(repo_root())
        if not view.available or not view.majors:
            pytest.skip("no majors taxonomy in this checkout")
        assert view.major("no-such-major") is None
        assert view.major("business-cyber-security") is not None

    def test_a_deployment_with_no_taxonomy_serves_an_empty_list(self, tmp_path) -> None:
        """Empty means "no taxonomy here", never "this college has no majors".

        And it degrades independently of ``available``: the taxonomy is a second
        file with a second source, and either can be absent without the other.
        """
        view = load_curriculum_view(tmp_path)
        assert view.majors == []
        assert view.unassigned_core == []
        assert view.major("management-information-systems") is None

    def test_core_courses_no_major_owns_are_surfaced_not_dropped(self) -> None:
        """A course in the core reachable from no major is a fact about the
        college. A drill-down that omitted it would quietly shorten the
        curriculum."""
        view = load_curriculum_view(repo_root())
        if not view.available or not view.majors:
            pytest.skip("no majors taxonomy in this checkout")
        assert [row.course for row in view.unassigned_core] == ["LGS 200"]
        assert view.unassigned_core[0].reason


class TestPublishedPrice:
    """The value axis: what a reader would PAY, not what our benchmark SPENT.

    ⚠ THESE TWO NUMBERS ARE DIFFERENT AND THE DIFFERENCE IS THE WHOLE POINT.
    ``total_cost_usd`` is our measurement spend on this task -- it reflects our
    prompt lengths, our sample counts, and it is ``0`` on a cache hit and ``0``
    for every row the dev seeder writes. A front door that turned it into "this
    model is cheap" would be reading our own invoice back to a professor as if
    it were their quote.

    ``price`` is the registry's published rate card, which is what a professor
    would actually be billed. It is carried here so the value reading is a
    property of the model rather than an artefact of how much of the benchmark
    happened to run.
    """

    def test_carries_the_registry_rate_card_for_a_paid_model(
        self, client: TestClient, context: AppContext
    ) -> None:
        seed_run(context, task_id=VERIFIABLE_TASK, model_key="luna", mean_score=0.8)
        row = board_for(client.get("/leaderboard").json(), VERIFIABLE_TASK)["results"][0]

        assert row["price"] is not None, "no published price on a registered model"
        assert row["price"]["tier"] == "paid"
        # Read from models.yaml, never typed into the API.
        assert row["price"]["input_usd_per_mtok"] > 0

    def test_price_is_not_the_measurement_spend(
        self, client: TestClient, context: AppContext
    ) -> None:
        # The seeded run records no spend at all -- exactly the shape the dev
        # seeder writes. The published price must survive it.
        seed_run(context, task_id=VERIFIABLE_TASK, model_key="luna", mean_score=0.8)
        row = board_for(client.get("/leaderboard").json(), VERIFIABLE_TASK)["results"][0]

        assert row["total_cost_usd"] == 0.0
        assert row["price"]["input_usd_per_mtok"] > 0, (
            "a model with no recorded spend read as having no price -- "
            "this is how a $0 seed turns every model into 'free'"
        )

    def test_a_free_stub_is_not_described_as_a_bargain(
        self, client: TestClient, context: AppContext
    ) -> None:
        seed_run(context, task_id=VERIFIABLE_TASK, model_key="mock", mean_score=1.0)
        row = board_for(client.get("/leaderboard").json(), VERIFIABLE_TASK)["results"][0]

        # The mock costs nothing and scores perfectly. `recommendable` is what
        # stops that becoming "the best value model we measured".
        assert row["recommendable"] is False
        assert row["price"]["tier"] != "paid"

    def test_carries_the_token_accounting_behind_the_spend(
        self, client: TestClient, context: AppContext
    ) -> None:
        seed_run(context, task_id=VERIFIABLE_TASK, model_key="luna", mean_score=0.8)
        row = board_for(client.get("/leaderboard").json(), VERIFIABLE_TASK)["results"][0]

        # Needed to turn a rate card into "what one answer costs": price is per
        # million tokens, so a reader-facing figure needs the token count too.
        assert "usage" in row
        assert set(row["usage"]) == {"prompt_tokens", "completion_tokens"}


class TestDemonstrationData:
    """Synthetic rows must be able to say so, in the data rather than in a banner.

    ⚠ THE ALTERNATIVE IS A HARDCODED DISCLAIMER, AND IT ROTS IN THE DANGEROUS
    DIRECTION. A front door that carries the sentence "illustrative data" as
    static prose keeps carrying it after real measurements land -- and a page
    that cries wolf about its own numbers teaches readers to ignore the warning
    exactly when it stops being true. Worse, a deployment that mixes seeded and
    measured rows would need the disclaimer to be true of some rows and false of
    others, which no page-level constant can express.

    So the flag is per-row and derived from the marker the seeder itself writes.
    It disappears on its own when the row it describes is real.
    """

    def test_a_measured_run_is_not_flagged(self, client: TestClient, context: AppContext) -> None:
        seed_run(context, task_id=VERIFIABLE_TASK, model_key="luna", mean_score=0.8)
        row = board_for(client.get("/leaderboard").json(), VERIFIABLE_TASK)["results"][0]
        assert row["demonstration"] is False

    def test_a_synthetic_run_is_flagged(self, client: TestClient, context: AppContext) -> None:
        seed_run(
            context,
            task_id=VERIFIABLE_TASK,
            model_key="luna",
            mean_score=0.8,
            harness_version=SYNTHETIC_HARNESS_VERSION,
        )
        row = board_for(client.get("/leaderboard").json(), VERIFIABLE_TASK)["results"][0]
        assert row["demonstration"] is True

    def test_the_serving_config_marker_also_flags_it(
        self, client: TestClient, context: AppContext
    ) -> None:
        # The seeder writes BOTH markers. Either one alone must be enough, or a
        # future seeder that drops one would silently un-flag its own rows.
        seed_run(
            context,
            task_id=VERIFIABLE_TASK,
            model_key="luna",
            mean_score=0.8,
            serving_extra={SYNTHETIC_MARKER: True},
        )
        row = board_for(client.get("/leaderboard").json(), VERIFIABLE_TASK)["results"][0]
        assert row["demonstration"] is True


class TestPublicHideTags:
    """``IDA_PUBLIC_HIDE_TAGS`` withholds the test stub from the public view
    (prod, staging) without disabling it for CI, dev or the tracer."""

    def test_default_shows_the_mock_everywhere(self, client: TestClient) -> None:
        assert "mock" in {m["key"] for m in client.get("/models").json()}

    def test_hidden_from_models_leaderboard_and_recommender(
        self, client: TestClient, context: AppContext
    ) -> None:
        seed_run(context, task_id=VERIFIABLE_TASK, model_key="luna", mean_score=0.4)
        seed_run(context, task_id=VERIFIABLE_TASK, model_key="mock", mean_score=0.9)
        context.settings.public_hide_tags = "mock"

        assert "mock" not in {m["key"] for m in client.get("/models").json()}
        assert "mock" not in {m["key"] for m in client.get("/models?include_disabled=true").json()}
        board = board_for(client.get("/leaderboard").json(), VERIFIABLE_TASK)
        assert [r["model_key"] for r in board["results"]] == ["luna"]

    def test_hiding_does_not_disable_the_model(self, context: AppContext) -> None:
        context.settings.public_hide_tags = "mock"
        assert "mock" in context.registry.enabled_keys()


class TestModelFamilyIsCarried:
    """The grids collapse versions into family rows from DATA, not hardcoded names."""

    def test_registry_family_reaches_the_leaderboard_row(
        self, context: AppContext, client: TestClient
    ) -> None:
        seed_run(context, task_id=VERIFIABLE_TASK, model_key="claude-opus-5-5", mean_score=0.9)
        seed_run(context, task_id=VERIFIABLE_TASK, model_key="qwen-local", mean_score=0.8)
        rows = {
            r["model_key"]: r
            for r in board_for(client.get("/leaderboard").json(), VERIFIABLE_TASK)["results"]
        }
        opus = rows["claude-opus-5-5"]
        assert opus["family"] == "claude-opus"
        assert opus["family_display_name"] == "Claude Opus"
        assert opus["display_order"] is not None
        # A model with no family is its own single row.
        assert rows["qwen-local"]["family"] is None
        assert rows["qwen-local"]["family_display_name"] is None
