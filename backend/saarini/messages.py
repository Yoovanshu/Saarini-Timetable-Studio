"""All user-facing backend text in one place, so wording can change without code changes.

Depends on: nothing. Use `msg(key, **kwargs)` to format a message.
"""

from __future__ import annotations

MESSAGES: dict[str, str] = {
    # generic
    "not_found": "We couldn't find that {thing}. It may have been deleted.",
    "version_published": "A published timetable can't be edited. Choose Restore as new draft to make changes.",
    "version_delete_published": "A published timetable can't be deleted.",
    "placement_day": "That day isn't a teaching day this term.",
    "placement_period": "That time doesn't fit: the session runs past the last period.",
    "placement_hall": "That hall doesn't exist.",
    "placement_session": "That session doesn't belong to this term.",
    "placement_locked": "This session is locked in place. Unlock it before moving it.",
    "version_name_taken": 'A timetable called "{name}" already exists for this term.',
    "ack_clash": "Clashes can't be accepted. Fix them, or place the session somewhere else.",
    "ack_unknown": "That warning no longer applies, so there is nothing to accept.",
    "rule_type": "Choose what the rule is about.",
    "rule_scope": "This kind of rule can't apply to that. Choose who it applies to again.",
    "rule_scope_empty": "Choose at least one class, programme or course for this rule.",
    "rule_window": "Choose a start and end period, with the start before the end.",
    "rule_periods": "Choose at least one period.",
    "rule_number": "Choose a number of periods within the day.",
    "teacher_run_max_low": "A limit of 1 in a row would leave every double class unplaced. Use 2 or more, or 0 to switch it off.",
    "rule_building": "Choose a building.",
    "rule_halls": "Choose at least one hall.",
    "ts_mba_rules": "Standard MBA rules: {n} added",
    "ts_mba_rules_have": "Standard MBA rules: already there",
    "rule_soft_only": "This rule can only be a preference (Low to Very high), not a must.",
    "rule_balance": "Choose between 1 and 8 periods.",
    "sync_batches": "Choose at least two batches from this term.",
    "solver_busy": "A timetable is already being generated for this term. Wait for it, or stop it first.",
    "solver_failed": "Generating stopped because of an unexpected problem. Your timetables are unchanged. Try again.",
    "solver_crashed": "Generating stopped unexpectedly. Your timetables are unchanged. Try again.",
    "solver_no_solution": "Saarini could not build a timetable in the time you chose. Choose Standard or Thorough, or fix the problems listed under Readiness on Home.",
    "solver_save_failed": "The timetable was generated but couldn't be saved. Try again.",
    "generated_name": "Generated {n}",
    "generated_audit": "Generated {name}: {placed} of {total} sessions placed",
    "export_empty": "There is nothing to export yet: place some sessions first, or choose other views.",
    "term_archived": "This term is archived, so it can only be viewed and exported. Make it active again to change it.",
    "review_kind": "That kind of item can't be confirmed.",
    "publish_not_draft": "Only a draft can be published.",
    "compare_terms": "These two timetables belong to different terms, so they can't be compared.",
    "notice_empty": "Nothing changed between these two timetables, so there is no notice to make.",
    "conflict_rev": "Someone else changed this. Reload to see their version.",
    "integrity": "This change clashes with other saved data (for example, a duplicate name).",
    "validation": "Some details need fixing: {detail}",
    "validation_summary": "Some details need fixing. Check the highlighted fields.",
    "bad_origin": "This request came from another website, so it was blocked.",
    "bad_host": "Saarini only answers requests that come from this computer.",
    # backups
    "restore_confirm": "Type RESTORE to confirm.",
    "backup_invalid": "That file isn't a Saarini backup, or it's damaged.",
    # terms
    "time_grid_invalid": "The time grid needs fixing: {detail}",
    "term_parity_mismatch": "A term that starts in July is an odd term (Semesters I and III); one that starts in January is an even term (II and IV).",
    "teaching_days_empty": "Choose at least one teaching day.",
    # health / debug
    "solver_selftest_ok": "Timetable generating works on this computer.",
    "solver_selftest_failed": "Timetable generating could not run: {error}",
    # validator: clashes (spec 9.1)
    "v_unplaced": "{session} isn't placed yet.",
    "v_bad_day": "{session} is on {day}, which isn't a teaching day this term.",
    "v_bad_span": "{session} doesn't fit at {when}: it runs past the last period or across lunch.",
    "v_teacher": "{teacher} has two classes at once: {a} and {b} ({when}).",
    "v_students": "{cohorts} students have two classes at once: {a} and {b} ({when}). About {n} students are affected.",
    "v_hall": "{hall} is booked twice: {a} and {b} ({when}).",
    "v_capacity": "{session} has {n} students, but {hall} seats {seats}.",
    "v_features": "{session} needs {features}, which {hall} doesn't have.",
    "v_hall_unavailable": "{hall} isn't available at {when}, but {session} is there.",
    "v_teacher_unavailable": "{teacher} isn't available at {when}, but teaches {session} then.",
    "v_teacher_important": "{teacher} is marked Important and asked for other times than {when}, but teaches {session} then.",
    "v_dept_unavailable": "Nothing may be scheduled at {when} (department time), but {session} is there.",
    "v_class_unavailable": "{cohorts} isn't available at {when}, but has {session} then.",
    "v_pin": "{session} has a fixed time of {fixed}, but is placed at {when}. Move it back, or change the fixed time under Who teaches what.",
    "v_hall_lock": "{session} must be in {fixed}, but is in {hall}. Move it back to {fixed}.",
    "v_window_must": "{cohorts} must be taught between {first} and {last}, but {session} is at {when}.",
    "v_teacher_week_must": "{teacher} teaches {n} periods a week; the limit is {max}.",
    "v_teacher_day_must": "{teacher} teaches {n} periods on {day}; the limit is {max}.",
    "v_teacher_run_must": "{teacher} teaches {n} periods in a row on {day}; the limit is {max}.",
    "v_teacher_days_must": "{teacher} teaches on {n} days; the limit is {max}.",
    # validator: warnings and notes (spec 9.3)
    "v_no_hall": "{session} has no hall yet.",
    "v_window": "{cohorts} prefers classes between {first} and {last}, but {session} is at {when}.",
    "v_teacher_avoid": "{teacher} asked to avoid {when}, but teaches {session} then.",
    "v_reserved_hall": "{hall} is kept for tutorials, but {session} is there.",
    "v_reserved_class": (
        "{hall} is kept for extra tutorials of the 1-year class, but {session} is there."
    ),
    "v_reserved_teacher": "{teacher} does not teach in {hall}, but teaches {session} there.",
    "v_reserved_no_teacher": (
        "{session} has no teacher yet, but only teachers who are allowed teach in {hall}."
    ),
    "v_activity_hall": "{hall} is kept free for student activities at {when}, but {session} is there.",
    "v_teacher_week": "{teacher} teaches {n} periods a week; they asked for at most {max}.",
    "v_teacher_day": "{teacher} teaches {n} periods on {day}; they asked for at most {max}.",
    "v_teacher_run": "{teacher} teaches {n} periods in a row on {day}; they asked for at most {max}.",
    "v_teacher_days": "{teacher} teaches on {n} days; they asked for at most {max}.",
    "v_teacher_gap": "{teacher} has {n} free {periods} between classes on {day}.",
    "v_teacher_wait": (
        "{teacher} waits {n} free {periods} between classes on {day}; the limit is {max}."
    ),
    "v_teacher_run_hard": (
        "{teacher} would teach {n} periods in a row on {day} (the limit is {max})."
    ),
    "v_teacher_break": (
        "{teacher} teaches {n} periods in a row on {day}; a break is better after {max}."
    ),
    "v_teacher_day_soft": (
        "{teacher} teaches {n} periods on {day}; more than {max} in a day is a lot."
    ),
    "v_teacher_building": "{teacher} moves from {from_b} to {to_b} between {a} and {b} on {day}.",
    "v_class_gap": "{cohorts} has {n} free {periods} between classes on {day}.",
    "v_class_wait": (
        "{cohorts} waits {n} free {periods} between classes on {day}; the limit is {max}."
    ),
    "v_class_day": "{cohorts} has {n} periods on {day}; the class limit is {max}.",
    "v_class_run": "{cohorts} has {n} periods in a row on {day}; the class limit is {max}.",
    "v_class_building": "{cohorts} moves from {from_b} to {to_b} between {a} and {b} on {day}.",
    "v_spread": "{batch} has {n} sessions on {day}. It is better to put them on different days.",
    "v_period_pair": "{session} runs across a short break ({when}).",
    "v_chain": "{label} batches should run back to back in the same hall, but they don't on {day}.",
    "v_chain_split": "{label} batches should run back to back in the same hall, but they are on different days.",
    "v_one_hall": "{cohorts} uses {n} different halls during the week; one hall would be better.",
    "v_balance_days": (
        "{cohorts} has only {n} {periods} on {day}; at least {min} on every teaching day is better."
    ),
    "v_same_hall": "{batch} uses {n} different halls during the week.",
    "v_preferred_hall": "{session} is in {hall}, not one of its preferred halls.",
    "v_group_size": "{session} has {n} students, above the limit of {max}. Open Tutorial groups (Who teaches what) and press Build groups.",
    "v_cabin_grey": "{session} ({n} students) is in a cabin. A free hall would suit it better.",
    "v_tutorial_teacher": "{session} has the same teacher as the lecture of the same course.",
    "g_no_numbers": "Add the student numbers for {cls}.",
    "g_other_groups": (
        "{cls} has groups that were made by hand, so groups for this subject cannot be made "
        "automatically. Set its tutorial or practical groups in Who teaches what."
    ),
    "g_no_strength": "Give {code} a number of students.",
    "g_no_codes": "{cls}: section {section} has no student codes yet.",
    "electives_no_data": (
        "{cls}: the electives have no student numbers yet. They never overlap a compulsory "
        "course of the class, but two electives may share a time: add the students' choices or "
        "subject totals to keep chosen electives apart and to get tutorials and practicals."
    ),
    # the on-screen course plan (a row the plan cannot change is a hand-made offering)
    "plan_manual_classes": "Shared with a class outside this group of classes. Change it in Who teaches what.",
    "plan_manual_shape": "The classes of this subject are set up differently from each other. Change it in Who teaches what.",
    "plan_manual_groups": "Its tutorial or practical groups were made by hand. Change it in Who teaches what.",
    "plan_manual_lecture": "Its lecture groups were set up by hand. Change it in Who teaches what.",
    "plan_manual_guard": "This subject is set up by hand in Who teaches what, so the course plan leaves it alone. Change it there.",
    "plan_pick_course": "Choose a subject, or give the name of a new one.",
    "plan_course_gone": "That subject is no longer in the Courses list.",
    "plan_course_mixed": "More than one course has this name. Give the courses different codes first.",
    "plan_class_outside": "That class does not sit with the others in this plan.",
    "plan_new_exists": "A course with this code or name already exists. Choose it from the list instead.",
    "plan_new_repeats": "This new course is listed twice.",
    "plan_new_type": "Choose a course type from Settings > Lists.",
    "plan_import_name": "Subjects chosen on screen",
    "plan_blocked": "Some rows have problems. Fix them, or choose to skip them.",
    "plan_stale": "Someone else changed this subject. Close this window and open it again.",
    "plan_class_has_course": "This class already has this course. Change it in Who teaches what.",
    "plan_course_twice": "This course is in the plan more than once for these classes. Change it in Who teaches what.",
    "plan_removes_locked": "This would remove classes that are locked or in a published timetable. Change it in Who teaches what.",
    "plan_removes_placed": "Removes {n} placed {classes} from the timetables. Undo brings the subject back, not where its classes were placed.",
    "plan_confirm_removals": "Some subjects would lose placed classes. Tick the box to confirm, then save again.",
    "plan_hint_next": "Next term this course will be suggested for {programme} Semester {semester}.",
    "plan_placed_excel": "This subject has {n} placed {classes}. Changing its groups or periods can remove some of them. Undo brings the subject back, not where its classes were placed.",
    "g_parts_differ": "Section {section} of {cls}: its courses need different numbers of tutorial parts ({sizes}), so every course uses {top}. Some tutorial groups are smaller than the size limit.",
    "g_too_many_parts": "{cls} would have too many student groups if its tutorials were cut as small as the size limit asks, so they are not cut. Raise the tutorial size limit.",
    "regroup_published": (
        "Another timetable of this term is published, and groups are shared by every timetable of "
        "a term. Duplicate the term or archive that timetable first."
    ),
    "regroup_failed": "The groups could not be fitted safely, so nothing was changed.",
    "g_stuck": "These codes have no free period left: {codes}. Move one of their classes first.",
    "v_hall_over": "{session} has {n} students in {hall}, which seats {seats}: a few over.",
    "v_hall_fit": "{session} has {n} students in {hall}, which seats {seats}.",
    "v_rule": "{session} is at {when}, which a rule would rather avoid: {rule}",
    "v_rule_must": "{session} is at {when}, which a rule doesn't allow: {rule}",
    "v_building": "{session} is in {hall}, outside its home building.",
    "v_class_day_must": "{cohorts} has {n} periods on {day}; the limit is {max}.",
    "v_class_run_must": "{cohorts} has {n} periods in a row on {day}; the limit is {max}.",
    "v_sync": "{name}: these sessions should start together, but don't ({sessions}).",
    "v_sync_must": "{name}: these sessions must start together, but don't ({sessions}).",
    # explanations for unplaced sessions (spec 10.5)
    "x_blocked": "Couldn't place. All {slots} possible times are blocked. The most common reasons, with how many times each applies: {reasons}.",
    "x_teacher_busy": "{teacher} is busy",
    "x_students_busy": "{cohorts} is busy",
    "x_no_free_hall": "no free hall has {n}+ seats",
    "x_free_now": "It fits in {n} free slots now. Drag it in or use Auto-place.",
    "x_free_now_one": "It fits in 1 free slot now. Drag it in or use Auto-place.",
    "x_teacher_day_limit": "{teacher} would go over {n} periods that day",
    "x_teacher_run_limit": "{teacher} would teach more than {n} periods in a row that day",
    "x_teacher_week_limit": "{teacher} would go over {n} periods that week",
    "x_no_time": "Couldn't place: availability and class hours leave no {n} periods in a row for it.",
    "x_no_hall_size": "Couldn't place: it has {n} students, but the biggest hall seats {seats}.",
    "x_no_hall_features": "Couldn't place: no hall has {features} with enough seats.",
    "x_unknown": "Couldn't place it in any slot.",
    # placement options: reasons
    "o_teacher_busy": "{teacher} is teaching {other}",
    "o_students_busy": "{cohorts} has {other}",
    "o_hall_busy": "{hall} has {other}",
    "o_too_long": "Runs past the last period or across lunch",
    "o_teacher_unavailable": "{teacher} isn't available",
    "o_dept_unavailable": "Department time: nothing may be scheduled",
    "o_class_unavailable": "{cohorts} isn't available",
    "o_pin": "Fixed at {fixed}",
    "o_window_must": "Outside {cohorts}'s hours ({first}-{last})",
    "o_window": "Outside {cohorts}'s preferred hours ({first}-{last})",
    "o_teacher_avoid": "{teacher} asked to avoid this time",
    "o_spread": "Another session of this batch is on this day",
    "o_period_pair": "Runs across a short break",
    "o_capacity": "Seats {seats}; needs {n}",
    "o_hall_over": "Seats {seats}; {n} students: a few over",
    "o_features": "Doesn't have {features}",
    "o_hall_unavailable": "{hall} isn't available",
    "o_hall_lock": "Must use {fixed}",
    "o_reserved_hall": "{hall} is kept for extra tutorials",
    "o_reserved_teacher": "A teacher of this session does not teach in {hall}",
    "o_reserved_no_teacher": "This session has no teacher yet; only allowed teachers teach in {hall}",
    "o_not_preferred": "Not a preferred hall",
    "o_rule": "A rule asks to avoid this time: {rule}",
    "o_building": "Outside the home building",
    "o_sync": "Sessions synced with it are at another time",
    "sg_empty": "The student sheet is empty.",
    "sg_no_section": "The student sheet needs a Section column.",
    "sg_bad_class": "That class is not in this timetable's term.",
    "sg_choose_class": (
        "The sheet has no Programme and Semester columns, so say which class it is for."
    ),
    "sg_no_version": "That timetable does not exist.",
    "sg_no_students": "The student sheet has no students for this class.",
    "sg_no_class": "No class for programme “{prog}”, semester “{sem}” in this term.",
    "sg_no_section_in": "{cls} has no section “{section}”.",
    "sg_not_offered": "Not offered in {cls}: {text}",
    "did_you_mean": "Did you mean {names}?",
    "cause_blank_section": "section left blank",
    "cause_section_not_in_class": "section not in the class",
    "cause_subject_not_recognised": "subject not recognised",
    "cause_free_text": "free-text answer",
    "cause_other": "other reason",
    "sg_rm_by_reason": "Not matched, by reason: {text}",
    "sg_rm_near": "Subjects read from a near spelling or a code (see Not matched, kind Note): {n}",
    "sg_nm_reasons_h": "Reason",
    "sg_nm_reasons_n": "Rows",
    "sg_too_big": "This file is larger than 25 MB.",
    "sheet_too_large": (
        "This sheet is too large ({rows} rows by {cols} columns). A sheet may have at most "
        "{max_rows} rows and {max_cols} columns: delete empty rows and columns far from the data "
        "(or stray cells far away), save, and try again."
    ),
    "sg_other_college": "Not applicable (other college)",
    "sg_unsupported_sets": (
        "{cls} has group sets ({sets}) that a student sheet cannot decide, so the groups of its "
        "students cannot be worked out from it."
    ),
    "sg_unsupported_split": (
        "{cls} has hand-made practical groups and also groups cut by the app, so the sizes of "
        "the parts are not exact and the groups cannot be worked out from a sheet."
    ),
    "sg_section_missing": "{cls} has no section {section}.",
    "sg_electives_some": "electives {electives}",
    "sg_electives_none": "no electives",
    "sg_code_missing": (
        "The code {code} (section {section}, {electives}) is not in {cls}. The app has no "
        "students with this combination: it may have been chosen after the student choices were "
        "imported, or the sheet's section or electives differ from the ones imported."
    ),
    "sg_practical_needed": (
        "{cls} has practical groups ({have}) that students choose, but the sheet {given}"
    ),
    "sg_practical_given": "gives “{text}” for this student.",
    "sg_practical_blank": "has no practical group for this student.",
    "sg_no_group": "The app has no group for section {section} in {cls}.",
    "sg_what_code": "Code {code}",
    "sg_what_section": "Section {section}",
    "sg_no_seat": (
        "{what} has {seats} seats in {cls} (the numbers the app was given) but the sheet has "
        "{found} students from DOC for it, so this student (the last by roll number) has no seat "
        "in any group the app made. Import the student choices again so the app's numbers match, "
        "then generate again."
    ),
    "sg_diff_no_outside": (
        "The app has no count of other colleges' students for this code, so its number includes "
        "them and the groups of DOC students are smaller than the app planned. Import the "
        "student choices again with the college column."
    ),
    "sg_diff_more": "The sheet has more students than the app planned for.",
    "sg_diff_fewer": "The sheet has fewer students than the app planned for.",
    "sg_diff_spread": (
        "The groups are cut into parts and the sheet has fewer students than the parts' seats, so "
        "the students were spread over the parts in proportion to each part's size (in roll-number "
        "order) instead of filling the first part: the groups shown may not be the real ones."
    ),
    "sg_over_limit": "Over the limit of {limit} students for a tutorial group",
    "sg_clash": "Clash: {list}",
    "sg_clash_pair": "{a} and {b} at {when}",
    "sg_clash_more": " (and {n} more)",
    "sg_unplaced_cell": " ({n} session(s) not placed yet, not checked)",
    "sg_not_placed": "{n} not placed yet",
    "sg_group_none": "{course}: in no {kind} group",
    "sg_group_many": "{course}: in {n} {kind} groups",
    "sg_differs": "Differs by course: {text}",
    "sg_replaced": (
        "This row was replaced by a later answer for this roll number, so the later answer was "
        "used."
    ),
    "sg_replaced_unreadable": (
        "This row was replaced by a later answer for this roll number that could not be read "
        "(see that row), so neither answer was used."
    ),
    "sg_merged": (
        "Another row has the same roll number and college and there is no time to say which is "
        "later, so the rows were combined into one student (their electives together)."
    ),
    "sg_college_unrecognised": (
        "The college “{college}” is unrecognised, counted as other college (lectures only). If "
        "it is the Department of Commerce, write “Department of Commerce” in the sheet."
    ),
    "sg_rm_title": "Student groups",
    "sg_rm_timetable": "Timetable: {name}",
    "sg_rm_private": "PRIVATE: this file contains student names and roll numbers.",
    "sg_rm_private_body": (
        "Keep it private. Saarini made it from the student sheet you gave it and did not save the "
        "students anywhere: the app still holds only counts, never names."
    ),
    "sg_rm_what_h": "What this file is",
    "sg_rm_what": (
        "One row per student, with the student's section, combination code, and, for every "
        "course the student takes, the lecture group, the tutorial group and the practical group "
        "with the day and time of its classes in the chosen timetable. Practical Group 1 is "
        "Group A and Practical Group 2 is Group B."
    ),
    "sg_rm_how_h": "How the groups were decided",
    "sg_rm_seat_rule": (
        "The app never stores who a student is. It only knows how many students have each "
        "combination of section and electives (a code), how many of them are from other colleges, "
        "and how big each group is (the seats of a tutorial or practical group are the "
        "department's own students). A code that was cut into parts (for tutorials) or a section "
        "that was cut in halves (practicals) is filled in roll-number order: the students of "
        "that code or section are sorted by roll number (then by name), the first part is filled "
        "up to the size the app gave it, then the second part, and so on. Students with no roll "
        "number (blank, NA, N/A, - or 0) come last, in the order of the sheet. Practical Group 1 "
        "is Group A and Practical Group 2 is Group B."
    ),
    "sg_rm_uncut": (
        "A code that was not cut has one place only, so all its students share the same groups. "
        "If the sheet has a different number of students for a code or section than the app was "
        "given, it is listed on Differences (a code or section the sheet has nobody for is listed "
        "with 0), and students who have no seat in the groups the app made are listed on Not "
        "matched with the reason. When the sheet has fewer students for a cut code than the "
        "app planned, they are spread over the parts in proportion to the parts' sizes and "
        "Differences says so."
    ),
    "sg_rm_same": (
        "Two rows are one student only when the roll number AND the college are the same (a "
        "blank, NA, N/A, - or 0 roll number is never taken for another student's). Then the "
        "latest answer (by its time) is used and every earlier row is listed on Not matched as "
        "replaced; if the latest answer cannot be read, the earlier ones are not used instead."
    ),
    "sg_rm_other": (
        "Students of other colleges attend the department's lectures only; their tutorials and "
        "practicals are held at their own colleges. They have their own rows with “Not "
        "applicable (other college)”, take no seat in a DOC group, need no practical group in "
        "the sheet and are checked for lectures only. A blank College counts as the Department "
        "of Commerce. The department is also written Delhi School of Economics, DSE, FCB or "
        "Faculty of Commerce and Business; a name that mentions another college (for example "
        "“Dept. of Commerce, Demo College”) is another college. A spelling that is neither "
        "clearly the department nor clearly a college is counted as another college and listed "
        "on Not matched as a note so the sheet can be fixed. The app keeps a count of other "
        "colleges' students for each code and section (set in Classes, or by importing the "
        "student choices with their college); a group's seats and the sizes on Groups and "
        "Differences are DOC students only."
    ),
    "sg_rm_checks_h": "Checks",
    "sg_rm_checks": (
        "Clash check: for each student every session of every course is listed from the "
        "audiences and the placed times (not from the app's own checker), and no two sessions "
        "may share a day and period; a session of two periods uses both. Group check: each "
        "student is in exactly one tutorial group and one practical group for every course that "
        "has them. Tutorial groups may hold at most {limit} students."
    ),
    "sg_rm_incomplete": (
        "WARNING: this timetable is incomplete: {students} student(s) have {sessions} session(s) "
        "that are not placed yet. For them “OK” is not a guarantee: a session that is not placed "
        "cannot clash yet. Place every session and make this file again."
    ),
    "sg_rm_read": "Students read from the sheet (rows): {n}",
    "sg_rm_given": "Students given groups: {n} (DOC {doc}, other colleges {other})",
    "sg_rm_not_matched": "Students not matched (see Not matched): {n}",
    "sg_rm_replaced": (
        "Rows replaced by a later answer or combined with another row of the same student (see "
        "Not matched): {n}"
    ),
    "sg_rm_reconcile": "Rows read = students given groups + not matched + replaced rows: {text}",
    "sg_rm_checked": "Students checked for clashes: {n}",
    "sg_rm_clashes": "Students with a clash: {n}",
    "sg_rm_unplaced": "Students with sessions not placed yet (not checkable): {n} ({sessions} sessions)",
    "sg_rm_group_problems": "Students with a missing or double tutorial or practical group: {n}",
    "sg_rm_groups": "Groups listed: {n}; tutorial groups over the limit: {over}",
    "sg_rm_differences": "Codes or sections whose count differs from the app (see Differences): {n}",
    "sg_rm_notes": "Students given groups with a note (see Not matched), unrecognised college: {n}",
    "sg_rm_notcover_h": "What the clash check does not cover",
    "sg_rm_notcover": (
        "It checks the sheet's students against the saved timetable only: halls and teachers are "
        "not looked at, a student who is not on the sheet is not checked, and a session that is "
        "not placed yet cannot clash. A student whose code is not in the app is on Not matched and "
        "is not checked."
    ),
    "sg_rm_colleges_h": "Colleges as read from the sheet (counts only)",
    "sg_rm_college_doc": "counted as DOC",
    "sg_rm_college_other": "other college",
    "sg_rm_college_unrecognised": "unrecognised, counted as other college",
    "sg_rm_no_diff": "The sheet's counts match the app's for every code and section.",
    "sg_rm_all_matched": "Every student on the sheet was matched.",
}


def msg(key: str, **kwargs: object) -> str:
    """Return the message for `key`, filled with kwargs. Unknown keys return the key itself."""
    template = MESSAGES.get(key, key)
    try:
        return template.format(**kwargs)
    except (KeyError, IndexError):
        return template
