import hashlib
import json
from pathlib import Path

from queue_github import require


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


TIER_CHECKS = {
    'T0': ('mechanical_verified',),
    'T1': ('entry_verified',),
    'T2': ('entry_verified', 'failure_path_verified'),
}


def validate_evidence(gate, item):
    tier = gate.get('review_tier')
    require(isinstance(tier, str) and tier in TIER_CHECKS, 'Declare review_tier T0, T1 or T2.')
    for key in ('readiness', 'gate'):
        if item[key]:
            prior = json.loads(item[key]).get('review_tier')
            require(prior in TIER_CHECKS and tier >= prior, 'Review tier cannot decrease on this target.')
    require(tier == 'T2' or not gate.get('high_risk_surfaces'), 'Declared high-risk changes require T2.')
    no_checks = gate.get('no_checks_accepted', False)
    require(isinstance(no_checks, bool) and gate.get('full_ci_passed') is (not no_checks),
            'Declare either passing CI or verified NO_CHECKS.')
    if no_checks:
        require(gate.get('authority') in (None, 'personal-land'), 'NO_CHECKS requires a personal repository.')
    for key in ('local_gates_passed', 'blockers_resolved', 'independent_review_passed', *TIER_CHECKS[tier]):
        require(gate.get(key) is True, 'Missing verified gate: ' + key)


def evidence_files(gate):
    for key in ('independent_packet', 'local_evidence', 'authority_evidence'):
        require(isinstance(gate.get(key), str) and Path(gate[key]).is_file(), 'Missing gate evidence: ' + key)
    return {key: digest(gate[key]) for key in ('independent_packet', 'local_evidence', 'authority_evidence')}
