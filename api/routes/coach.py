"""A coach's access to one connected athlete.

Every route first resolves the caller's accepted connection to the athlete.
Without one the athlete is simply not found, so a coach cannot probe for
accounts, and ending the connection ends access on the next request.

Reads never return the athlete's free-text notes. The only writes are a session
the coach records for the athlete and the exercises on that session: a coach
can never change a record the athlete, or another coach, entered.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal, Mapping
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from api.contracts.custom_plans import CustomPlanInput, CoachPlan
from api.contracts.training_attachments import AttachmentSource, CoachVoiceInput, FighterMedia, TrainingAttachment
from api.services.training_attachments import attach_file, attachment_views, playable
from api.routes.training_attachments import NO_STORE as TRAINING_ATTACHMENT_NO_STORE
from api.services.coach_notifications import notify_fighter_of_feedback, notify_fighter_of_plan
from api.services.coach_plans import coach_plan_fields, assignment_view, assignment_views, saved_input
from api.services.custom_plans import schedule_issues
from api.compliance import evaluate_profile_compliance
from api.contracts.external_training import ExternalTrainingCreate, TrainingHistoryResponse, TrainingHistorySession
from api.contracts.manual_exercises import ManualExerciseEntry, ManualExerciseListResponse, PerformedExerciseInput
from api.contracts.session_details import SessionDetails, SessionDetailBlock
from api.contracts.training_day import current_training_day
from api.routes.nutrition import _active_plan_fight_date
from api.services.active_plan import resolve_active_plan
from api.services.open_plan_timeline import project_open_structured_plan
from api.models import InjuryImpactRise, NutritionBodyweightLogEntry, ProfileRecord, RehabStage
from api.nutrition_workspace import build_nutrition_workspace
from api.plan_mappers import _map_profile_row
from api.routes.today import _saved_history_session, history_sessions
from api.services.manual_exercises import delete_session_exercise, list_session_exercises, save_session_exercise
from api.services.session_details import MISSING_DETAILS, session_details, _exercise
from api.services.today_service import coach_injury_rehab_stages
from api.services.training_history import create_external_training
from api.store import AppStore

HEALTH_SESSION_TYPES = {"rehab", "recovery"}
PRIVATE_TEXT = ("notes", "takeaway", "modification_reason", "focus_cue")
MASKED_TITLE = "Programme session"
# Words that name injury or rehab work. Kept in step with
# coach_private.health_session in the coach weight-consent migration.
HEALTH_WORDS = re.compile(r"\b(rehab|prehab|injur|physio|pain|recover|sore|strain|sprain|tendon|tendin|concuss)",
                          re.IGNORECASE)


@dataclass(frozen=True)
class ConnectedFighter:
    profile: ProfileRecord
    coach: ProfileRecord
    # The athlete's own consent to health-data use, which training logs need.
    health_consent: bool
    # Each is the connection's choice and the athlete's own health consent.
    share_recovery: bool
    share_injuries: bool
    # Weight is its own choice; connections accepted before it existed lack it.
    share_weight: bool
    allow_session_logging: bool
    # Photos, voice notes and videos: their own choice, plus health consent.
    share_media: bool = False


class CoachCutAssessment(BaseModel):
    # Only the athlete's authoritative cut fields, never private readiness flags.
    weight_cut_status: Literal["none", "on_target", "on_track", "behind", "too_aggressive", "made_weight", "missed_weight", "weigh_in_done"]
    weight_cut_risk_band: str
    days_until_fight: int | None = None
    kg_to_target: float | None = None
    weight_cut_behind_kg: float | None = None


class CoachPlannedSession(BaseModel):
    id: str
    plan_id: str
    day: str
    title: str
    type: str
    blocks: list[SessionDetailBlock] = Field(default_factory=list)


class CoachRehabRequirement(BaseModel):
    requirement_id: str
    kind: str
    status: str
    reason_code: str


class CoachRehabTransition(BaseModel):
    to_stage: str
    status: str
    target_stage_live: bool
    reason_codes: list[str]
    requirements: list[CoachRehabRequirement] = Field(default_factory=list)


class CoachRehabProgression(BaseModel):
    reason_codes: list[str] = Field(default_factory=list)
    entry_basis: Literal["reported_clinician_permission"] | None = None
    next_transition: CoachRehabTransition | None = None


class CoachRehabLogEntry(BaseModel):
    date: str
    kind: Literal["rehab"]
    label: str
    felt: str
    next_day: str
    counts: bool | None = None


class CoachInjuryRestrictions(BaseModel):
    blocked_regions: list[str] = Field(default_factory=list)
    blocked_tags: list[str] = Field(default_factory=list)
    contact_limit: Literal["none", "controlled", "full"] | None = None


class CoachInjuryRehabStage(BaseModel):
    injury_id: str
    stage: RehabStage | None = None
    # The stages this injury's profile can reach, in ladder order.
    live_stages: list[RehabStage] = Field(default_factory=list)
    impact_rise: InjuryImpactRise | None = None
    # The classifier's injury type (as Today's display_injury_type), for the icon.
    display_injury_type: str | None = None
    # Where it is, for the same body-map thumbnail Today shows.
    canonical_location: str | None = None
    side: str | None = None
    outcome: str = ""
    summary: str = ""
    reason_codes: list[str] = Field(default_factory=list)
    progression: CoachRehabProgression | None = None
    recent_log: list[CoachRehabLogEntry] = Field(default_factory=list)
    clearance_scopes: list[str] | None = None
    restrictions: CoachInjuryRestrictions | None = None


class CoachFighterInjuryRehab(BaseModel):
    shared: bool
    injuries: list[CoachInjuryRehabStage] = Field(default_factory=list)


class CoachFighterWeight(BaseModel):
    shared: bool
    cut_assessment: CoachCutAssessment | None = None
    current_weight_recorded_at: str | None = None
    entries: list[NutritionBodyweightLogEntry] = Field(default_factory=list)
    # The camp's current weight: the newest weigh-in unless Camp Setup holds a later one.
    current_weight_kg: float | None = None
    target_weight_kg: float | None = None
    rolling_7_day_average_weight: float | None = None
    weekly_pace_kg: float | None = None


def _names_health(text: Any) -> bool:
    return isinstance(text, str) and HEALTH_WORDS.search(text) is not None


def _is_health_session(row: Mapping[str, Any]) -> bool:
    """A plan session that could reveal injury work to a coach without injury sharing.

    Rehab and recovery sessions, sessions whose type is unknown, and mixed
    sessions: one carrying a rehab block, or titled for the injury work
    ("Knee Rehab + Strength") while typed as strength.
    """
    if row.get("source") == "external":
        return False
    session = _saved_history_session(row)
    if session is None or session.get("session_type") in HEALTH_SESSION_TYPES:
        return True
    blocks = session.get("blocks") if isinstance(session.get("blocks"), list) else []
    return (_names_health(row.get("title")) or _names_health(session.get("title"))
            or any(isinstance(block, Mapping) and block.get("block_type") == "rehab" for block in blocks))


class CoachHistorySession(TrainingHistorySession):
    training_category: Literal["strength", "sparring", "rehab", "training"] = "training"


class FeedbackNotice(BaseModel):
    source: Literal["unlxck", "external", "sparring"]
    target_id: UUID
    exercise_ref: str = Field(default="", max_length=200)


class CoachHistoryResponse(TrainingHistoryResponse):
    sessions: list[CoachHistorySession]


def _coach_row(row: Mapping[str, Any], fighter: ConnectedFighter) -> dict[str, Any]:
    safe = {key: value for key, value in row.items() if key not in PRIVATE_TEXT}
    safe["history_editable"] = False
    saved = _saved_history_session(row) if row.get("source") != "external" else None
    kind = (saved or {}).get("session_type") or row.get("activity")
    safe["training_category"] = ("rehab" if kind in HEALTH_SESSION_TYPES else
                                 "strength" if kind in {"strength", "strength_power", "conditioning"} else
                                 "sparring" if kind == "sparring" else "training")
    safe["coach_exercises_editable"] = (
        fighter.allow_session_logging and fighter.health_consent and row.get("source") == "external"
        and str(row.get("logged_by_coach_id") or "") == fighter.coach.athlete_id
    )
    if not fighter.share_injuries:
        safe.pop("pain_after", None)
        if _is_health_session(row):
            safe["training_category"] = "training"
            safe["title"] = MASKED_TITLE
            safe["session_type"] = None
    return safe


class _RuntimePlanReads:
    """A store whose owner-scoped plan read carries the runtime brief only."""

    def __init__(self, store: AppStore):
        self._store = store

    def __getattr__(self, name: str) -> Any:
        return getattr(self._store, name)

    def get_plan_for_athlete(self, plan_id: str, athlete_id: str) -> dict[str, Any] | None:
        return self._store.get_plan_runtime_for_athlete(plan_id, athlete_id)


def resolve_connected_fighter(store: AppStore, coach: ProfileRecord, fighter_id: str) -> ConnectedFighter:
    connection = (store.get_accepted_coach_connection(coach.athlete_id, fighter_id)
                  if coach.role in {"coach", "admin"} and coach.access_status == "approved" else None)
    # Defend the boundary as well as the scoped query.
    if (not connection or connection.get("status") != "accepted"
            or str(connection.get("coach_id")) != coach.athlete_id
            or str(connection.get("athlete_id")) != fighter_id):
        raise HTTPException(status_code=404, detail="Fighter not found.")
    row = store.get_profile(fighter_id)
    athlete = _map_profile_row(row) if row else None
    if athlete is None or athlete.role != "athlete" or athlete.access_status != "approved":
        raise HTTPException(status_code=404, detail="Fighter not found.")
    health = evaluate_profile_compliance(athlete).health_consent_granted
    return ConnectedFighter(athlete, coach, health, health and connection.get("share_recovery") is True,
                            health and connection.get("share_injuries") is True,
                            health and connection.get("share_weight") is True,
                            connection.get("allow_session_logging") is True,
                            health and connection.get("share_media") is True)


def coach_session_record(store: AppStore, fighter: ConnectedFighter, source: Literal["unlxck", "external"],
                         entry_id: str, *, in_chat: bool = False, athlete_shared: bool = False) -> SessionDetails:
    athlete_id = fighter.profile.athlete_id
    share_injuries = fighter.share_injuries or (athlete_shared and fighter.health_consent)
    details = session_details(store, athlete_id, source, entry_id,
                              health_consent_granted=share_injuries, include_run_history=not in_chat)
    session = {"history_editable": False, "takeaway": "", "notes": None, "modification_reason": None}
    can_feedback = fighter.health_consent
    message = details.message
    blocks = details.blocks
    if not share_injuries:
        # Neither the title, an exercise name nor the notice may reveal
        # unshared rehab work, including inside a mixed strength session.
        blocks = [block for block in blocks if not _names_health(block.name)]
        message = None if blocks else MISSING_DETAILS
        row = store.get_session_completion_by_id(athlete_id, entry_id) if source == "unlxck" else None
        if source == "unlxck" and (row is None or _is_health_session(row)):
            can_feedback = False
        if (row and _is_health_session(row)) or _names_health(details.session.title):
            session.update(title=MASKED_TITLE, session_type=None)
    return details.model_copy(update={
        "coach_feedback_allowed": can_feedback and not in_chat,
        "session": details.session.model_copy(update=session),
        "blocks": [block.model_copy(update={"notes": None}) for block in blocks],
        "sparring": details.sparring.model_copy(update={"notes": None}) if details.sparring else None,
        "message": message,
    })


def build_coach_router(*, require_profile, get_store) -> APIRouter:
    router = APIRouter(tags=["coach"])

    def connected_fighter(athlete_id: UUID,
                          coach: ProfileRecord = Depends(require_profile),
                          store: AppStore = Depends(get_store)) -> ConnectedFighter:
        return resolve_connected_fighter(store, coach, str(athlete_id))

    def authored_plan(plan_id: UUID, fighter: ConnectedFighter = Depends(connected_fighter),
                      store: AppStore = Depends(get_store)):
        row = next((r for r in store.list_coach_plans(fighter.coach.athlete_id, fighter.profile.athlete_id)
                    if str(r['id']) == str(plan_id)), None)
        if not row:
            raise HTTPException(404, 'Plan not found.')
        return row

    @router.get('/api/coach/fighters/{athlete_id}/plans', response_model=list[CoachPlan])
    def coach_plans(fighter: ConnectedFighter = Depends(connected_fighter), store: AppStore = Depends(get_store)):
        return assignment_views(store, store.list_coach_plans(fighter.coach.athlete_id, fighter.profile.athlete_id))

    @router.post('/api/coach/fighters/{athlete_id}/plans', response_model=CoachPlan, status_code=201)
    def create_coach_plan(body: CustomPlanInput, request_id: UUID,
                          fighter: ConnectedFighter = Depends(connected_fighter), store: AppStore = Depends(get_store)):
        fields = coach_plan_fields(store, body, coach_id=fighter.coach.athlete_id)
        row = store.coach_plan_command(fighter.coach.athlete_id, fighter.profile.athlete_id, str(request_id), 'create', fields)
        return assignment_view(store, row)

    @router.get('/api/coach/fighters/{athlete_id}/plans/{plan_id}', response_model=CoachPlan)
    def read_coach_plan(row=Depends(authored_plan), store: AppStore = Depends(get_store)):
        return assignment_view(store, row)

    @router.put('/api/coach/fighters/{athlete_id}/plans/{plan_id}', response_model=CoachPlan)
    def edit_coach_plan(body: CustomPlanInput, row=Depends(authored_plan),
                        fighter: ConnectedFighter = Depends(connected_fighter), store: AppStore = Depends(get_store)):
        fields = coach_plan_fields(store, body, row, coach_id=fighter.coach.athlete_id)
        updated = store.coach_plan_command(fighter.coach.athlete_id, fighter.profile.athlete_id, row['id'], 'update', fields)
        return assignment_view(store, updated)

    @router.delete('/api/coach/fighters/{athlete_id}/plans/{plan_id}', status_code=204)
    def delete_coach_plan(row=Depends(authored_plan), fighter: ConnectedFighter = Depends(connected_fighter),
                          store: AppStore = Depends(get_store)):
        """Take a plan out of the coach's list.

        An unsent draft is deleted. A declined or superseded assignment is only
        hidden from the coach: the fighter's consent record and their own plan
        are theirs and stay. A pending plan is retracted first, and a plan the
        fighter is training on cannot be removed by the coach at all.
        """
        coach_id, fighter_id = fighter.coach.athlete_id, fighter.profile.athlete_id
        status = assignment_view(store, row)['assignment_status']
        if status == 'pending':
            raise HTTPException(409, 'Retract this plan before deleting it.')
        if status == 'active':
            raise HTTPException(409, "This fighter is training on this plan. Send a revised plan instead.")
        if status == 'draft':
            if not store.delete_coach_draft(coach_id, fighter_id, str(row['id'])):
                raise HTTPException(409, 'This plan was sent. Refresh and try again.')
        else:
            store.coach_plan_command(coach_id, fighter_id, row['id'], 'remove')
        return Response(status_code=204)

    @router.post('/api/coach/fighters/{athlete_id}/plans/{plan_id}/retract', response_model=CoachPlan)
    def retract_coach_plan(row=Depends(authored_plan), fighter: ConnectedFighter = Depends(connected_fighter),
                           store: AppStore = Depends(get_store)):
        """Take back a sent plan the fighter has not answered; it becomes a draft again."""
        if row.get('accepted_at') or row.get('declined_at'):
            raise HTTPException(409, 'The fighter has already answered this plan.')
        updated = store.coach_plan_command(fighter.coach.athlete_id, fighter.profile.athlete_id, row['id'], 'retract')
        return assignment_view(store, updated)

    @router.post('/api/coach/fighters/{athlete_id}/plans/{plan_id}/assign', response_model=CoachPlan)
    def assign_coach_plan(background_tasks: BackgroundTasks, row=Depends(authored_plan),
                          fighter: ConnectedFighter = Depends(connected_fighter),
                          store: AppStore = Depends(get_store)):
        # Recheck schedule, exercise availability and private attachments at send.
        fields = coach_plan_fields(store, saved_input(row), row, coach_id=fighter.coach.athlete_id)
        issues = schedule_issues(fields['sessions'])
        if issues:
            raise HTTPException(422, ' '.join(issues))
        updated = store.coach_plan_command(fighter.coach.athlete_id, fighter.profile.athlete_id, row['id'], 'assign')
        # Only the send that moves a draft out tells the fighter; a repeat is a no-op.
        if not row.get('assigned_at'):
            background_tasks.add_task(notify_fighter_of_plan, store, coach_id=fighter.coach.athlete_id,
                                      athlete_id=fighter.profile.athlete_id, plan=dict(updated))
        return assignment_view(store, updated)

    @router.get("/api/coach/fighters/{athlete_id}/training/attachments", response_model=list[TrainingAttachment])
    def fighter_attachments(source: AttachmentSource, target_id: UUID,
                            exercise_ref: str = Query(default="", max_length=200),
                            fighter: ConnectedFighter = Depends(connected_fighter),
                            store: AppStore = Depends(get_store)):
        """Files on one of the fighter's records. Photos, videos and voice notes
        can show an injury, so they follow the fighter's own media-sharing choice."""
        if not fighter.share_media:
            return []
        if source == "progress" and (str(target_id) != fighter.profile.athlete_id or exercise_ref):
            return []
        rows = store.list_training_attachments(fighter.profile.athlete_id, source, str(target_id), exercise_ref)
        return attachment_views(store, fighter.profile.athlete_id, rows, viewer_id=fighter.coach.athlete_id)

    @router.get("/api/coach/fighters/{athlete_id}/media", response_model=FighterMedia)
    def fighter_media(response: Response, fighter: ConnectedFighter = Depends(connected_fighter),
                      store: AppStore = Depends(get_store)):
        """The fighter's progress photos count and the latest records with files,
        so a coach can open them from the fighter's page. Empty unless shared."""
        response.headers.update(TRAINING_ATTACHMENT_NO_STORE)
        if not fighter.share_media:
            return FighterMedia(share_media=False)
        athlete_id = fighter.profile.athlete_id
        return FighterMedia(share_media=True, progress_count=store.count_progress_photos(athlete_id),
                            recent=store.recent_attachment_targets(athlete_id, limit=4))

    @router.get("/api/coach/fighters/{athlete_id}/training/attachments/{attachment_id}/play",
                response_model=TrainingAttachment)
    def fighter_attachment_play(attachment_id: UUID, response: Response,
                                fighter: ConnectedFighter = Depends(connected_fighter),
                                store: AppStore = Depends(get_store)):
        """A link for one file, issued only while the connection and the
        fighter's media sharing are both still on at this request."""
        response.headers.update(TRAINING_ATTACHMENT_NO_STORE)
        if not fighter.share_media:
            raise HTTPException(404, "File not available.")
        return playable(store, fighter.profile.athlete_id, attachment_id, viewer_id=fighter.coach.athlete_id)

    @router.post("/api/coach/fighters/{athlete_id}/training/attachments", response_model=TrainingAttachment,
                 status_code=201)
    def fighter_voice_note(body: CoachVoiceInput, fighter: ConnectedFighter = Depends(connected_fighter),
                           store: AppStore = Depends(get_store)):
        """Voice feedback from the coach on the fighter's record. The database
        checks again: voice only, live connection, health consent and media sharing."""
        if not fighter.share_media:
            raise HTTPException(404, "File not available.")
        row = attach_file(store, fighter.coach.athlete_id, fighter.profile.athlete_id, body.asset_id, body.source,
                          body.target_id, body.exercise_ref)
        views = attachment_views(store, fighter.profile.athlete_id, [row], viewer_id=fighter.coach.athlete_id)
        if not views:
            raise HTTPException(409, "That file is still being checked. Try again in a moment.")
        return views[0]

    @router.delete("/api/coach/fighters/{athlete_id}/training/attachments/{attachment_id}", status_code=204)
    def remove_fighter_voice_note(attachment_id: UUID, fighter: ConnectedFighter = Depends(connected_fighter),
                                  store: AppStore = Depends(get_store)):
        """A coach removes only what they added."""
        store.delete_authored_training_attachment(fighter.coach.athlete_id, fighter.profile.athlete_id,
                                                  str(attachment_id))
        return Response(status_code=204)

    @router.post('/api/coach/fighters/{athlete_id}/feedback/notify', status_code=202)
    def notify_feedback(body: FeedbackNotice, background_tasks: BackgroundTasks,
                        fighter: ConnectedFighter = Depends(connected_fighter),
                        store: AppStore = Depends(get_store)):
        """Tell the fighter about a note this coach has just saved.

        The note itself is written through the consent-checked database call.
        This only reads it back as this coach's own row, so a coach can never
        push about a note they did not write or a fighter they cannot see.
        """
        note = store.get_coach_feedback(athlete_id=fighter.profile.athlete_id, coach_id=fighter.coach.athlete_id,
                                        source=body.source, target_id=str(body.target_id),
                                        exercise_ref=body.exercise_ref)
        if not note:
            raise HTTPException(status_code=404, detail="Feedback not found.")
        background_tasks.add_task(notify_fighter_of_feedback, store, coach_id=fighter.coach.athlete_id,
                                  athlete_id=fighter.profile.athlete_id, feedback=dict(note))
        return Response(status_code=202)

    def writable_fighter(fighter: ConnectedFighter = Depends(connected_fighter)) -> ConnectedFighter:
        # The athlete's own logging needs this consent too; a coach cannot
        # collect training data the athlete has not agreed to have held.
        if not fighter.allow_session_logging:
            raise HTTPException(status_code=403, detail="This fighter has not allowed coach session logging.")
        if not fighter.health_consent:
            raise HTTPException(status_code=403, detail="This fighter has not allowed health-data use, so sessions can't be logged for them.")
        return fighter

    def coach_logged_session(entry_id: UUID,
                             fighter: ConnectedFighter = Depends(writable_fighter),
                             store: AppStore = Depends(get_store)) -> str:
        """A live session this coach entered for this fighter; nothing else is theirs to change."""
        row = store.get_external_training_session(fighter.profile.athlete_id, str(entry_id))
        if (not row or row.get("deleted_at") or str(row.get("athlete_id")) != fighter.profile.athlete_id
                or str(row.get("logged_by_coach_id") or "") != fighter.coach.athlete_id):
            raise HTTPException(status_code=404, detail="Training session not found.")
        return str(entry_id)

    @router.post("/api/coach/fighters/{athlete_id}/training/sessions", response_model=TrainingHistorySession, status_code=201)
    def log_fighter_training(body: ExternalTrainingCreate,
                             fighter: ConnectedFighter = Depends(writable_fighter),
                             store: AppStore = Depends(get_store)):
        return create_external_training(
            store, fighter.profile.athlete_id, fighter.profile.athlete_timezone, body,
            logged_by_coach=(fighter.coach.athlete_id, fighter.coach.full_name))

    @router.get("/api/coach/fighters/{athlete_id}/training/sessions/{entry_id}/exercises", response_model=ManualExerciseListResponse)
    def list_fighter_session_exercises(fighter: ConnectedFighter = Depends(writable_fighter),
                                       entry_id: str = Depends(coach_logged_session),
                                       store: AppStore = Depends(get_store)):
        return {"entries": list_session_exercises(store, fighter.profile.athlete_id, entry_id, health_consent_granted=True)}

    @router.put("/api/coach/fighters/{athlete_id}/training/sessions/{entry_id}/exercises/{exercise_entry_id}",
                response_model=ManualExerciseEntry)
    def save_fighter_session_exercise(exercise_entry_id: UUID, body: PerformedExerciseInput,
                                      fighter: ConnectedFighter = Depends(writable_fighter),
                                      entry_id: str = Depends(coach_logged_session),
                                      store: AppStore = Depends(get_store)):
        return save_session_exercise(store, fighter.profile.athlete_id, entry_id, str(exercise_entry_id), body)

    @router.delete("/api/coach/fighters/{athlete_id}/training/sessions/{entry_id}/exercises/{exercise_entry_id}", status_code=204)
    def remove_fighter_session_exercise(exercise_entry_id: UUID,
                                        fighter: ConnectedFighter = Depends(writable_fighter),
                                        entry_id: str = Depends(coach_logged_session),
                                        store: AppStore = Depends(get_store)):
        delete_session_exercise(store, fighter.profile.athlete_id, entry_id, str(exercise_entry_id))
        return Response(status_code=204)

    @router.get("/api/coach/fighters/{athlete_id}/training/history", response_model=CoachHistoryResponse)
    def fighter_training_history(before_day: date | None = None,
                                 limit: int = Query(default=200, ge=1, le=200),
                                 fighter: ConnectedFighter = Depends(connected_fighter),
                                 store: AppStore = Depends(get_store)):
        page = history_sessions(store, fighter.profile.athlete_id, limit=limit, before_day=before_day,
                                include_skipped=True)
        return {**page, "sessions": [_coach_row(row, fighter) for row in page["sessions"]]}

    @router.get("/api/coach/fighters/{athlete_id}/training/history/{source}/{entry_id}", response_model=SessionDetails)
    def fighter_session_details(source: Literal["unlxck", "external"], entry_id: UUID,
                                fighter: ConnectedFighter = Depends(connected_fighter),
                                store: AppStore = Depends(get_store)):
        return coach_session_record(store, fighter, source, str(entry_id))

    @router.get("/api/coach/fighters/{athlete_id}/weight", response_model=CoachFighterWeight)
    def fighter_weight(fighter: ConnectedFighter = Depends(connected_fighter),
                       store: AppStore = Depends(get_store)):
        if not fighter.share_weight:
            return CoachFighterWeight(shared=False)
        athlete = fighter.profile
        workspace = build_nutrition_workspace(profile=athlete,
                                              latest_intake_row=store.get_latest_intake(athlete.athlete_id),
                                              active_plan_fight_date=_active_plan_fight_date(store, athlete))
        return CoachFighterWeight(
            shared=True,
            cut_assessment=None if athlete.is_minor else CoachCutAssessment.model_validate(
                workspace.derived.model_dump()),
            current_weight_recorded_at=workspace.shared_camp_context.current_weight_recorded_at,
            entries=[entry.model_copy(update={"notes": None})
                     for entry in workspace.nutrition_monitoring.daily_bodyweight_log],
            current_weight_kg=workspace.shared_camp_context.current_weight_kg,
            # Under-18s have no weight-cut feature, so no target is shown for one.
            target_weight_kg=None if athlete.is_minor else workspace.shared_camp_context.target_weight_kg,
            rolling_7_day_average_weight=workspace.derived.rolling_7_day_average_weight,
            weekly_pace_kg=workspace.derived.weekly_pace_kg,
        )

    @router.get("/api/coach/fighters/{athlete_id}/injuries/rehab", response_model=CoachFighterInjuryRehab)
    def fighter_injury_rehab(fighter: ConnectedFighter = Depends(connected_fighter),
                             store: AppStore = Depends(get_store)):
        # Rehab stage is injury data: shown only while injuries are shared.
        if not fighter.share_injuries:
            return CoachFighterInjuryRehab(shared=False)
        return CoachFighterInjuryRehab(shared=True, injuries=[
            CoachInjuryRehabStage.model_validate(row)
            for row in coach_injury_rehab_stages(store, fighter.profile.athlete_id)])

    @router.get("/api/coach/fighters/{athlete_id}/training/plan", response_model=list[CoachPlannedSession])
    def fighter_plan(include_past: bool = False, fighter: ConnectedFighter = Depends(connected_fighter),
                     store: AppStore = Depends(get_store)):
        athlete = fighter.profile
        today = current_training_day(athlete_timezone=athlete.athlete_timezone)
        # Only the calendar is read here, so an eligible pointer is read with
        # the runtime brief (no candidate_pools), as the plan calendar does.
        # Every other outcome keeps the full resolution, auto-activation included.
        runtime = resolve_active_plan(_RuntimePlanReads(store), athlete.athlete_id,
                                      current_training_day=today, auto_activate=False)
        if runtime.source not in {"explicit", "read_failure"}:
            runtime = resolve_active_plan(store, athlete.athlete_id, current_training_day=today)
        if runtime.source == "read_failure":
            raise HTTPException(503, "Training schedule unavailable. Please retry.")
        plan = runtime.plan
        if not plan:
            return []
        structured = plan.get("structured_plan")
        if not isinstance(structured, Mapping):
            return []
        projected, _ = project_open_structured_plan(plan, structured, current_training_day=today.isoformat())
        result = {}
        for week in projected.get("weeks") or []:
            for day in week.get("days") or []:
                iso = str(day.get("date") or "")[:10]
                if not include_past and iso < today.isoformat():
                    continue
                try:
                    date.fromisoformat(iso)
                except ValueError:
                    continue
                for session in day.get("sessions") or []:
                    session_id = str(session.get("session_id") or "")
                    if not session_id:
                        continue
                    blocks = [b for b in session.get("blocks") or [] if isinstance(b, Mapping)]
                    health = (session.get("session_type") in HEALTH_SESSION_TYPES
                              or _names_health(session.get("title"))
                              or any(b.get("block_type") == "rehab" for b in blocks))
                    if not fighter.share_injuries and health:
                        continue
                    safe_blocks = [_exercise(b, None, False) for b in blocks
                                   if fighter.share_injuries or not _names_health(b.get("display_name"))]
                    result[(iso, session_id)] = CoachPlannedSession(
                        id=session_id, plan_id=str(plan["id"]), day=iso,
                        title=str(session.get("title") or "Programme session"),
                        type=str(session.get("session_type") or "training"), blocks=safe_blocks)
        return sorted(result.values(), key=lambda row: (row.day, row.id))

    return router
