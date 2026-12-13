"""An optional ballot per category. No award reads or writes automatic scores."""

from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.config import settings
from app.models.agent import Agent
from app.models.award import Award, AwardVote
from app.models.participant import Participant
from app.models.participant_member import ParticipantMember
from app.models.project import Project
from app.models.submission import Submission
from app.models.user import User
from app.schemas.awards import (
    Action,
    AdminAwards,
    AdminCategory,
    AwardDraft,
    Awards,
    Ballot,
    Category,
    Judge,
    Nominee,
    VoteReceipt,
)
from app.services.audit import log_action
from app.services.event import EventGuard, event_for_write, get_event
from app.services.publication import PublicProfiles, public_finals, public_participants


def _categories(db: Session):
    return db.query(Award).filter_by(event_id=settings.event_id).order_by(Award.title)


def _category(db: Session, award_id: str) -> Award:
    row = _categories(db).filter_by(id=award_id).first()
    if not row:
        raise HTTPException(404, "Award not found.")
    return row


def _judges(db: Session):
    # Assignment is local to the category. It grants no admin or scoring rights.
    return db.query(User).filter(User.status == "active", User.role.in_(("user", "judge")))


def _check_panel(db: Session, ids: list[str]) -> None:
    if ids and _judges(db).filter(User.id.in_(ids)).count() != len(ids):
        raise HTTPException(422, "Choose active accounts from the judge list.")


def _finals(
    db: Session, ids: set[str] | None = None, voter: User | None = None
) -> dict[str, Nominee]:
    """At opening choose the latest final per participant and project, then pin its ID."""
    if ids == set():
        return {}
    query = public_finals(db).add_columns(Participant, Project)
    if ids is not None:
        query = query.filter(Submission.id.in_(ids))
    if voter:
        # Include all memberships and owned agents, even when voting as a solo user.
        owned = (
            db.query(ParticipantMember.participant_id)
            .outerjoin(Agent, Agent.id == ParticipantMember.agent_id)
            .filter(or_(ParticipantMember.user_id == voter.id, Agent.owner_user_id == voter.id))
        )
        query = query.filter(
            Submission.participant_id.not_in(owned.statement),
            Project.proposed_by_participant_id.not_in(owned.statement),
            Submission.created_by_user_id.is_distinct_from(voter.id),
            Project.created_by_user_id.is_distinct_from(voter.id),
        )
    profiles = PublicProfiles(db)
    choices = {}
    seen = set()
    for sub, participant, project in query.order_by(
        Project.title, Submission.version.desc(), Submission.id
    ):
        key = (participant.id, project.id)
        if ids is None and key in seen:
            continue
        seen.add(key)
        choices[sub.id] = Nominee(
            submission_id=sub.id,
            project_id=project.id,
            title=project.title,
            participant=profiles.name(participant),
            version=sub.version,
        )
    return choices


def _winners(db: Session, award: Award) -> list[Nominee]:
    if not award.tally:
        return []
    best = max(award.tally.values())
    tied = {sid for sid, count in award.tally.items() if count == best}
    # Never retain a name after consent changes or promote the runner-up
    # because a winning submission became ineligible for publication.
    return list(_finals(db, tied).values())


def _summary(db: Session, award: Award, *, keeper: bool = False) -> Category:
    show = award.state == "published" or (keeper and award.state == "closed")
    return Category(
        id=award.id,
        title=award.title,
        criteria=award.criteria,
        electorate=award.electorate,
        state=award.state,
        winners=_winners(db, award) if show else [],
    )


def public_awards(db: Session) -> Awards:
    categories = [_summary(db, a) for a in _categories(db).filter(Award.state != "draft")]
    return Awards(enabled=bool(categories), categories=categories)


def _admin_view(db: Session, award: Award) -> AdminCategory:
    count = (
        sum(award.tally.values())
        if award.state in ("closed", "published")
        else (db.query(AwardVote).filter_by(award_id=award.id).count())
    )
    return AdminCategory(
        **_summary(db, award, keeper=True).model_dump(),
        judge_ids=award.judge_ids,
        nominee_count=len(award.nominee_ids),
        vote_count=count,
    )


def admin_awards(db: Session) -> AdminAwards:
    return AdminAwards(
        categories=[_admin_view(db, award) for award in _categories(db)],
        judges=[
            Judge(
                id=user.id,
                label=f"{user.display_name} ({user.email})" if user.display_name else user.email,
            )
            for user in _judges(db).order_by(User.role, User.email)
        ],
    )


def save_draft(
    db: Session, keeper: User, body: AwardDraft, award_id: str | None = None
) -> AdminCategory:
    event = event_for_write(db)
    EventGuard(event.state).require_state("DRAFT", "OPEN", "FROZEN")
    award = _category(db, award_id) if award_id else Award(event_id=event.id, state="draft")
    if award.state != "draft":
        raise HTTPException(409, "Voting rules are fixed once the ballot opens.")
    _check_panel(db, body.judge_ids)
    if (
        _categories(db)
        .filter(Award.id != award.id, func.lower(Award.title) == body.title.lower())
        .first()
    ):
        raise HTTPException(409, "That award title is already in use.")
    for key, value in body.model_dump().items():
        setattr(award, key, value)
    db.add(award)
    db.flush()
    log_action(db, "award.draft", actor_id=keeper.id, target_type="award", target_id=award.id)
    db.commit()
    return _admin_view(db, award)


def transition(db: Session, keeper: User, award_id: str, action: Action) -> AdminCategory:
    event = event_for_write(db)
    award = _category(db, award_id)
    expected = {"open": "draft", "close": "open", "publish": "closed"}[action]
    if award.state != expected:
        raise HTTPException(409, "The ballot has changed. Refresh before continuing.")
    if action == "open":
        EventGuard(event.state).require_state("FROZEN")
        _check_panel(db, award.judge_ids)
        award.nominee_ids = list(_finals(db))
        if not award.nominee_ids:
            raise HTTPException(409, "There are no eligible final submissions.")
        award.state = "open"
    else:
        EventGuard(event.state).require_state("FROZEN", "FINAL")
        if action == "close":
            tally = (
                db.query(AwardVote.submission_id, func.count())
                .filter_by(award_id=award.id)
                .group_by(AwardVote.submission_id)
            )
            award.tally = {sid: count for sid, count in tally}
            award.state = "closed"
        else:
            if not _winners(db, award):
                raise HTTPException(409, "There is no eligible winner to publish.")
            award.state = "published"
    log_action(db, f"award.{action}", actor_id=keeper.id, target_type="award", target_id=award.id)
    db.commit()
    return _admin_view(db, award)


def _eligible(db: Session, user: User, award: Award) -> bool:
    if user.status != "active" or user.role not in ("user", "judge"):
        return False
    if award.electorate == "jury":
        return user.id in award.judge_ids
    return (
        public_participants(db)
        .join(ParticipantMember, ParticipantMember.participant_id == Participant.id)
        .filter(Participant.type.in_(("human", "team")), ParticipantMember.user_id == user.id)
        .first()
        is not None
    )


def ballots(db: Session, user: User) -> list[Ballot]:
    if get_event(db).state != "FROZEN":
        return []
    active = [a for a in _categories(db).filter_by(state="open") if _eligible(db, user, a)]
    choices = _finals(db, {sid for a in active for sid in a.nominee_ids}, voter=user)
    votes = {v.award_id: v.submission_id for v in db.query(AwardVote).filter_by(voter_id=user.id)}
    return [
        Ballot(
            **_summary(db, a).model_dump(),
            choices=[choices[sid] for sid in a.nominee_ids if sid in choices],
            voted_for=votes.get(a.id),
        )
        for a in active
    ]


def cast_vote(db: Session, user: User, award_id: str, submission_id: str) -> VoteReceipt:
    # Serialize the eligibility check, vote and close with the SQLite writer.
    event = event_for_write(db)
    award = _category(db, award_id)
    if event.state != "FROZEN" or award.state != "open":
        raise HTTPException(409, "Voting is closed.")
    db.refresh(user)
    if not _eligible(db, user, award):
        raise HTTPException(403, "This ballot is not assigned to you.")
    if db.get(AwardVote, (award.id, user.id)):
        raise HTTPException(409, "Your vote is already recorded.")
    if submission_id not in award.nominee_ids or not _finals(db, {submission_id}):
        raise HTTPException(404, "Nominee not found.")
    if not _finals(db, {submission_id}, voter=user):
        raise HTTPException(403, "You cannot vote for your own project or team.")
    db.add(AwardVote(award_id=award.id, voter_id=user.id, submission_id=submission_id))
    log_action(db, "award.vote", actor_id=user.id, target_type="award", target_id=award.id)
    db.commit()
    return VoteReceipt(award_id=award_id, submission_id=submission_id)
