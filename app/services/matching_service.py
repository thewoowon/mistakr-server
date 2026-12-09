"""
규칙 기반 케이스 매칭 엔진.
데이터가 50개 이상 쌓이면 임베딩 기반 매칭으로 전환 예정.

사례의 failure_types는 세부 원인(fraud, governance, pricing ...)이고,
아이디어 입력으로는 "어떤 축의 리스크가 있는지"만 알 수 있다.
그래서 둘을 공통 리스크 축(RISK_AXES)으로 올려서 비교한다.

가중치:
- 산업 일치: +0.30 / 인접 산업: +0.15
- 리스크 축 겹침: 축당 +0.15 (최대 0.45)
- 단계 일치: +0.10
- 팀 규모 유사: 최대 +0.10
- 수익 모델 일치: +0.05
"""

from typing import Iterable, List, Optional, Set, Tuple

from sqlalchemy.orm import Session

from app.models.case import Case
from app.models.idea import StartupIdea


# 리스크 축 → 해당 축에 속하는 사례 failure_type
RISK_AXES: dict[str, Set[str]] = {
    "finance": {"overvaluation", "pricing", "business-model", "unit-economics", "premature-scaling"},
    "pmf": {"market", "product", "timing", "customer-acquisition"},
    "tech": {"technology"},
    "org": {"governance", "culture", "founder-conflict", "talent-retention", "fraud"},
    "regulation": {"regulatory", "regulatory-change"},
    "competition": {"competition"},
}

AXIS_REASONS = {
    "finance": "매출 없이 자금을 쓰는 중 · 재무 구조로 무너진 사례",
    "pmf": "아직 매출 전 · 시장/제품 검증에 실패한 사례",
    "tech": "기술 공동창업자 없음 · 기술 실행에 실패한 사례",
    "org": "확장 단계 · 조직/지배구조로 무너진 사례",
    "regulation": "업계 경험 부족 · 규제 리스크로 무너진 사례",
    "competition": "경쟁 심화로 밀려난 사례",
}

# 리스크 축 → 우선 보여줄 교훈 카테고리
AXIS_LESSON_CATEGORY = {
    "finance": "finance",
    "pmf": "market",
    "tech": "product",
    "org": "team",
    "regulation": "market",
    "competition": "market",
}

# 같은 그룹 안의 산업은 인접 산업으로 본다
RELATED_INDUSTRIES: List[Set[str]] = [
    {"consumer tech", "e-commerce", "entertainment"},
    {"fintech", "cryptocurrency"},
    {"enterprise saas", "real estate tech"},
    {"healthcare tech", "clean tech"},
]

SCALING_STAGES = {"growth", "scaling", "series-b", "series-c"}
NEGATIVE = {"no", "first-time", "false"}


def case_axes(failure_types: Optional[Iterable[str]]) -> Set[str]:
    """사례의 세부 실패 원인을 리스크 축으로 변환."""
    types = {t.lower() for t in (failure_types or [])}
    return {axis for axis, members in RISK_AXES.items() if types & members}


def idea_axes(idea: StartupIdea) -> List[str]:
    """아이디어 입력값에서 드러나는 리스크 축 (우선순위 순)."""
    axes: List[str] = []
    no_revenue = (idea.has_revenue or "").lower() == "no"

    if no_revenue:
        axes.append("pmf")
    burning = (idea.monthly_burn or 0) > 0
    short_runway = idea.runway_months is not None and idea.runway_months <= 6
    if burning and (no_revenue or short_runway):
        axes.append("finance")
    if (idea.has_technical_cofounder or "").lower() in NEGATIVE:
        axes.append("tech")
    if (idea.team_experience or "").lower() in NEGATIVE:
        axes.append("regulation")
    if (idea.stage or "").lower() in SCALING_STAGES:
        axes.append("org")
    return axes


def _industry_score(a: Optional[str], b: Optional[str]) -> Tuple[float, Optional[str]]:
    if not a or not b:
        return 0.0, None
    a, b = a.lower(), b.lower()
    if a == b:
        return 0.30, "same"
    if any(a in group and b in group for group in RELATED_INDUSTRIES):
        return 0.15, "related"
    return 0.0, None


def pick_key_lesson(case: Case, matched_axes: List[str]) -> str:
    """매칭된 리스크 축과 가장 관련 있는 교훈을 고른다."""
    lessons = case.lessons or []
    for axis in matched_axes:
        category = AXIS_LESSON_CATEGORY.get(axis)
        for lesson in lessons:
            if lesson.get("category") == category and lesson.get("text"):
                return lesson["text"]
    if case.key_lessons:
        return case.key_lessons[0]
    if lessons and lessons[0].get("text"):
        return lessons[0]["text"]
    return ""


def calculate_similarity(idea: StartupIdea, case: Case) -> Tuple[float, List[str], List[str]]:
    """아이디어와 케이스 간 유사도 계산. (score, match_reasons, matched_axes) 반환."""
    score = 0.0
    reasons: List[str] = []

    industry_score, industry_kind = _industry_score(idea.industry, case.industry)
    score += industry_score
    if industry_kind == "same":
        reasons.append("같은 산업")
    elif industry_kind == "related":
        reasons.append("인접 산업")

    axes_of_case = case_axes(case.failure_types)
    matched_axes = [axis for axis in idea_axes(idea) if axis in axes_of_case]
    score += min(0.15 * len(matched_axes), 0.45)
    reasons.extend(AXIS_REASONS[axis] for axis in matched_axes)

    if idea.stage and case.stage and idea.stage.lower() == case.stage.lower():
        score += 0.10
        reasons.append("같은 성장 단계")

    if idea.team_size and case.peak_employees:
        ratio = min(idea.team_size, case.peak_employees) / max(idea.team_size, case.peak_employees)
        if ratio > 0.5:
            score += 0.10 * ratio
            reasons.append("비슷한 팀 규모")

    if idea.revenue_model and case.revenue_model:
        if idea.revenue_model.lower() == case.revenue_model.lower():
            score += 0.05
            reasons.append("같은 수익 모델")

    return min(max(score, 0.0), 1.0), reasons, matched_axes


def find_matching_cases(
    db: Session,
    idea: StartupIdea,
    top_k: int = 5,
    min_similarity: float = 0.15,
) -> List[dict]:
    """아이디어에 가장 유사한 케이스 top_k개 반환."""
    cases = db.query(Case).all()

    scored = []
    for case in cases:
        similarity, reasons, matched_axes = calculate_similarity(idea, case)
        if similarity >= min_similarity:
            scored.append({
                "case_id": case.id,
                "company_name": case.company_name,
                "korean_name": case.korean_name,
                "industry": case.industry,
                "similarity": round(similarity * 100, 1),  # 퍼센트
                "match_reasons": reasons,
                "key_lesson": pick_key_lesson(case, matched_axes),
            })

    scored.sort(key=lambda x: x["similarity"], reverse=True)
    return scored[:top_k]
