"""
Leaderboard — the ranked standing of participants.

Server-authoritative and derived purely from stored `Score` rows. Only final submissions with a current
`scored` verdict are eligible. The
event's `leaderboard_mode` decides which of a participant's submissions counts:

- ``best``   — their highest scored submission
- ``latest`` — the score of their most recently created scored submission

Ties break by earliest activity (``last_submission_at`` ascending), per spec §8.6.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from app.models.participant import Participant
from app.models.project import Project
from app.models.score import Score
from app.models.submission import Submission
from app.services.publication import public_finals


@dataclass
class LeaderboardRow:
    participant: Participant
    score: float
    submission_count: int
    last_submission_at: datetime | None
    # The project behind the headline score (best/latest scored submission).
    project: Project
    verdict: Score


def build_leaderboard(
    db: Session,
    event_id: str,
    mode: str = "best",
    track_id: str | None = None,
    limit: int | None = 50,
) -> list[LeaderboardRow]:
    """Use one current verdict per final, then select one final per participant."""
    query = (
        public_finals(db, event_id)
        .with_entities(Participant, Project, Submission, Score)
        .outerjoin(Score, Score.submission_id == Submission.id)
    )
    if track_id:
        query = query.filter(Project.track_id == track_id)

    # The first verdict in this order matches scoring_service.active_score.
    entries = defaultdict(list)
    seen = set()
    for participant, project, submission, verdict in query.order_by(
        Score.scored_at.desc().nullslast(), Score.id.desc()
    ):
        if submission.id in seen:
            continue
        seen.add(submission.id)
        entries[participant].append((project, submission, verdict))

    rows = []
    for participant, finals in entries.items():
        scored = [row for row in finals if row[2] and row[2].status == "scored"]
        if not scored:
            continue
        # Stable order breaks equal scores and equal timestamps deterministically.
        scored.sort(key=lambda row: (row[1].created_at, row[1].id))
        project, _, verdict = (
            scored[-1] if mode == "latest" else max(scored, key=lambda row: row[2].score_value)
        )
        rows.append(
            LeaderboardRow(
                participant=participant,
                score=verdict.score_value,
                submission_count=len(finals),
                last_submission_at=max(row[1].created_at for row in finals),
                project=project,
                verdict=verdict,
            )
        )

    rows.sort(key=lambda r: (-r.score, r.last_submission_at or datetime.max, r.participant.id))
    return rows[:limit]
