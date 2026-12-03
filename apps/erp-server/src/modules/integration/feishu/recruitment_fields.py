"""Stable field identities from the approved recruitment source."""

# Key, field ID and expected Bitable type. Names always come from live metadata.
FIELDS = (
    ("applicant", "fldXPGWU6n", 11),
    ("department", "fldS5TeF5t", 3),
    ("work_locations", "fld74fnPMf", 4),
    ("position", "fld5jGsFex", 4),
    ("ownership", "fldNKpXEOv", 3),
    ("capability_direction", "fldrMrJycY", 3),
    ("project_overview", "fldseciEHR", 1),
    ("priority", "fldiFIe5t0", 3),
    ("headcount", "fldSouiU2a", 2),
    ("earliest_entry_date", "flde7IfRQA", 5),
    ("deadline", "fldes1GaV8", 5),
    ("employment_types", "fld30PNPkL", 4),
    ("age", "fldGpqg331", 1),
    ("currently_employed", "fldhhp7bHB", 3),
    ("majors", "fldTcqDmaY", 4),
    ("institution_levels", "fld0UR6mwH", 4),
    ("keywords", "fldihX5bsN", 4),
    ("gender", "fldgjsMvdN", 3),
    ("job_hopping", "fldvUKIxd6", 3),
    ("education", "fldmzuNydL", 4),
    ("experience", "fldnkqlrWn", 4),
    ("written_test", "fldOt8YEyy", 1),
    ("test_answer", "fldwYEMruI", 1),
    ("test_reviewers", "fldYTjlivV", 11),
    ("byte_account", "fldLoAfQ1O", 3),
    ("confidentiality", "fldK3BgKV6", 3),
    ("network_security", "fld4iFwFG3", 1),
    ("workplace_details", "fldErLtdnk", 1),
    ("face_verification", "fldMAL1MEH", 1),
    ("own_equipment", "fldgawAXDF", 1),
    ("remarks", "fldKTAX8aP", 1),
    ("hr", "fldklnKdsO", 3),
    ("synchronized", "fldaUWJ5FF", 3),
    ("submitted_at", "fldsnVKoKh", 5),
)

# Earlier versions of the target table stored these selections as text or URL fields.
LEGACY_TEXT_FIELD_IDS = {"fldS5TeF5t", "fld74fnPMf", "fldNKpXEOv"}
