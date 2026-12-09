"""Compare a scheduler response with a separately enumerated finite oracle."""

def assess(result, feasible):
    """Return status, candidate and score correctness separately.

    feasible is a list of (start, room, score). A timeout remains distinct from
    infeasibility, even if the oracle establishes there is no solution.
    """
    expected_status = 'feasible' if feasible else 'infeasible_proven'
    status_correct = result.get('status') == expected_status
    candidates = result.get('candidates', [])
    if not feasible:
        return {'status_correct':status_correct,'candidate_valid':not candidates,
                'score_correct':not candidates,'optimal':None}
    if not candidates:
        return {'status_correct':status_correct,'candidate_valid':False,
                'score_correct':False,'optimal':None}
    c=candidates[0]
    match=next((row for row in feasible if (c.get('start'),c.get('room'))==row[:2]),None)
    score_correct=match is not None and c.get('score')==match[2]
    return {'status_correct':status_correct,'candidate_valid':match is not None,
            'score_correct':score_correct,
            'optimal':score_correct and match[2]==max(row[2] for row in feasible)}
