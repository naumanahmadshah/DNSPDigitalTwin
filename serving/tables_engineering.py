"""Engineering marts synced from the lakehouse into the app's Lakebase project (same format as serving/tables.py): the equipment register
with its condition, work, finance and risk; every linked record from every source system; the documents, drawing hotspots, drawing checks
and P&ID items; the sites; the fusion review queue and summary (pipelines/engineering.py, ops/engineering.py)."""

# table -> primary key columns (the source is <catalog>.<schema>.<table>; the Postgres copy is serving.<table>)
SERVING = {
    "gld_eng_equipment": ["equipment_id"],
    "gld_eng_site": ["site_id"],
    "gld_eng_record": ["equipment_id", "record_type", "record_id"],
    "gld_eng_document": ["document_key"],
    "gld_eng_hotspot": ["document_number", "revision", "tag", "x0", "y0"],
    "gld_eng_drawing_check": ["document_number", "revision", "check_type", "tag"],
    "gld_eng_pid_item": ["document_number", "revision", "item_id"],
    "gld_eng_fusion_case": ["case_id"],
    "gld_eng_fusion_summary": ["run_id", "source"],
    "gld_eng_feeder_device": ["feeder_id", "device_id"],
    "gld_eng_lesson": ["lesson_no"],
    "gld_eng_stock": ["material", "depot", "storage_location"],
}

INDEXES = [
    "CREATE INDEX IF NOT EXISTS gld_eng_equipment_site ON gld_eng_equipment (site_id, eq_class)",
    "CREATE INDEX IF NOT EXISTS gld_eng_equipment_parent ON gld_eng_equipment (parent_id)",
    "CREATE INDEX IF NOT EXISTS gld_eng_equipment_feeder ON gld_eng_equipment (feeder_id)",
    "CREATE INDEX IF NOT EXISTS gld_eng_record_site ON gld_eng_record (site_id, record_type)",
    "CREATE INDEX IF NOT EXISTS gld_eng_hotspot_doc ON gld_eng_hotspot (document_number, revision)",
    "CREATE INDEX IF NOT EXISTS gld_eng_hotspot_eq ON gld_eng_hotspot (equipment_id)",
    "CREATE INDEX IF NOT EXISTS gld_eng_pid_item_doc ON gld_eng_pid_item (document_number, revision)",
    "CREATE INDEX IF NOT EXISTS gld_eng_feeder_device_feeder ON gld_eng_feeder_device (feeder_id, depth)",
]
