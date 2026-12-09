import unittest
from types import SimpleNamespace

from app.services.matching_service import (
    calculate_similarity,
    case_axes,
    idea_axes,
    pick_key_lesson,
)


def make_idea(**overrides):
    base = dict(
        industry="Fintech",
        has_revenue="yes",
        monthly_burn=None,
        runway_months=None,
        has_technical_cofounder="yes",
        team_experience="yes",
        stage="mvp",
        team_size=None,
        revenue_model=None,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def make_case(**overrides):
    base = dict(
        industry="Entertainment",
        failure_types=[],
        stage=None,
        peak_employees=None,
        revenue_model=None,
        key_lessons=None,
        lessons=[],
    )
    base.update(overrides)
    return SimpleNamespace(**base)


class CaseAxesTest(unittest.TestCase):
    def test_maps_seed_failure_types_to_axes(self):
        self.assertEqual(case_axes(["fraud", "technology", "regulatory"]), {"org", "tech", "regulation"})
        self.assertEqual(case_axes(["business-model", "pricing", "market"]), {"finance", "pmf"})

    def test_unknown_types_are_ignored(self):
        self.assertEqual(case_axes(["unknown"]), set())
        self.assertEqual(case_axes(None), set())


class IdeaAxesTest(unittest.TestCase):
    def test_pre_revenue_burning_team_without_cto(self):
        idea = make_idea(has_revenue="no", monthly_burn=30000, has_technical_cofounder="no")
        self.assertEqual(idea_axes(idea), ["pmf", "finance", "tech"])

    def test_revenue_with_long_runway_has_no_finance_signal(self):
        idea = make_idea(has_revenue="yes", monthly_burn=30000, runway_months=18)
        self.assertNotIn("finance", idea_axes(idea))

    def test_scaling_stage_flags_org(self):
        self.assertIn("org", idea_axes(make_idea(stage="scaling")))


class SimilarityTest(unittest.TestCase):
    def test_cross_industry_case_matches_on_failure_pattern(self):
        idea = make_idea(industry="Fintech", has_revenue="no", monthly_burn=10000)
        case = make_case(industry="Entertainment", failure_types=["business-model", "pricing", "market"])
        score, reasons, axes = calculate_similarity(idea, case)
        self.assertAlmostEqual(score, 0.30)
        self.assertEqual(axes, ["pmf", "finance"])
        self.assertEqual(len(reasons), 2)

    def test_same_and_related_industry(self):
        same, _, _ = calculate_similarity(make_idea(industry="Fintech"), make_case(industry="Fintech"))
        related, reasons, _ = calculate_similarity(make_idea(industry="Fintech"), make_case(industry="Cryptocurrency"))
        self.assertAlmostEqual(same, 0.30)
        self.assertAlmostEqual(related, 0.15)
        self.assertEqual(reasons, ["인접 산업"])

    def test_axis_bonus_is_capped(self):
        idea = make_idea(has_revenue="no", monthly_burn=1, has_technical_cofounder="no", team_experience="no", stage="growth")
        case = make_case(failure_types=["market", "pricing", "technology", "regulatory", "governance"])
        score, _, axes = calculate_similarity(idea, case)
        self.assertEqual(len(axes), 5)
        self.assertAlmostEqual(score, 0.45)


class KeyLessonTest(unittest.TestCase):
    def test_prefers_lesson_matching_axis(self):
        case = make_case(
            key_lessons=["general"],
            lessons=[{"text": "product lesson", "category": "product"}, {"text": "money lesson", "category": "finance"}],
        )
        self.assertEqual(pick_key_lesson(case, ["finance"]), "money lesson")

    def test_falls_back_to_key_lessons(self):
        case = make_case(key_lessons=["general"], lessons=[])
        self.assertEqual(pick_key_lesson(case, ["finance"]), "general")


if __name__ == "__main__":
    unittest.main()
