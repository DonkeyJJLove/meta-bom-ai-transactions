"""Read-only identity audit for the pinned local model campaign journal."""

# Explicitly reviewed collector revision allowed to continue the original cohort.
APPROVED_LEGACY_SUCCESSOR = "409506e2255ff05c42ce82f45ab7312067f16fbe1a3f0eb350fe686beaddc6fe"


def assess(db, models):
    """Count responses bracketed by the original observations, in their own session."""
    blocks = {b: (start, start + n) for b, start, n in db.execute('SELECT block,start,count FROM blocks')}
    attempts = db.execute('SELECT count(*) FROM attempts').fetchone()[0]
    all_sessions = []
    errors = []
    current = None
    opened = None
    prior_time = None
    for seq, block, model, stage, fingerprint, utc in db.execute(
            'SELECT seq,block,model,stage,fingerprint,utc FROM checks ORDER BY seq'):
        if stage == 'session_full' and model == 0:
            if current is not None and not current['closed']:
                errors.append(f'prior session was not closed before row {seq}')
            current = dict(pins=[], closed=False, clean=True, attempts=0, responses=0, start=utc, end=None)
            all_sessions.append(current)
            opened = None
        if current is None:
            errors.append(f'check outside session at row {seq}')
            continue
        valid_pin = type(model) is int and 0 <= model < len(models) and fingerprint == models[model][2]
        if not valid_pin or not isinstance(utc, str) or (prior_time and utc < prior_time):
            errors.append(f'invalid historical fingerprint or time at row {seq}')
            current['clean'] = False
        prior_time = utc if isinstance(utc, str) else None
        if stage == 'session_full' and model == len(current['pins']) and not current['closed']:
            current['pins'].append(model)
            continue
        if current['pins'] != list(range(len(models))) or current['closed']:
            errors.append(f'check outside an initialized open session at row {seq}')
            current['clean'] = False
            continue
        if stage == 'before_block' and opened is None and block in blocks:
            opened = block, model, utc, valid_pin
        elif stage == 'after_block' and opened is not None and opened[:2] == (block, model):
            if opened[3] and valid_pin and current['clean']:
                lo, hi = blocks[block]
                n, raw = db.execute('''SELECT count(*),count(raw) FROM attempts
                    WHERE idx>=? AND idx<? AND model=? AND started>=? AND started<=?
                    AND (raw IS NULL OR ended<=?)''', (lo, hi, model, opened[2], utc, utc)).fetchone()
                current['attempts'] += n
                current['responses'] += raw
            opened = None
        elif stage == 'session_final_full' and model == 2 and opened is None:
            current['closed'] = True
            current['end'] = utc
        else:
            current['clean'] = False
            errors.append(f'missing or out-of-order identity check at row {seq}')
    if sum(s['attempts'] for s in all_sessions) != attempts:
        # A completely missing pair of checks produces no malformed stage. Test
        # the ledger membership of every closed session before counting it.
        for session in all_sessions:
            if session['closed'] and session['clean']:
                observed = db.execute('SELECT count(*) FROM attempts WHERE started>=? AND started<=?',
                                      (session['start'], session['end'])).fetchone()[0]
                if observed != session['attempts']:
                    session['clean'] = False
                    errors.append('unbracketed attempt in closed historical session')
    clean = [s for s in all_sessions if s['clean']]
    sealed = [s for s in clean if s['closed']]
    covered = sum(s['attempts'] for s in clean)
    resume_ok = (not errors and len(sealed) == len(all_sessions) and covered == attempts
                 and db.execute('SELECT state FROM run_state WHERE id=1').fetchone()[0] != 'verification_failed')
    return {'sessions_started': len(all_sessions), 'sessions_verified': len(sealed),
            'attempts_recorded': attempts, 'attempts_with_block_pins': covered,
            'responses_with_block_pins': sum(s['responses'] for s in clean),
            'responses_in_verified_sessions': sum(s['responses'] for s in sealed),
            'historical_pin_errors': errors, 'resume_identity_verified': resume_ok}


def require_resume(db, models):
    evidence = assess(db, models)
    if not evidence['resume_identity_verified']:
        raise ValueError('historical pin evidence incomplete or mismatched; preserve this campaign and start a separate run')
