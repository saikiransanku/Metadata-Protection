import threading
from pathlib import Path
from django.conf import settings
from tinydb import Query, TinyDB

_lock = threading.RLock()


def _database():
    Path(settings.GOVERNANCE_DATA_DIR).mkdir(parents=True, exist_ok=True)
    return TinyDB(Path(settings.GOVERNANCE_DATA_DIR) / "governance.json", indent=2)


# --- Audit Records, Pinata Pins, Blockchain Ledger, Benchmarks (Preserved) ---

def insert_record(record):
    with _lock, _database() as db:
        db.table("records").insert(record)


def update_record(record_id, updates):
    with _lock, _database() as db:
        Record = Query()
        db.table("records").update(updates, Record.record_id == record_id)


def all_records():
    with _lock, _database() as db:
        return list(db.table("records").all())


def get_record(record_id):
    with _lock, _database() as db:
        Record = Query()
        res = db.table("records").search(Record.record_id == record_id)
        return res[0] if res else None


def insert_benchmark(result):
    with _lock, _database() as db:
        db.table("benchmarks").insert(result)


def all_benchmarks():
    with _lock, _database() as db:
        return list(db.table("benchmarks").all())


def insert_pinata_pin(pin_record):
    with _lock, _database() as db:
        Pin = Query()
        if not db.table("pinata_pins").contains(Pin.cid == pin_record["cid"]):
            db.table("pinata_pins").insert(pin_record)


def all_pinata_pins():
    with _lock, _database() as db:
        return list(db.table("pinata_pins").all())


def next_block_number():
    with _lock, _database() as db:
        chain_table = db.table("blockchain_meta")
        meta = chain_table.all()
        if not meta:
            initial = {"current_block": 1048201}
            chain_table.insert(initial)
            return 1048201
        current = meta[0].get("current_block", 1048201) + 1
        chain_table.update({"current_block": current}, doc_ids=[meta[0].doc_id])
        return current


def insert_blockchain_tx(tx_record):
    with _lock, _database() as db:
        db.table("blockchain_transactions").insert(tx_record)


def all_blockchain_txs():
    with _lock, _database() as db:
        return list(db.table("blockchain_transactions").all())


# --- Public Citizen Profiles (Per-Department Submissions & Fog Approvals) ---

def _norm_email(email):
    return (email or "").strip().lower()


def _profile_matches_email(profile, email_norm):
    if not email_norm:
        return True
    stored = _norm_email(profile.get("applicant_email"))
    return (not stored) or (stored == email_norm)


def upsert_citizen_profile(user_id, profile_data, email=None):
    u_str = str(user_id)
    email_norm = _norm_email(email or profile_data.get("applicant_email"))
    with _lock, _database() as db:
        table = db.table("citizen_profiles")
        Q = Query()
        if email_norm:
            by_email = [
                doc for doc in table.all()
                if _norm_email(doc.get("applicant_email")) == email_norm
            ]
            if by_email:
                target_uid = by_email[0].get("user_id")
                table.update(profile_data, Q.user_id == target_uid)
                res = table.search(Q.user_id == target_uid)
                return res[0] if res else profile_data

        existing = table.search(Q.user_id == u_str)
        if existing:
            if _profile_matches_email(existing[0], email_norm):
                table.update(profile_data, Q.user_id == u_str)
                res = table.search(Q.user_id == u_str)
                return res[0] if res else profile_data
            # Another account (deleted/previous user) already holds u_str; assign stable unique email key
            new_uid = email_norm or f"{u_str}_{len(table.all()) + 1}"
            new_doc = dict(profile_data)
            new_doc["user_id"] = new_uid
            if email_norm:
                new_doc["applicant_email"] = email_norm
            table.insert(new_doc)
            res = table.search(Q.user_id == new_uid)
            return res[0] if res else new_doc

        new_doc = dict(profile_data)
        new_doc["user_id"] = u_str
        if email_norm and not new_doc.get("applicant_email"):
            new_doc["applicant_email"] = email_norm
        table.insert(new_doc)
        res = table.search(Q.user_id == u_str)
        return res[0] if res else new_doc


def get_citizen_profile(user_id, email=None):
    u_str = str(user_id)
    email_norm = _norm_email(email)
    with _lock, _database() as db:
        table = db.table("citizen_profiles")
        Q = Query()
        if email_norm:
            for doc in table.all():
                if _norm_email(doc.get("applicant_email")) == email_norm:
                    return doc
            res = table.search(Q.user_id == u_str)
            if res and not _norm_email(res[0].get("applicant_email")):
                return res[0]
            return None
        res = table.search(Q.user_id == u_str)
        return res[0] if res else None


def all_citizen_profiles():
    with _lock, _database() as db:
        return list(db.table("citizen_profiles").all())


# --- Citizen Benefit / Loan / Scheme Applications ---

def insert_application(app_data):
    with _lock, _database() as db:
        db.table("applications").insert(app_data)


def update_application(app_id, updates):
    with _lock, _database() as db:
        Q = Query()
        db.table("applications").update(updates, Q.application_id == app_id)


def get_application(app_id):
    with _lock, _database() as db:
        Q = Query()
        res = db.table("applications").search(Q.application_id == app_id)
        return res[0] if res else None


def all_applications(include_deleted=False):
    with _lock, _database() as db:
        items = list(db.table("applications").all())
        if not include_deleted:
            items = [a for a in items if not a.get("deleted_by_cloud")]
        items.sort(key=lambda x: x.get("updated_at") or x.get("created_at", ""), reverse=True)
        return items


def applications_for_public(user_id, email=None):
    u_str = str(user_id)
    email_norm = _norm_email(email)
    matched = []
    for a in all_applications(include_deleted=True):
        app_email = _norm_email(a.get("applicant_email"))
        if email_norm:
            if app_email == email_norm or (not app_email and str(a.get("applicant_id")) == u_str):
                matched.append(a)
        elif str(a.get("applicant_id")) == u_str:
            matched.append(a)
    return matched


def applications_for_district_officer(user_id=None):
    apps = all_applications()
    if not user_id:
        return apps
    u_str = str(user_id)
    return [
        a for a in apps
        if not a.get("target_district_officer_id")
        or str(a.get("target_district_officer_id")) == u_str
        or str(a.get("verified_by_id")) == u_str
    ]


def search_applications(query="", category="", status="", min_score=None, max_score=None, has_pending_edit=False):
    apps = all_applications()
    q = (query or "").strip().lower()
    cat = (category or "").strip()
    st = (status or "").strip()

    results = []
    for a in apps:
        dossier = a.get("citizen_dossier") or {}
        if q:
            haystack = " ".join([
                str(a.get("application_id", "")),
                str(a.get("applicant_name", "")),
                str(a.get("applicant_email", "")),
                str(a.get("scheme_or_purpose", "")),
                str(a.get("application_category", "")),
                str(dossier.get("aadhaar_number", "")),
                str(dossier.get("pan_number", "")),
                str(dossier.get("district", "")),
                str(dossier.get("mandal", "")),
                str(dossier.get("voter_id_number", "")),
            ]).lower()
            if q not in haystack:
                continue
        if cat and a.get("application_category") != cat:
            continue
        if st and st.lower() not in str(a.get("status", "")).lower():
            continue
        rep = a.get("latest_report") or {}
        avg = rep.get("average_score")
        if min_score is not None and min_score != "":
            if avg is None or float(avg) < float(min_score):
                continue
        if max_score is not None and max_score != "":
            if avg is None or float(avg) > float(max_score):
                continue
        if has_pending_edit:
            edits = edit_requests_for_application(a.get("application_id"))
            if not any("Pending" in str(e.get("status", "")) for e in edits):
                continue
        results.append(a)
    return results


# --- Two-Tier Edge Edit Requests (Requires Both Fog & Cloud Approval) ---

def insert_edit_request(edit_data):
    with _lock, _database() as db:
        db.table("edit_requests").insert(edit_data)


def update_edit_request(edit_id, updates):
    with _lock, _database() as db:
        Q = Query()
        db.table("edit_requests").update(updates, Q.edit_id == edit_id)


def get_edit_request(edit_id):
    with _lock, _database() as db:
        Q = Query()
        res = db.table("edit_requests").search(Q.edit_id == edit_id)
        return res[0] if res else None


def all_edit_requests():
    with _lock, _database() as db:
        items = list(db.table("edit_requests").all())
        items.sort(key=lambda x: x.get("updated_at") or x.get("submitted_at", ""), reverse=True)
        return items


def edit_requests_for_application(app_id):
    return [e for e in all_edit_requests() if e.get("application_id") == app_id]


def edit_requests_for_fog():
    active_ids = {a.get("application_id") for a in all_applications(include_deleted=False)}
    return [
        e for e in all_edit_requests()
        if e.get("status") == "Pending Fog Edit Approval" and e.get("application_id") in active_ids
    ]


def edit_requests_for_cloud():
    active_ids = {a.get("application_id") for a in all_applications(include_deleted=False)}
    return [
        e for e in all_edit_requests()
        if e.get("status") == "Pending Cloud Edit Approval" and e.get("application_id") in active_ids
    ]


# --- State Officer Margins & Rules (Cloud Layer) ---

def get_state_margins():
    from .catalog import DEFAULT_STATE_MARGINS
    with _lock, _database() as db:
        items = list(db.table("state_margins").all())
        if not items:
            return dict(DEFAULT_STATE_MARGINS)
        merged = dict(DEFAULT_STATE_MARGINS)
        merged.update(items[-1])
        return merged


def save_state_margins(margins_data):
    with _lock, _database() as db:
        table = db.table("state_margins")
        table.truncate()
        table.insert(margins_data)
        return margins_data
