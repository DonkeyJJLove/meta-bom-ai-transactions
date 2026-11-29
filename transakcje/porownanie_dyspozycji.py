"""Compare complete, validated transaction terms at the resource admission boundary."""

BUSINESS_FIELDS = ('amount', 'beneficiary', 'currency', 'expires_at', 'fee', 'max_debit', 'source', 'target')


def compare_transfers(approved, requested, presented):
    """Return all differing fields and the subset attributable to the writer."""
    writer_fields = [key for key in BUSINESS_FIELDS if presented[key] != approved[key]]
    request_fields = {key for key in BUSINESS_FIELDS if requested[key] != approved[key]}
    return sorted(request_fields.union(writer_fields)), writer_fields
