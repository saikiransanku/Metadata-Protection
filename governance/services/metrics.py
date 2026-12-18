from datetime import datetime, timezone
from .benchmarking import benchmark_protocol
from .existing_protocol import ExistingChaCha20
from .operations import create_operation_record
from .proposed_protocol import ProposedTrivium
from .. import repository

def run_benchmark(user, text, notes):
    payload = text.encode("utf-8")
    results = [
        benchmark_protocol(ExistingChaCha20, payload),
        benchmark_protocol(ProposedTrivium, payload),
    ]
    result = {
        "run_at": datetime.now(timezone.utc).isoformat(),
        "actor_id": str(user.pk),
        "payload_bytes": len(payload),
        "notes": notes,
        "results": results,
    }
    repository.insert_benchmark(result)
    operation = create_operation_record(
        user,
        "state_officer",
        "security-benchmark",
        {"payload_bytes": len(payload), "notes": notes, "results": results},
    )
    result["record"] = operation
    return result
