"""First domain contract: compare explicit, versioned facts without guessing."""
from assistant.contracts.ports import Failure, string


def _snapshot(value):
    if not isinstance(value, dict) or set(value) != {"version", "facts"}:
        raise Failure("invalid")
    version = string(value["version"], 80)
    facts = value["facts"]
    if not isinstance(facts, dict) or len(facts) > 50:
        raise Failure("invalid")
    checked = {}
    for key, item in facts.items():
        if not isinstance(item, dict) or set(item) != {"value", "evidence"}:
            raise Failure("invalid")
        field = string(key, 64)
        if field in checked:
            raise Failure("invalid")
        checked[field] = (string(item["value"], 100), string(item["evidence"], 500))
    return version, checked


async def compare(body):
    """Only compare already-normalized equality requirements. Unmatched facts need review."""
    resume_version, known = _snapshot(body.get("resume"))
    job_version, required = _snapshot(body.get("job"))
    if not required:
        raise Failure("invalid")
    items = []
    for field, (expected, source) in required.items():
        actual, evidence = known.get(field, (None, None))
        items.append(
            dict(
                field=field,
                expected=expected,
                actual=actual,
                job_evidence=source,
                resume_evidence=evidence,
                status="待确认" if actual is None else "符合" if actual == expected else "值不同，需核对",
            )
        )
    return dict(resume_version=resume_version, job_version=job_version, items=items)
