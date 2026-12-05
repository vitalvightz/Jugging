"""Programming choices for the existing undated development block."""

from collections import Counter
from copy import deepcopy
import json
import re

from .config import conditioning_dose_active_work_seconds, conditioning_dose_minutes
from .exercise_coaching import easier_rejection
from .exercise_identity import normalize_exercise_key
from .goal_preservation import dose_volume, refresh_goal_evidence_after_composition
from .prescription_resolver import athlete_dose_state, resolve_strength_slot_prescription
from .session_composition import (
    _candidate_records, _is_low_load_support_role, _meets_low_load_support_contract,
    _prescription_total_reps,
    _refresh_stress_stamps, _realised_load_conflicts, assignment_from_slot,
    conditioning_assignment_from_slot, realised_role_stress,
)
from .stage1_handoff_integrity import enforce_handoff_integrity
from .tactical_watch_library import declared_tactical_style_labels
from .training_context import normalize_athlete_equipment_list, normalize_equipment_list
from .working_dose import working_dose

AUTHORITY = "validated_open_programme"
# Only these unambiguous dose forms can be scaled without changing the method,
# work interval, effort, tempo, side rules, or minimum recovery.
_COUNT = re.compile(r"^(\d+)(?=\s*x\s*\d)", re.I)
_CONTINUOUS = re.compile(r"^(\d+)(?=\s*min(?:utes?)?\s+continuous\b)", re.I)


def _dose_options(member, dose, *, editable):
    yield member, dose
    if not editable:
        return
    count = _COUNT.match(dose)
    continuous = _CONTINUOUS.match(dose)
    match = count or continuous
    if not match:
        return
    full = int(match[1])
    # Up to one third less work. Longer blocks are reduced by minutes while
    # short set/round prescriptions can shed one set. Single bouts stay intact.
    step = max(1, full // 3) if continuous else 1
    if full <= step:
        return
    reduced = full - step
    updated = {
        **member, "effective_prescription": f"{reduced}{dose[match.end():]}",
    }
    if continuous:
        updated.update(duration_min=reduced, total_minutes=reduced, duration=updated["effective_prescription"])
    elif member.get("slot_group") == "conditioning_slots":
        updated.update(rounds=reduced, effective_rounds=reduced)
    yield updated, updated["effective_prescription"]


def _stress_within(role, members):
    before = realised_role_stress(role)
    after = realised_role_stress({
        **role, "selected_exercise_assignments": members, "effective_strength_prescriptions": [],
    })
    return before is not None and after is not None and (
        after.systemic <= before.systemic
        and after.neural_mechanical <= before.neural_mechanical
        and after.regions <= before.regions
    )


def _conditioning_within(before, after):
    for measure in (conditioning_dose_minutes, conditioning_dose_active_work_seconds):
        cap, value = measure(before), measure(after)
        if cap is None or value is None or value > cap:
            return False
    # Guard differently priced modalities even if their active minutes match.
    try:
        return (
            float(after["rpe"]) <= float(before["rpe"])
            and float(after.get("rest_sec") or 0) >= float(before.get("rest_sec") or 0)
            and float(after.get("work_sec") or 0) <= float(before.get("work_sec") or 0)
        )
    except (KeyError, TypeError, ValueError):
        return False


def build_open_programming(block, *, slots):
    """Offer scored slot candidates under each appointment's realised ceiling."""
    from .stage2_payload import _slot_sport_allowed

    athlete = block.get("athlete_snapshot") or {}
    if not athlete or len(block["weekly_role_map"].get("weeks") or []) != 4:
        return None
    readiness = athlete_dose_state(athlete)
    if readiness["aggressive_weight_cut"] or readiness["injury_restricted"]:
        return None
    restrictive = any(readiness.values())
    equipment = set(normalize_athlete_equipment_list(athlete.get("equipment") or [])) | {"bodyweight"}
    by_group = {}
    for group in ("strength_slots", "conditioning_slots"):
        by_group[group] = [
            {**slot, "selected": option, "slot_id": slot["slot_id"] + suffix}
            for slot in slots.get(group) or []
            for suffix, option in [
                ("", slot.get("selected") or {}),
                *((f":alternate:{i}", alt) for i, alt in enumerate(slot.get("alternates") or [])),
            ]
            if slot.get("slot_id")
            if option.get("name") and option.get("source") in {"exercise_bank", "conditioning_bank"}
            and (option.get("universally_available")
                 or set(normalize_equipment_list(option.get("required_equipment") or [])) <= equipment)
            # Older bank rows such as Lateral Box Push-Off say bodyweight
            # even though the named movement needs a box to execute.
            and ("box" in equipment or not re.search(r"\bbox\b", option["name"], re.I))
            and _slot_sport_allowed({**slot, "selected": option}, {"athlete_model": athlete})
        ]

    strength = {record["name"]: record for record in _candidate_records(by_group["strength_slots"])}
    catalog, catalog_keys, appointments = {}, {}, {}
    for week_index, week in enumerate(block["weekly_role_map"]["weeks"], 1):
        for role_index, role in enumerate(week.get("session_roles") or []):
            category = role.get("category")
            if (category not in {"strength", "conditioning"} or role.get("coach_owned")
                    or role.get("render_mandatory") is False):
                continue
            members = role.get("selected_exercise_assignments") or []
            if not members:
                continue
            priced = {(item.get("slot_id"), item.get("name")): item["effective_prescription"]
                      for item in role.get("effective_strength_prescriptions") or []}
            lines = []
            used_names = {m["name"] for m in members}
            baseline_members = [{**m, "effective_prescription": priced.get((m.get("slot_id"), m["name"]))
                                 or m.get("effective_prescription") or m.get("base_prescription")} for m in members]
            for member in members:
                name, slot_id = member["name"], member.get("slot_id")
                dose = priced.get((slot_id, name)) or member.get("effective_prescription") or member.get("base_prescription")
                if not dose:
                    break
                group = member.get("slot_group")
                editable = (
                    group == f"{category}_slots"
                    and not member.get("embedded_support") and not member.get("component_group")
                    and not role.get("strength_dose_cap") and not role.get("pre_hard_contact_managed_stress")
                    and not role.get("handoff_integrity")
                )
                choices = []
                related = by_group.get(group) or []
                original = next((slot for slot in related if slot["selected"]["name"] == name), {})
                baseline = {**member, "effective_prescription": dose}
                proposals = [(baseline, original.get("selected") or {}, dose, editable)]
                if editable and not restrictive and original and not (
                    (role.get("strength_composition_policy") or {}).get("pressure")
                    or (role.get("conditioning_composition_policy") or {}).get("hard_sparring_adjacent")
                ):
                    seen_options = set(used_names)
                    for slot in related:
                        option = slot["selected"]
                        if option["name"] in seen_options:
                            continue
                        if category == "strength":
                            current, alternate = strength[name], strength[option["name"]]
                            if (current["support_only"] != alternate["support_only"]
                                    or not current["families"] <= alternate["families"]
                                    or not current["adaptations"].intersection(alternate["adaptations"])):
                                continue
                            candidate = assignment_from_slot("GPP", group, slot)
                            candidate_dose = resolve_strength_slot_prescription(
                                role=role, slot=slot,
                            )["effective_prescription"]
                            if dose_volume(candidate_dose)["unit"] != dose_volume(dose)["unit"]:
                                continue
                        else:
                            if slot.get("role") != original.get("role"):
                                continue
                            if _is_low_load_support_role(role) and not _meets_low_load_support_contract(
                                role, option.get("selection_metadata") or {},
                            ):
                                continue
                            candidate = conditioning_assignment_from_slot("GPP", slot, option)
                            candidate_dose = candidate["effective_prescription"]
                            if not _conditioning_within(baseline, candidate):
                                continue
                        candidate = {**candidate, "effective_prescription": candidate_dose}
                        proposals.append((candidate, option, candidate_dose, True))
                        seen_options.add(option["name"])
                    if category == "strength" and _COUNT.match(dose):
                        authored = original["selected"].get("prescription")
                        development = working_dose(authored, development=True)
                        if development != dose and _COUNT.match(development) and working_dose(authored) == dose:
                            # Explore the reviewed rep range without adding
                            # sets or changing the effort and recovery terms.
                            start = _COUNT.match(development).end()
                            model = re.match(r"\s*x\s*(\d+)\b", development[start:])
                            current = re.match(r"\s*x\s*(\d+)\b", dose[_COUNT.match(dose).end():])
                            if model and current and model[1] != current[1]:
                                end = _COUNT.match(dose).end()
                                revised = dose[:end] + re.sub(r"^(\s*x\s*)\d+", lambda m: m[1] + model[1], dose[end:], count=1)
                                proposals.append(({**baseline, "effective_prescription": revised}, original["selected"], revised, False))
                for proposed, option, proposed_dose, scalable in proposals:
                    for assignment, exact in _dose_options(proposed, proposed_dose, editable=scalable):
                        if (assignment["name"] != name and category == "strength"
                                and (not _prescription_total_reps(exact)
                                     or _prescription_total_reps(exact) > _prescription_total_reps(dose))):
                            continue
                        if assignment is not baseline and not _stress_within(
                            role, [m if m["name"] != name else assignment for m in baseline_members],
                        ):
                            continue
                        identity = (assignment["name"], exact, assignment.get("slot_id"))
                        if identity not in catalog_keys:
                            key = str(len(catalog) + 1)
                            catalog_keys[identity] = key
                            record = strength.get(assignment["name"], {})
                            metadata = option.get("selection_metadata") or {}
                            catalog[key] = {
                                "assignment": assignment,
                                "families": sorted(record.get("families", set()) - {"support"}),
                                "hint": {
                                    **{field: option[field] for field in (
                                        "required_equipment", "quality_class", "why",
                                    ) if option.get(field)},
                                    **{field: metadata[field] for field in (
                                        "primary_adaptation", "impact_cost", "eccentric_cost", "cns_load",
                                    ) if metadata.get(field) not in (None, "", "unknown")},
                                },
                            }
                        key = catalog_keys[identity]
                        if key not in choices:
                            choices.append(key)
                            used_names.add(assignment["name"])
                lines.append(choices)
            if len(lines) == len(members):
                appointments[f"{week_index}.{role_index + 1}"] = lines

    if not any(len(line) > 1 for lines in appointments.values() for line in lines):
        return None
    return {
        "weekly_role_map": block["weekly_role_map"],
        "calendar_model": {key: block["athlete_snapshot"][key]
                           for key in ("days_until_fight", "phase_weeks", "open_block_horizon_days")},
        "goal_preservation_version": block["goal_preservation_version"],
        "priority_focus": block.get("priority_focus"),
        "goal_preservation": block.get("goal_preservation") or [],
        "compressed_priorities": block.get("compressed_priorities") or {},
        "choices": catalog, "appointments": appointments,
    }


def open_programming_prompt(brief):
    data = brief["open_programming"]
    spec = brief["open_plan_spec"]
    athlete = brief["athlete_snapshot"]
    card = {
        "athlete": {field: athlete[field] for field in (
            "sport", "status", "competitive_maturity", "total_bouts", "rounds_format", "stance",
            "fatigue", "readiness_flags", "readiness_evidence", "training_workload_context",
            "training_preference", "equipment", "training_frequency",
        ) if athlete.get(field)},
        "tactical_styles": declared_tactical_style_labels(athlete),
        "priorities": brief.get("priority_focus"),
        "training_days": (spec.get("weekly_template") or {}).get("training_days"),
        "goal_status": [{k: row[k] for k in ("goal", "priority", "state")} for row in spec.get("goal_coverage") or []],
        "appointments": {},
        "locked_schedule": [],
        "choices": {},
        "bank_guidance": {},
    }
    for week_number, week in enumerate(data["weekly_role_map"]["weeks"], 1):
        for index, role in enumerate(week["session_roles"], 1):
            key = f"{week_number}.{index}"
            label = role.get("athlete_facing_label") or role.get("role_key")
            day = role.get("scheduled_day_hint") or role.get("real_weekday")
            if key in data["appointments"]:
                family_limit = (role.get("strength_composition_policy") or {}).get("major_family_limit")
                card["appointments"][key] = {"day": day, "label": label, "groups": data["appointments"][key]}
                if family_limit:
                    card["appointments"][key]["movement_family_limit"] = family_limit
            elif day and (role.get("coach_owned") or role.get("category") in {"sparring", "technical"}):
                card["locked_schedule"].append([week_number, day, label])
    for key, row in data["choices"].items():
        item = row["assignment"]
        name = item["name"]
        card["choices"][key] = [name, item["effective_prescription"]]
        if name not in card["bank_guidance"]:
            card["bank_guidance"][name] = {
                **row["hint"], **({"families": row["families"]} if row["families"] else {}),
                **({"coaching": item["coaching_notes"]} if item.get("coaching_notes") else {}),
            }
    return """You are UNLXCK's head performance coach. Programme a renewable four-week block.
Use the athlete's primary goal and limiter to choose the emphasis and explain the trade-offs.
Appointments and coach-led work are fixed. Each appointment lists one group of eligible
candidates per exercise position. The first ID in a group is Stage 1's recommendation.
Select one ID from each group, and order the selected IDs for session quality.
Any movement_family_limit caps how many chosen exercises may share a family.
Do not repeat an exercise. To keep a protected stimulus, use the baseline where unsure.
Keep good recommendations. Choose a bank alternative or change the working dose where it
serves the athlete. Place demanding work early within a session and preserve recovery
for skill and contact. Build from a repeatable baseline and progress, maintain or
reduce dose based on readiness and clean execution. No mandatory escalation or deload.
Do not add work, change any listed dose, move dates, prescribe contact or provide
medical, weight-cut or nutrition advice. Keep every coaching field qualitative,
with no numbers or new prescriptions. Use the exact approved IDs, never exercise names
in place of IDs. Send a single JSON object. Include every appointment key even when its
baseline is appropriate. Include coaching for every chosen ID (identical exercise names
may share the same coaching entry, keyed by the exact exercise name). Each coaching
field is a single plain-text sentence. Easier should scale the same drill qualitatively,
without an added exercise, dose or equipment. Stop should give an observable quality or
symptom threshold. Week notes should include a readiness condition and what to assess,
without prescribing extra work or naming a substitute.

Shape:
{"sessions":{"1.3":["2","5"]},"coaching":{"Exercise name":{"how":"...","cue":"...","purpose":"...","easier":"...","stop":"..."}},"summary":"...","weeks":["...","...","...","..."],"reassess":"..."}

ATHLETE AND PERMITTED CHOICES
""" + json.dumps(card, ensure_ascii=False, separators=(",", ":"))


def authorize_open_programme(brief, text):
    """Validate choices transactionally before projecting the approved programme."""
    proposal = json.loads(text)
    data = deepcopy(brief["open_programming"])
    sessions = proposal.get("sessions") if isinstance(proposal, dict) else None
    if not isinstance(sessions, dict) or sessions.keys() != data["appointments"].keys():
        raise ValueError("Expected choices for each scheduled programming appointment.")
    role_map = data["weekly_role_map"]
    block = {**data, "athlete_snapshot": {**deepcopy(brief["athlete_snapshot"]), **data["calendar_model"]},
             "candidate_pools": brief["candidate_pools"], "computed_support": brief.get("computed_support")}
    refresh_goal_evidence_after_composition(block)
    before = _missing_goal_exposures(block)
    baseline_roles = _refresh_stress_stamps(role_map)
    prior_conflicts = {(id(role), decision.reason_code)
                       for role, _, decision in _realised_load_conflicts(role_map, baseline_roles)}
    for key, groups in data["appointments"].items():
        selected = sessions[key]
        if (not isinstance(selected, list) or len(selected) != len(groups)
                or any(not isinstance(choice, str) for choice in selected)
                or len(set(selected)) != len(selected)
                or any(sum(choice in group for choice in selected) != 1 for group in groups)
                or any(sum(choice in group for group in groups) != 1 for choice in selected)):
            raise ValueError(f"Choices outside eligible membership for appointment {key}.")
        week, index = map(int, key.split("."))
        role = role_map["weeks"][week - 1]["session_roles"][index - 1]
        members = [data["choices"][choice]["assignment"] for choice in selected]
        if len({normalize_exercise_key(m["name"]) for m in members}) != len(members):
            raise ValueError(f"Duplicate exercise in appointment {key}.")
        if selected != [group[0] for group in groups] and not _stress_within(role, members):
            raise ValueError(f"Combined workload exceeds appointment {key}'s envelope.")
        baseline = [group[0] for group in groups]
        if selected == baseline:
            continue
        limit = (role.get("strength_composition_policy") or {}).get("major_family_limit")
        if isinstance(limit, int):
            previous = Counter(family for choice in baseline for family in data["choices"][choice]["families"])
            proposed = Counter(family for choice in selected for family in data["choices"][choice]["families"])
            if any(count > max(limit, previous[family]) for family, count in proposed.items()):
                raise ValueError(f"Selected exercises concentrate too much work in one movement family at {key}.")
        existing = {(item.get("slot_id"), item.get("name")): item
                    for item in role.get("effective_strength_prescriptions") or []}
        resolved = []
        for item in members:
            if item["slot_group"] != "strength_slots":
                continue
            original = existing.get((item.get("slot_id"), item["name"])) or {}
            if original.get("effective_prescription") == item["effective_prescription"]:
                resolved.append(original)
            else:
                resolved.append({
                    **{key: item[key] for key in ("slot_id", "name", "effective_prescription")},
                    "dose_authority": AUTHORITY,
                })
        role.update(selected_exercise_assignments=members, effective_strength_prescriptions=resolved)

    stamped = _refresh_stress_stamps(role_map)
    if any((id(role), decision.reason_code) not in prior_conflicts
           for role, _, decision in _realised_load_conflicts(role_map, stamped)):
        raise ValueError("Selected work conflicts with the protected calendar workload.")
    inspected = deepcopy(role_map)
    if enforce_handoff_integrity(inspected) or inspected != role_map:
        raise ValueError("Selected work conflicts with the same-day workload limit.")

    from .stage2_payload import _project_open_development_block, _project_open_goal_coverage
    refresh_goal_evidence_after_composition(block)
    if _missing_goal_exposures(block) - before:
        raise ValueError("Selected work loses a protected goal exposure.")
    programmed = _project_open_development_block(block)
    programmed["authority"] = AUTHORITY
    notes = proposal.get("weeks")
    if not isinstance(notes, list) or len(notes) != len(programmed["weeks"]):
        raise ValueError("Expected one coaching focus per week.")
    for week, note in zip(programmed["weeks"], notes):
        week["focus"] = _plain(note)
    spec = {**brief["open_plan_spec"], "weekly_session_plan": programmed,
            "goal_coverage": _project_open_goal_coverage(block)}
    # Week intent now comes from the approved choices rather than the generic
    # escalation template and the Stage 1 render instructions.
    spec.pop("render_rules", None)
    spec.pop("development_block", None)
    spec["tactical_watch"] = deepcopy(spec["tactical_watch"])
    for entry in spec["tactical_watch"]["weekly_rotation"]:
        sessions = programmed["weeks"][entry["week"] - 1]["sessions"]
        if sessions:
            host = next((session for session in sessions if session.get("exercises")), sessions[0])
            entry["weekday"] = host["weekday"]
    approved = {key: value for key, value in brief.items() if key != "open_programming"}
    approved["open_plan_spec"] = spec
    return approved, _render_programme(spec, proposal)


def _missing_goal_exposures(block):
    return Counter((item["goal"], json.dumps(row, sort_keys=True))
                   for item in block["goal_preservation"] for row in item.get("missing_coverage") or [])


def _plain(value):
    # Keep responses inside their designated coaching lines and headings.
    if (not isinstance(value, str) or not value.strip()
            or re.search(r"[\r\n<>]|\bD-\d|\b(?:GPP|SPP|TAPER)\b", value, re.I)):
        raise ValueError("Expected plain, undated coaching text.")
    return value.strip()


def open_card_rows(spec):
    """Canonical weekly headings, appointments, bank work and locked support."""
    watches = {entry["week"]: entry for entry in spec["tactical_watch"]["weekly_rotation"]}
    for week in spec["weekly_session_plan"]["weeks"]:
        number = week["week"]
        yield f"### Week {number}", None
        for session in week["sessions"]:
            yield f"#### {session['weekday']}: {session['label']}", None
            if session.get("display_text"):
                for line in session["display_text"].splitlines():
                    if line.strip():
                        yield line, None
            for item in session.get("exercises") or []:
                yield f"- {item['name']}: {item['prescription']}", item["name"]
        watch = watches.get(number) or {}
        if watch.get("weekday"):
            yield f"#### {watch['weekday']}: {watch['label']}", None
            for line in watch["display_text"].splitlines():
                if line.strip():
                    yield line, None


def _render_programme(spec, proposal):
    coaching = proposal.get("coaching")
    if not isinstance(coaching, dict):
        raise ValueError("Expected exercise coaching.")
    weeks = spec["weekly_session_plan"]["weeks"]
    rhythm = [f"- {item['weekday']} · {item['label']}"
              for item in spec["weekly_session_plan"]["weeks"][0]["sessions"]]
    cards = []
    for line, name in open_card_rows(spec):
        cards.append(line)
        if name is None:
            continue
        notes = coaching.get(name)
        if not isinstance(notes, dict):
            raise ValueError("Missing exercise coaching.")
        for field in ("how", "cue", "purpose", "easier", "stop"):
            wording = _plain(notes.get(field))
            if easier_rejection(wording, {}, {}, {}):
                raise ValueError("Coaching guidance must preserve the prescribed dose and stopping rules.")
            cards.append(f"{field.title()}: {wording}")
    return "\n".join([
        "# Open Training Plan", "", "## Immediate Coach Summary", _plain(proposal.get("summary")),
        "", "## Weekly Rhythm", *rhythm, "", "## Session Cards", *cards, "",
        "## 4-Week Development Block", *[f"- Week {week['week']}: {week['focus']}" for week in weeks],
        "", "## 4-Week Reassessment Gate", _plain(proposal.get("reassess")),
    ])
