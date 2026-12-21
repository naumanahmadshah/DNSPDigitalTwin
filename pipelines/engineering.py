# Engineering: the substation plant hierarchy, its records in every source system, the engineering documents and drawings, the field
# evidence, and the links between them, from the landing volume to gold.
#
# Bronze holds each source as landed. Silver conforms it: one row per equipment with its keys in SAP (equipment number, functional
# location, legacy tag), ADMS (operating designation) and the classification values; and every record typed, still carrying the
# free text its source system wrote (a lab's client reference, a thermographer's component note, a finance asset text).
# The fusion job (ops/engineering.py) links those records to equipment: by key where a key exists, by rule where the text follows a
# pattern, and by its two Foundation Model agents (the drawing agent and the records agent) for the rest, with a review queue for what
# it is not sure of. It writes fus_link, fus_case, fus_run, fus_designation and fus_drawing_check; gold joins them back to the records.
# On a first deploy those tables are empty placeholders (deploy.sh creates them), and the engineering marts are refreshed after the
# fusion has run.
from pyspark import pipelines as dp
from pyspark.sql import functions as F

CAT = spark.conf.get("atlas.catalog")  # noqa: F821
SCH = spark.conf.get("atlas.schema")  # noqa: F821
LANDING = spark.conf.get("atlas.landing")  # noqa: F821
AS_OF = spark.conf.get("atlas.as_of")  # noqa: F821
SHEET_MM = (420.0, 297.0)   # the drawings are A3 landscape; CAD block positions are millimetres from the bottom left corner


def _cm(df, comments):
    """Select the columns in order, each with the comment the Unity Catalog column and the Lakebase copy carry."""
    return df.select(*[F.col(c).alias(c, metadata={"comment": t}) for c, t in comments])


def _meta(df):
    return df.withColumn("_source_file", F.col("_metadata.file_path")).withColumn("_ingested_at", F.current_timestamp())


def _csv(rel):
    """A batch read of CSV files as landed (all columns text; the writers quote with doubled quotes)."""
    return _meta(spark.read.option("header", True).option("escape", '"').option("multiLine", True).csv(f"{LANDING}/{rel}"))  # noqa: F821


def _files(rel):
    """Whole files as landed (small XML documents): path and text."""
    return (spark.read.format("binaryFile").load(f"{LANDING}/{rel}")  # noqa: F821
            .select(F.col("path").alias("_source_file"), F.col("content").cast("string").alias("text"), F.col("modificationTime").alias("modified_at")))


# ------------------------------------------------------------------ bronze: SAP PM master data (ODP change files, applied in silver)
for _t, _keys, _what in [("EQUZ", ["EQUNR"], "equipment installation: superior equipment (HEQUI), functional location (TPLNR), legacy technical id (TIDNR)"),
                         ("IFLOT", ["TPLNR"], "functional locations: site, bay and feeder, with the superior location (TPLMA)"),
                         ("AUSP", ["OBJEK", "ATNAM"], "classification values per equipment: serial number, model, ratings, criticality")]:
    def _mk(t=_t, keys=_keys, what=_what):
        @dp.table(name=f"brz_sap_{t.lower()}", comment=f"SAP PM table {t}, {what}; delta extract as landed (ODQ_CHANGEMODE C/U/D).")
        def _b():
            r = (spark.readStream.format("cloudFiles").option("cloudFiles.format", "csv")  # noqa: F821
                 .option("cloudFiles.schemaEvolutionMode", "none").option("cloudFiles.inferColumnTypes", "false").option("header", "true"))
            return _meta(r.load(f"{LANDING}/sap/{t}/"))
        dp.create_streaming_table(f"slv_sap_{t.lower()}", comment=f"Current state of SAP {t} after applying the delta extracts (AUTO CDC).")
        dp.create_auto_cdc_flow(target=f"slv_sap_{t.lower()}", source=f"brz_sap_{t.lower()}", keys=keys,
                                sequence_by=F.struct("_source_file", F.col("ODQ_ENTITYCNTR").cast("long")),
                                apply_as_deletes=F.expr("ODQ_CHANGEMODE = 'D'"), except_column_list=["ODQ_CHANGEMODE", "ODQ_ENTITYCNTR"])
    _mk()


# ------------------------------------------------------------------ bronze: the other sources, as landed
_BATCH = [
    ("brz_sap_mpla", "sap/MPLA/", "SAP PM maintenance plan calls: the preventive work due on each equipment in the next 12 months, with the order type and estimate."),
    ("brz_adms_designation", "adms/designations/", "ADMS switching designations: the operating number of each switching device by its network model id (mRID), with its normal state."),
    ("brz_property_site", "property/", "Property register: each site's street address, title (lot and plan), land area, zoning and tenure, keyed by functional location."),
    ("brz_edms_register", "edms/register_*.csv", "ProjectWise document register: every drawing and document with its revision, status, functional location and files."),
    ("brz_edms_cad", "edms/sld/*_cad.csv", "CAD attribute extract of each current single line diagram: every symbol block with its tag, the equipment number "
                                           "where the drafter entered it, and its position on the sheet (mm from the bottom left)."),
    ("brz_lims_oil_sample", "lims/", "Oil laboratory results (LIMS export): dissolved gases, moisture, acidity, breakdown voltage and furans per sample, "
                                     "keyed by the lab's sample number and the transformer serial number as the sampler wrote it."),
    ("brz_thermography", "inspection/thermography/surveys_*.csv", "Thermography survey register (thermal camera software export): one row per finding "
                                                                   "with the component as the thermographer described it, temperatures, severity and the image files."),
    ("brz_media_register", "inspection/media_register_*.csv", "Picture register: site and asset photos, drone survey images and thermal images, with the "
                                                               "site and asset as the person or system that took them wrote them."),
    ("brz_safety_incident", "safety/incidents_*.csv", "Safety incident register (HSE system): incidents and near misses with location, cause, controls and lesson."),
    ("brz_safety_lesson", "safety/lessons_*.csv", "Lessons learned: what changed after an incident, the class of plant and job it applies to, and the standard."),
    ("brz_finance_fixed_asset", "finance/", "SAP FI-AA fixed asset register: acquisition and replacement cost, written down value, life and the planned "
                                            "replacement; the equipment number where finance holds one."),
    ("brz_stores_material", "stores/materials_*.csv", "Stores material master: stock items for plant repair and replacement, with unit price."),
    ("brz_stores_stock", "stores/stock_*.csv", "Stores stock on hand per depot (plant) and storage location, with reservations."),
    ("brz_env_constraint", "environment/site_constraints_*.csv", "Environment and approvals register: constraints on each site (bushfire, flood, heritage, "
                                                                  "contamination, council road occupancy) by site name, address and title."),
    ("brz_study_result", "studies/bus_results_*.csv", "Power system study results (PowerFactory export): fault levels, voltages and loading per busbar and scenario."),
    ("brz_protection_setting", "protection/", "Protection settings database: the applied settings of every relay, by relay name as protection engineering writes it."),
]
for _name, _rel, _c in _BATCH:
    def _mk_b(name=_name, rel=_rel, c=_c):
        @dp.materialized_view(name=name, comment=c)
        def _b():
            return _csv(rel)
    _mk_b()


@dp.materialized_view(comment="Environmental features near each site (GIS export, GeoJSON): watercourses, access routes, habitat and road works, "
                              "one row per feature with its properties and geometry.")
def brz_env_feature():
    f = _meta(spark.read.option("multiLine", True).json(f"{LANDING}/environment/*.geojson"))  # noqa: F821
    return (f.select("_source_file", "_ingested_at", F.explode("features").alias("ft"))
            .select("_source_file", "_ingested_at", F.col("ft.properties").alias("properties"), F.to_json("ft.geometry").alias("geometry_json")))


@dp.materialized_view(comment="P&ID files in DEXPI (Proteus XML) as exported from Smart P&ID: one row per file with its text.")
def brz_pid_dexpi():
    return _files("edms/pid/*.xml")


@dp.materialized_view(comment="Substation configuration descriptions (IEC 61850 SCL, .scd) from the substation automation tool: one row per file.")
def brz_scl_scd():
    return _files("substation_automation/*.scd")


# ------------------------------------------------------------------ silver: sites, functional locations, equipment
@dp.materialized_view(comment="Functional locations (SAP IFLOT, current): sites (S), bays (B) and feeders (F), each with its superior location.")
def slv_eng_floc():
    return _cm(spark.sql("SELECT TPLNR floc, PLTXT description, FLTYP floc_type, nullif(TPLMA, '') parent_floc, IWERK area FROM slv_sap_iflot"), [  # noqa: F821
        ("floc", "Functional location: the site id (ZS-KNV), a bay (ZS-KNV-TX1) or a feeder (KNV-F01)."),
        ("description", "Functional location text as SAP holds it (40 characters)."), ("floc_type", "S site, B bay, F feeder."),
        ("parent_floc", "Superior functional location."), ("area", "Maintenance plant (region): MET, RNG or CST.")])


@dp.materialized_view(comment="Sites: every zone and transmission substation with its address and title (property register) and location (GIS).")
def slv_eng_site():
    df = spark.sql("""  -- noqa
      SELECT f.TPLNR site_id, coalesce(p.site_name, f.PLTXT) name,
             CASE WHEN f.TPLNR LIKE 'TS-%' THEN 'transmission_substation' ELSE 'zone_substation' END site_kind,
             substr(f.TPLNR, 4) site_code, f.IWERK area, p.property_id, p.street_address, p.suburb, p.state, p.postcode, p.lot_plan,
             cast(p.land_area_m2 AS INT) land_area_m2, p.zoning, p.tenure, to_date(p.acquired_on) acquired_on, a.lat, a.lon
      FROM slv_sap_iflot f LEFT JOIN brz_property_site p ON p.functional_location = f.TPLNR LEFT JOIN slv_asset a ON a.asset_id = f.TPLNR
      WHERE f.FLTYP = 'S'""")
    return _cm(df, [("site_id", "Site id, which is its functional location (ZS-KNV)."), ("name", "Site name."),
                    ("site_kind", "zone_substation or transmission_substation."), ("site_code", "Three-letter site code used in tags (KNV)."),
                    ("area", "Region (maintenance plant)."), ("property_id", "Property register id."), ("street_address", "Street address."),
                    ("suburb", "Suburb."), ("state", "State."), ("postcode", "Postcode."), ("lot_plan", "Title: lot and deposited plan."),
                    ("land_area_m2", "Land area, square metres."), ("zoning", "Planning zone."), ("tenure", "Tenure."), ("acquired_on", "Date the land was acquired."),
                    ("lat", "Latitude (WGS84), from GIS."), ("lon", "Longitude (WGS84), from GIS.")])


# SAP equipment category (EQART) -> the twin's equipment class
_CLASS_SQL = """SELECT * FROM VALUES
  ('ZTX','TRANSFORMER'),('TTX','TRANSFORMER'),('CBR','CIRCUIT_BREAKER'),('DIS','ISOLATOR'),('BUS','BUSBAR'),('CAP','CAPACITOR_BANK'),
  ('STX','STATION_TRANSFORMER'),('DCS','DC_SYSTEM'),('FPS','FIRE_SYSTEM'),('OSP','OIL_SEPARATOR'),('RCL','RECLOSER'),('GSW','GAS_SWITCH'),
  ('FUS','FUSE'),('ISO','SWER_ISOLATOR'),('BSH','BUSHING'),('OLT','TAP_CHANGER'),('RAD','RADIATOR'),('FAN','FAN'),('CON','CONSERVATOR'),
  ('BUC','BUCHHOLZ'),('PRD','PRESSURE_RELIEF'),('TIN','TEMP_INDICATOR'),('LIN','LEVEL_INDICATOR'),('BRT','BREATHER'),('GAM','GAS_MONITOR'),
  ('REL','PROTECTION_RELAY'),('CTR','CURRENT_TRANSFORMER'),('MEC','MECHANISM'),('CTL','CONTROLLER'),('BAT','BATTERY'),('SAR','SURGE_ARRESTER'),
  ('ACT','ACTUATOR'),('CAN','CAPACITOR_UNITS'),('DTX','DISTRIBUTION_SUBSTATION') AS t(eqart, eq_class)"""


@dp.materialized_view(comment="Equipment: one row per installed item (switchyard plant, its components, the feeder devices and distribution substations) "
                              "with its keys in every system: SAP equipment number, functional location, superior equipment, legacy tag (pre-2015 "
                              "numbering), ADMS operating designation, and the classification values (serial number, model, ratings).")
def slv_eng_equipment():
    df = spark.sql(f"""
      WITH cls AS ({_CLASS_SQL}),
      e AS (SELECT EQUNR, EQART, HERST, cast(BAUJJ AS INT) year, INVNR, EQKTX FROM slv_sap_equi),
      ch AS (SELECT OBJEK, map_from_entries(collect_list(struct(ATNAM, ATWRT))) m FROM slv_sap_ausp GROUP BY OBJEK),
      d AS (SELECT mrid, first(operating_designation) operating_designation, first(normal_state) normal_state FROM brz_adms_designation GROUP BY mrid)
      SELECT e.INVNR equipment_id, e.EQUNR sap_equnr, e.EQART sap_object_type,
             CASE WHEN e.EQART = 'GSW' AND lower(e.EQKTX) LIKE 'nop%' THEN 'NOP' WHEN e.EQART = 'GSW' AND lower(e.EQKTX) LIKE 'normally open%' THEN 'NOP'
                  ELSE coalesce(cls.eq_class, 'OTHER') END eq_class,
             e.EQKTX sap_text, e.HERST manufacturer, e.year install_year, p.INVNR parent_id, nullif(z.TPLNR, '') floc, nullif(z.TIDNR, '') legacy_tag,
             CASE f1.FLTYP WHEN 'S' THEN f1.TPLNR WHEN 'B' THEN f1.TPLMA WHEN 'F' THEN f2.TPLMA END site_id,
             CASE WHEN f1.FLTYP = 'F' THEN f1.TPLNR WHEN f1.FLTYP = 'B' AND f1.TPLNR RLIKE '-F[0-9]+$'
                  THEN concat(substr(f1.TPLMA, 4), '-F', lpad(regexp_extract(f1.TPLNR, '-F([0-9]+)$', 1), 2, '0')) END feeder_id,
             CASE WHEN f1.FLTYP = 'B' THEN substr(f1.TPLNR, length(f1.TPLMA) + 2) END bay,
             ch.m['SERIAL_NUMBER'] serial_number, ch.m['MODEL'] model, ch.m['CRITICALITY'] criticality,
             try_cast(ch.m['RATED_VOLTAGE_KV'] AS DOUBLE) rated_kv, to_json(ch.m) characteristics,
             d.operating_designation adms_designation, d.normal_state = 'open' normally_open
      FROM e JOIN slv_sap_equz z USING (EQUNR) LEFT JOIN e p ON p.EQUNR = nullif(z.HEQUI, '') LEFT JOIN cls ON cls.eqart = e.EQART
      LEFT JOIN slv_sap_iflot f1 ON f1.TPLNR = z.TPLNR LEFT JOIN slv_sap_iflot f2 ON f2.TPLNR = f1.TPLMA
      LEFT JOIN ch ON ch.OBJEK = e.EQUNR LEFT JOIN d ON d.mrid = e.INVNR""")
    return _cm(df, [
        ("equipment_id", "Equipment id (SAP INVNR, the twin's asset id), e.g. ZS-KNV-TX1, ZS-KNV-TX1-OLTC, KNV-F01-R01."),
        ("sap_equnr", "SAP equipment number (EQUNR)."), ("sap_object_type", "SAP equipment category (EQART)."),
        ("eq_class", "Equipment class (TRANSFORMER, CIRCUIT_BREAKER, RECLOSER, BUSHING, TAP_CHANGER and so on; see ref_label domain eq_class)."),
        ("sap_text", "Equipment short text as SAP holds it (40 characters)."), ("manufacturer", "Manufacturer (SAP HERST)."),
        ("install_year", "Year of construction (SAP BAUJJ)."), ("parent_id", "Superior equipment (the transformer a tap changer belongs to), from EQUZ HEQUI."),
        ("floc", "Functional location the equipment is installed at."), ("legacy_tag", "Technical id from before the 2015 renumbering (EQUZ TIDNR), e.g. KNV/66CB1."),
        ("site_id", "Site (zone or transmission substation) the equipment belongs to."), ("feeder_id", "Feeder, for feeder devices, feeder breakers and distribution substations."),
        ("bay", "Bay at the site (IN1, TX1, BUSA, BS, CAP1, SVC, F01)."), ("serial_number", "Serial number (classification)."),
        ("model", "Model (classification)."), ("criticality", "Criticality A (highest) to C."), ("rated_kv", "Rated voltage, kV."),
        ("characteristics", "Every classification value SAP holds for the equipment, as JSON (name to value)."),
        ("adms_designation", "Operating designation in ADMS, where ADMS holds one."), ("normally_open", "True if ADMS holds the device normally open.")])


# ------------------------------------------------------------------ silver: maintenance, condition and safety records
@dp.materialized_view(comment="Maintenance plan calls (SAP PM): preventive work due on each equipment over the next 12 months.")
def slv_eng_maintenance_call():
    return spark.sql("""
      SELECT call_no, EQUNR sap_equnr, INVNR equipment_id, to_date(due_date) due_date, AUART order_type, task, cast(estimated_cost_aud AS DOUBLE) estimated_cost_aud,
             status FROM brz_sap_mpla""")


@dp.materialized_view(comment="Transformer oil samples (LIMS): dissolved gases, oil quality and furans per sample, with the client reference and serial "
                              "number as the sampler wrote them. The serial number is the link to the transformer, and it is sometimes mistyped.")
def slv_eng_oil_sample():
    df = spark.sql("""
      SELECT lab_sample_no, laboratory, client_reference, upper(trim(serial_number)) serial_number_as_written, to_date(sample_date) sample_date, sample_point,
             cast(h2_ppm AS DOUBLE) h2_ppm, cast(ch4_ppm AS DOUBLE) ch4_ppm, cast(c2h6_ppm AS DOUBLE) c2h6_ppm, cast(c2h4_ppm AS DOUBLE) c2h4_ppm,
             cast(c2h2_ppm AS DOUBLE) c2h2_ppm, cast(co_ppm AS DOUBLE) co_ppm, cast(co2_ppm AS DOUBLE) co2_ppm, cast(moisture_ppm AS DOUBLE) moisture_ppm,
             cast(acidity_mgkoh_g AS DOUBLE) acidity_mgkoh_g, cast(breakdown_kv AS DOUBLE) breakdown_kv, cast(furan_2fal_ppm AS DOUBLE) furan_2fal_ppm,
             lab_interpretation, cast(condition_code AS INT) condition_code FROM brz_lims_oil_sample""")
    return df.withColumn("tdcg_ppm", F.expr("h2_ppm + ch4_ppm + c2h6_ppm + c2h4_ppm + c2h2_ppm + co_ppm").alias(
        "tdcg_ppm", metadata={"comment": "Total dissolved combustible gas, ppm (H2, CH4, C2H6, C2H4, C2H2, CO)."}))


@dp.materialized_view(comment="Thermography findings: one row per finding with the component as the thermographer described it (free text), "
                              "temperatures, priority and the infrared and visible image files on the landing volume.")
def slv_eng_thermal_finding():
    return spark.sql("""
      SELECT concat(survey_id, '/', cast(regexp_extract(ir_image, 'IR_([0-9]+)', 1) AS INT)) record_id, survey_id,
             cast(regexp_extract(ir_image, 'IR_([0-9]+)', 1) AS INT) finding_no, site site_text, to_date(survey_date) survey_date, ir_image, visible_image,
             component component_text, cast(max_temp_c AS DOUBLE) max_temp_c, cast(reference_temp_c AS DOUBLE) reference_temp_c,
             cast(delta_t_c AS DOUBLE) delta_t_c, cast(ambient_c AS DOUBLE) ambient_c, cast(emissivity AS DOUBLE) emissivity, cast(load_pct AS INT) load_pct,
             severity, cast(regexp_extract(severity, '([0-9])', 1) AS INT) priority, recommendation FROM brz_thermography""")


@dp.materialized_view(comment="Pictures: site and asset photos, drone survey images and thermal images, with their free-text site and asset.")
def slv_eng_media():
    return spark.sql("""
      SELECT media_id, file, media_type, site site_text, asset_reference, to_timestamp(captured_at) captured_at, captured_by, source_system, caption,
             cast(gps_lat AS DOUBLE) lat, cast(gps_lon AS DOUBLE) lon FROM brz_media_register""")


@dp.materialized_view(comment="Safety incidents and near misses (HSE system), with the asset as the reporter described it.")
def slv_eng_incident():
    return spark.sql("""
      SELECT incident_no, to_date(event_date) event_date, site site_text, location location_text, asset_reference, job_type, event_type, description, cause,
             severity, controls, nullif(lesson_no, '') lesson_no, nullif(work_order, '') work_order, status FROM brz_safety_incident""")


@dp.materialized_view(comment="Lessons learned and the class of plant and job each applies to.")
def slv_eng_lesson():
    return spark.sql("""SELECT lesson_no, title, summary, applies_to_class, applies_to_job, controls, standard, to_date(issued_on) issued_on FROM brz_safety_lesson""")


@dp.materialized_view(comment="Fixed assets (SAP FI-AA) with values and replacement plan; equipment_id where the asset carries an equipment number.")
def slv_eng_fixed_asset():
    return spark.sql("""
      SELECT concat(a.ANLN1, '-', a.ANLN2) asset_no, a.ANLN1 main_asset_no, a.ANLN2 sub_number, a.ANLKL asset_class, a.TXT50 asset_text, nullif(a.EQUNR, '') sap_equnr,
             e.equipment_id equipment_id_by_key, a.site site_text, to_date(a.AKTIV, 'yyyyMMdd') capitalised_on,
             cast(a.acquisition_value_aud AS DOUBLE) acquisition_value_aud, cast(a.replacement_cost_aud AS DOUBLE) replacement_cost_aud,
             cast(a.written_down_value_aud AS DOUBLE) written_down_value_aud, cast(a.useful_life_years AS INT) useful_life_years,
             cast(a.remaining_life_years AS INT) remaining_life_years, cast(a.annual_maintenance_budget_aud AS DOUBLE) annual_maintenance_budget_aud,
             nullif(a.last_overhaul, '') last_overhaul, nullif(a.next_replacement, '') next_replacement, nullif(a.investment_reference, '') investment_reference
      FROM brz_finance_fixed_asset a LEFT JOIN slv_eng_equipment e ON e.sap_equnr = nullif(a.EQUNR, '')""")


@dp.materialized_view(comment="Stores: each material with its stock on hand and reserved per depot.")
def slv_eng_stock():
    return spark.sql("""
      SELECT m.MATNR material, m.MAKTX material_text, m.MATKL material_group, m.used_for, m.MEINS unit, cast(m.unit_price_aud AS DOUBLE) unit_price_aud,
             s.WERKS depot, s.LGORT storage_location, cast(s.LABST AS INT) on_hand, cast(s.reserved AS INT) reserved
      FROM brz_stores_material m LEFT JOIN brz_stores_stock s ON s.MATNR = m.MATNR""")


@dp.materialized_view(comment="Environment and approvals constraints by site name, address and title (free text: the fusion links them to the site).")
def slv_eng_site_constraint():
    return spark.sql("""
      SELECT record_id, site_name site_text, address address_text, lot lot_text, constraint_type, detail, reference, status, to_date(nullif(valid_until, '')) valid_until
      FROM brz_env_constraint""")


@dp.materialized_view(comment="Environmental features near the sites (GIS): layer (watercourse, access route, habitat, road works), name, buffer, the "
                              "site it was captured for (by the site's name, as the GIS layer holds it) and the geometry (GeoJSON).")
def slv_eng_env_feature():
    return spark.sql("""
      SELECT f.properties.layer kind, f.properties.name name, cast(f.properties.buffer_m AS INT) buffer_m, f.properties.site site_text, s.site_id, f.geometry_json
      FROM brz_env_feature f LEFT JOIN slv_eng_site s ON lower(s.name) = lower(f.properties.site)""")


@dp.materialized_view(comment="Power system study results per busbar and scenario, with the bus as the study tool names it (free text).")
def slv_eng_study_result():
    return spark.sql("""
      SELECT concat(study_id, '/', bus, '/', scenario) record_id, study_id, tool, bus bus_text, scenario, cast(fault_3ph_ka AS DOUBLE) fault_3ph_ka,
             cast(fault_1ph_ka AS DOUBLE) fault_1ph_ka, cast(switchgear_rating_ka AS DOUBLE) switchgear_rating_ka, cast(voltage_pu AS DOUBLE) voltage_pu,
             cast(voltage_rise_pct AS DOUBLE) voltage_rise_pct, cast(loading_pct AS DOUBLE) loading_pct, finding FROM brz_study_result""")


@dp.materialized_view(comment="Protection relay settings as applied, with the relay as protection engineering names it (site code, designation, REL).")
def slv_eng_protection_setting():
    return spark.sql("""
      SELECT concat(relay, '/', ansi_code, '/', function) record_id, relay relay_text, relay_model, ansi_code, function, setting, to_date(applied_on) applied_on,
             settings_version, approved_by FROM brz_protection_setting""")


# ------------------------------------------------------------------ silver: documents, drawings, P&IDs, substation configuration
@dp.materialized_view(comment="Document register (ProjectWise): one row per document file with its revision, status and functional location.")
def slv_eng_document():
    return spark.sql("""
      SELECT concat(document_number, '/', revision) document_key, document_number, revision, title, document_type, discipline, status, to_date(issued_on) issued_on,
             nullif(functional_location, '') functional_location, file, format, source_system, nullif(rendition, '') rendition, nullif(cad_extract, '') cad_extract
      FROM brz_edms_register""")


@dp.materialized_view(comment="CAD symbol blocks of the current single line diagrams, with the box of each on the sheet as fractions of the picture "
                              "(x0, y0 top left to x1, y1 bottom right), ready to overlay on the rendition.")
def slv_eng_cad_block():
    W, H = SHEET_MM
    return spark.sql(f"""
      SELECT document, revision, cast(sheet AS INT) sheet, block, tag, nullif(equipment_number, '') equipment_id,
             cast(x_mm AS DOUBLE) / {W} x0, 1 - (cast(y_mm AS DOUBLE) + cast(height_mm AS DOUBLE)) / {H} y0,
             (cast(x_mm AS DOUBLE) + cast(width_mm AS DOUBLE)) / {W} x1, 1 - cast(y_mm AS DOUBLE) / {H} y1, nullif(attributes, '') attributes
      FROM brz_edms_cad""")


def _dexpi_rows(text, path):
    """The items of one DEXPI file: equipment, piping components (valves, safety devices) and instrumentation functions, with their
    tag, class, description and position on the sheet; and the piping connections between them."""
    import xml.etree.ElementTree as ET
    ns = {"p": "http://www.dexpi.org/2014/Proteus"}
    root = ET.fromstring(text)
    dr = root.find("p:Drawing", ns)
    doc, rev, title = dr.get("Name"), dr.get("Revision"), dr.get("Title")
    items, conns = [], []
    for kind in ("Equipment", "PipingComponent", "ProcessInstrumentationFunction"):
        for el in root.iter(f"{{{ns['p']}}}{kind}"):
            attrs = {g.get("Name"): g.get("Value") for g in el.iter(f"{{{ns['p']}}}GenericAttribute")}
            loc = el.find("p:Position/p:Location", ns)
            items.append((doc, rev, title, el.get("ID"), el.get("TagName"), kind, el.get("ComponentClass"), attrs.get("Description"),
                          attrs.get("ProcessInstrumentationFunctionCategory"), attrs.get("SignalDestination"),
                          float(loc.get("X")) if loc is not None else None, float(loc.get("Y")) if loc is not None else None, path))
    for seg in root.iter(f"{{{ns['p']}}}PipingNetworkSegment"):
        c = seg.find("p:Connection", ns)
        if c is not None:
            conns.append((doc, rev, seg.get("ID"), c.get("FromID"), c.get("ToID"), seg.get("ComponentClass") or "PipingNetworkSegment", path))
    return items, conns


@dp.materialized_view(comment="P&ID items from the DEXPI exports: every equipment, piping component and instrumentation function with its tag, class, "
                              "description and position on the sheet (mm). The fusion maps each to the transformer component or site equipment it is.")
def slv_eng_pid_item():
    rows = []
    for r in spark.read.table("brz_pid_dexpi").collect():  # noqa: F821
        rows += _dexpi_rows(r.text, r._source_file)[0]
    return spark.createDataFrame(rows, "document_number string, revision string, title string, item_id string, tag string, item_kind string, "  # noqa: F821
                                       "component_class string, description string, category string, signal_destination string, x_mm double, y_mm double, "
                                       "_source_file string")


@dp.materialized_view(comment="P&ID piping connections from the DEXPI exports: which item connects to which.")
def slv_eng_pid_connection():
    rows = []
    for r in spark.read.table("brz_pid_dexpi").collect():  # noqa: F821
        rows += _dexpi_rows(r.text, r._source_file)[1]
    return spark.createDataFrame(rows, "document_number string, revision string, segment_id string, from_item string, to_item string, segment_class string, "  # noqa: F821
                                       "_source_file string")


@dp.materialized_view(comment="Substation configuration (IEC 61850 SCL): every conducting equipment per bay with the IEDs and logical nodes bound to it.")
def slv_eng_scl_equipment():
    import xml.etree.ElementTree as ET
    ns = "{http://www.iec.ch/61850/2003/SCL}"
    rows = []
    for r in spark.read.table("brz_scl_scd").collect():  # noqa: F821
        root = ET.fromstring(r.text)
        site = root.find(f"{ns}Header").get("id")
        for vl in root.iter(f"{ns}VoltageLevel"):
            for bay in vl.iter(f"{ns}Bay"):
                for ce in bay.iter(f"{ns}ConductingEquipment"):
                    lns = [f"{n.get('iedName')}/{n.get('ldInst')}/{n.get('lnClass')}{n.get('lnInst')}" for n in ce.iter(f"{ns}LNode")]
                    rows.append((site, vl.get("name"), bay.get("name"), ce.get("name"), ce.get("type"), ce.get("desc"),
                                 sorted({n.get("iedName") for n in ce.iter(f"{ns}LNode")}), lns, r._source_file))
    return spark.createDataFrame(rows, "site_id string, voltage_level string, bay string, designation string, scl_type string, description string, "  # noqa: F821
                                       "ieds array<string>, logical_nodes array<string>, _source_file string")


@dp.materialized_view(comment="What the document parser (ai_parse_document) read from each drawing rendition: title, title block, the text of the "
                              "figures (every label) and the tags found in it. The drawing agent compares it with the register.")
def slv_eng_drawing_text():
    return spark.sql("""
      WITH el AS (
        SELECT document_number, revision, width_px, height_px, e:type::string kind, e:content::string content, e:description::string description
        FROM brz_edms_parsed LATERAL VIEW explode(cast(parse_json(parsed):document:elements AS ARRAY<VARIANT>)) x AS e)
      SELECT document_number, revision, max(width_px) width_px, max(height_px) height_px,
             max(CASE WHEN kind = 'title' THEN content END) title_read,
             concat_ws(' / ', collect_list(CASE WHEN kind = 'text' AND content RLIKE 'Drawing No' THEN content END)) title_block_read,
             concat_ws(' / ', collect_list(CASE WHEN kind = 'figure' THEN content END)) figure_text,
             concat_ws(' ', collect_list(CASE WHEN kind = 'figure' THEN description END)) figure_description,
             array_distinct(flatten(collect_list(regexp_extract_all(content,
               '((?:CB|QS|RC|SW|NOT|IS|FS|CAP|STX)-[0-9]{2,4}|T[0-9](?![0-9])|[A-Z]{3}/[0-9]{0,3}[A-Z]+[0-9]*)', 1)))) tags_read,
             count(*) elements
      FROM el GROUP BY document_number, revision""")


# ------------------------------------------------------------------ gold
_EQ_COMMENTS = [
    ("equipment_id", "Equipment id (the twin's asset id; SAP INVNR)."), ("name", "Display name: operating designation and class (CB-601 circuit breaker)."),
    ("eq_class", "Equipment class code."), ("eq_class_label", "Equipment class."), ("parent_id", "Superior equipment."),
    ("site_id", "Site."), ("site_name", "Site name."), ("site_kind", "zone_substation or transmission_substation."), ("feeder_id", "Feeder, for feeder equipment."),
    ("bay", "Bay at the site."), ("bay_label", "Bay in words (incomer 1, transformer 1 bay, bus A)."), ("floc", "Functional location."),
    ("designation", "Operating designation (ADMS, or from the drawing where ADMS has none)."),
    ("designation_source", "Where the designation comes from: ADMS, or the drawing (fused) where ADMS has none."),
    ("legacy_tag", "Pre-2015 tag."), ("manufacturer", "Manufacturer."), ("model", "Model."), ("serial_number", "Serial number."),
    ("install_year", "Year installed."), ("age_years", "Age at the as-of day, years."), ("rated_kv", "Rated voltage, kV."),
    ("criticality", "Criticality A to C."), ("normally_open", "Normally open (ADMS)."), ("sap_equnr", "SAP equipment number."),
    ("characteristics", "Classification values (JSON)."), ("children", "Number of components under this equipment."),
    ("work_orders", "Work orders on record on this equipment."), ("open_work_orders", "Work orders not yet complete."),
    ("work_cost_aud", "Cost of the work orders on record, AUD."), ("open_notifications", "Open notifications (defects)."),
    ("notifications", "Notifications on record (faults, failures and defects)."), ("next_call_date", "Next preventive maintenance call due."),
    ("thermal_findings", "Thermography findings on record."), ("worst_thermal_priority", "Most urgent thermography priority on record (1 most urgent)."),
    ("latest_thermal_delta_c", "Temperature rise at the latest thermography finding, C."),
    ("oil_samples", "Oil samples on record (transformers)."), ("latest_oil_condition", "Laboratory condition code of the latest sample (1 normal to 4 act)."),
    ("latest_tdcg_ppm", "Total dissolved combustible gas at the latest sample, ppm."), ("incidents", "Safety incidents linked to the equipment."),
    ("documents", "Documents linked to the equipment."), ("pictures", "Pictures linked to the equipment."),
    ("replacement_cost_aud", "Replacement cost (fixed asset register), AUD."), ("written_down_value_aud", "Written down value, AUD."),
    ("remaining_life_years", "Remaining useful life (finance), years."), ("next_replacement", "Planned replacement (finance)."),
    ("customers_at_risk", "Customers supplied through the equipment (its own count, or its feeder's or site's)."),
    ("failure_probability", "Probability of a failure in the next 12 months: the class base rate, raised for age, open defects, thermal and oil condition."),
    ("consequence_aud", "Cost of a failure: replacement or repair, and the customers' outage at 4 hours and 40 dollars per customer hour, AUD."),
    ("risk_aud", "Annualised risk: failure probability times consequence, AUD."), ("lat", "Latitude of the site or feeder device."), ("lon", "Longitude.")]


@dp.materialized_view(comment="Engineering equipment: one row per item with its keys, designation (ADMS or the drawing), condition, work, finance "
                              "and a risk estimate. The Asset 360 view and Genie read it.")
def gld_eng_equipment():
    df = spark.sql(f"""
      WITH e AS (SELECT * FROM slv_eng_equipment),
      lbl AS (SELECT code, label FROM ref_label WHERE domain = 'eq_class'),
      fd AS (SELECT equipment_id, first(designation) designation FROM fus_designation GROUP BY equipment_id),
      kids AS (SELECT parent_id equipment_id, count(*) children FROM e WHERE parent_id IS NOT NULL GROUP BY parent_id),
      wo AS (SELECT asset_id equipment_id, count(*) work_orders, count_if(status <> 'TECO') open_work_orders, sum(cost_aud) work_cost_aud
             FROM slv_work_order GROUP BY asset_id),
      nt AS (SELECT asset_id equipment_id, count(*) notifications, count_if(is_open) open_notifications FROM slv_defect GROUP BY asset_id),
      mc AS (SELECT equipment_id, min(due_date) next_call_date FROM slv_eng_maintenance_call GROUP BY equipment_id),
      lk AS (SELECT source, record_id, equipment_id FROM fus_link WHERE status = 'linked'),
      th AS (SELECT l.equipment_id, count(*) thermal_findings, min(t.priority) worst_thermal_priority, max_by(t.delta_t_c, t.survey_date) latest_thermal_delta_c
             FROM slv_eng_thermal_finding t JOIN lk l ON l.source = 'thermal' AND l.record_id = t.record_id GROUP BY l.equipment_id),
      oil AS (SELECT l.equipment_id, count(*) oil_samples, max_by(o.condition_code, o.sample_date) latest_oil_condition, max_by(o.tdcg_ppm, o.sample_date) latest_tdcg_ppm
              FROM slv_eng_oil_sample o JOIN lk l ON l.source = 'lims' AND l.record_id = o.lab_sample_no GROUP BY l.equipment_id),
      inc AS (SELECT equipment_id, count(*) incidents FROM lk WHERE source = 'incident' GROUP BY equipment_id),
      docs AS (SELECT equipment_id, count(DISTINCT record_id) documents FROM lk WHERE source = 'document' GROUP BY equipment_id),
      pics AS (SELECT equipment_id, count(*) pictures FROM lk WHERE source = 'media' GROUP BY equipment_id),
      fa AS (SELECT coalesce(f.equipment_id_by_key, l.equipment_id) equipment_id, sum(f.replacement_cost_aud) replacement_cost_aud,
                    sum(f.written_down_value_aud) written_down_value_aud, min(f.remaining_life_years) remaining_life_years, min(f.next_replacement) next_replacement
             FROM slv_eng_fixed_asset f LEFT JOIN lk l ON l.source = 'finance' AND l.record_id = f.asset_no
             WHERE coalesce(f.equipment_id_by_key, l.equipment_id) IS NOT NULL GROUP BY 1),
      imp AS (SELECT equipment_id, customers_downstream FROM gld_customer_impact),
      ntx AS (SELECT site_id, count(*) n FROM e WHERE eq_class = 'TRANSFORMER' GROUP BY site_id),
      geo AS (SELECT asset_id, lat, lon FROM slv_asset)
      SELECT e.equipment_id,
             trim(concat_ws(' ', coalesce(e.adms_designation, fd.designation), lower(coalesce(lbl.label, e.eq_class)))) name,
             e.eq_class, coalesce(lbl.label, initcap(replace(e.eq_class, '_', ' '))) eq_class_label, e.parent_id, e.site_id, s.name site_name, s.site_kind,
             e.feeder_id, e.bay,
             CASE WHEN e.bay RLIKE '^IN[0-9]$' THEN concat('incomer ', substr(e.bay, 3)) WHEN e.bay RLIKE '^TX[0-9]$' THEN concat('transformer ', substr(e.bay, 3), ' bay')
                  WHEN e.bay RLIKE '^BUS[A-Z]$' THEN concat('bus ', substr(e.bay, 4)) WHEN e.bay = 'BS' THEN 'bus section' WHEN e.bay = 'HVBT' THEN 'HV bus tie'
                  WHEN e.bay = 'HVBUS' THEN 'HV busbar' WHEN e.bay RLIKE '^CAP[0-9]$' THEN 'capacitor bank bay' WHEN e.bay = 'SVC' THEN 'station services'
                  WHEN e.bay RLIKE '^F[0-9]+$' THEN concat('feeder ', cast(substr(e.bay, 2) AS INT), ' bay') WHEN e.bay RLIKE '^OUT[0-9]+$' THEN concat('outgoing circuit ', substr(e.bay, 4))
                  WHEN e.feeder_id IS NOT NULL THEN concat('feeder ', e.feeder_id) END bay_label,
             e.floc, coalesce(e.adms_designation, fd.designation) designation,
             CASE WHEN e.adms_designation IS NOT NULL THEN 'ADMS' WHEN fd.designation IS NOT NULL THEN 'Drawing (fused)' END designation_source,
             e.legacy_tag, e.manufacturer, e.model, e.serial_number, e.install_year, year(DATE'{AS_OF}') - e.install_year age_years, e.rated_kv, e.criticality,
             coalesce(e.normally_open, false) normally_open, e.sap_equnr, e.characteristics, coalesce(kids.children, 0) children,
             coalesce(wo.work_orders, 0) work_orders, coalesce(wo.open_work_orders, 0) open_work_orders, round(coalesce(wo.work_cost_aud, 0), 2) work_cost_aud,
             coalesce(nt.open_notifications, 0) open_notifications, coalesce(nt.notifications, 0) notifications, mc.next_call_date,
             coalesce(th.thermal_findings, 0) thermal_findings, th.worst_thermal_priority, th.latest_thermal_delta_c,
             coalesce(oil.oil_samples, 0) oil_samples, oil.latest_oil_condition, round(oil.latest_tdcg_ppm, 1) latest_tdcg_ppm,
             coalesce(inc.incidents, 0) incidents, coalesce(docs.documents, 0) documents, coalesce(pics.pictures, 0) pictures,
             fa.replacement_cost_aud, fa.written_down_value_aud, fa.remaining_life_years, fa.next_replacement,
             cast(coalesce(i1.customers_downstream, i2.customers_downstream, i3.customers_downstream,
                           i4.customers_downstream / CASE WHEN e.eq_class IN ('TRANSFORMER') OR e.bay RLIKE '^TX' THEN greatest(ntx.n, 1) ELSE 1 END) AS BIGINT) customers_at_risk,
             coalesce(g1.lat, g2.lat, s.lat) lat, coalesce(g1.lon, g2.lon, s.lon) lon
      FROM e LEFT JOIN lbl ON lbl.code = e.eq_class LEFT JOIN fd USING (equipment_id) LEFT JOIN slv_eng_site s ON s.site_id = e.site_id
      LEFT JOIN kids USING (equipment_id) LEFT JOIN wo USING (equipment_id) LEFT JOIN nt USING (equipment_id) LEFT JOIN mc USING (equipment_id)
      LEFT JOIN th USING (equipment_id) LEFT JOIN oil USING (equipment_id) LEFT JOIN inc USING (equipment_id) LEFT JOIN docs USING (equipment_id)
      LEFT JOIN pics USING (equipment_id) LEFT JOIN fa USING (equipment_id)
      LEFT JOIN imp i1 ON i1.equipment_id = e.equipment_id LEFT JOIN imp i2 ON i2.equipment_id = e.parent_id
      LEFT JOIN imp i3 ON i3.equipment_id = concat(e.feeder_id, '-CB01') LEFT JOIN imp i4 ON i4.equipment_id = e.site_id
      LEFT JOIN ntx ON ntx.site_id = e.site_id LEFT JOIN geo g1 ON g1.asset_id = e.equipment_id LEFT JOIN geo g2 ON g2.asset_id = e.parent_id""")
    # the risk estimate: a class base rate raised for age, open defects and condition; the consequence is the repair or replacement and the
    # customers' outage (4 hours at 40 dollars a customer hour)
    base = F.create_map(*[F.lit(x) for kv in {"TRANSFORMER": 0.012, "CIRCUIT_BREAKER": 0.02, "RECLOSER": 0.035, "GAS_SWITCH": 0.02, "ISOLATOR": 0.01,
                                              "CAPACITOR_BANK": 0.05, "FUSE": 0.03, "DISTRIBUTION_SUBSTATION": 0.01, "DC_SYSTEM": 0.03,
                                              "BUSHING": 0.008, "TAP_CHANGER": 0.015}.items() for x in kv])
    p = (F.coalesce(base[F.col("eq_class")], F.lit(0.01))
         * (1 + F.greatest(F.lit(0), F.coalesce(F.col("age_years"), F.lit(20)) - 30) / 20.0)
         * (1 + 0.6 * F.col("open_notifications"))
         * F.when(F.col("worst_thermal_priority") == 1, 6).when(F.col("worst_thermal_priority") == 2, 2.5).otherwise(1)
         * F.when(F.col("latest_oil_condition") >= 3, 4).when(F.col("latest_oil_condition") == 2, 1.6).otherwise(1))
    df = (df.withColumn("failure_probability", F.round(F.least(F.lit(0.9), p), 4))
            .withColumn("consequence_aud", F.round(F.coalesce(F.col("replacement_cost_aud"), F.lit(15000.0)) * 0.35
                                                   + F.coalesce(F.col("customers_at_risk"), F.lit(0)) * 4 * 40.0, 0))
            .withColumn("risk_aud", F.round(F.col("failure_probability") * F.col("consequence_aud"), 0)))
    return _cm(df, _EQ_COMMENTS)


@dp.materialized_view(comment="Sites for the Asset 360 site view: address and title, location, the constraints on the site (environment and approvals) "
                              "and the environmental features near it.")
def gld_eng_site():
    df = spark.sql("""
      WITH c AS (SELECT l.equipment_id site_id, collect_list(named_struct('type', c.constraint_type, 'detail', c.detail, 'reference', c.reference,
                        'status', c.status, 'valid_until', cast(c.valid_until AS STRING))) constraints
                 FROM slv_eng_site_constraint c JOIN fus_link l ON l.source = 'environment' AND l.record_id = c.record_id AND l.status = 'linked' GROUP BY 1),
      f AS (SELECT site_id, concat('{"type":"FeatureCollection","features":[', array_join(collect_list(concat('{"type":"Feature","properties":',
                   to_json(named_struct('kind', kind, 'name', name, 'buffer_m', buffer_m)), ',"geometry":', geometry_json, '}')), ','), ']}') features_geojson,
                   collect_list(concat(initcap(replace(kind, '_', ' ')), ': ', name, coalesce(concat(' (', buffer_m, ' m buffer)'), ''))) feature_notes
            FROM slv_eng_env_feature WHERE site_id IS NOT NULL GROUP BY site_id),
      eq AS (SELECT site_id, count(*) equipment FROM slv_eng_equipment GROUP BY site_id)
      SELECT s.*, coalesce(c.constraints, array()) constraints, f.features_geojson, coalesce(f.feature_notes, array()) feature_notes, coalesce(eq.equipment, 0) equipment
      FROM slv_eng_site s LEFT JOIN c USING (site_id) LEFT JOIN f USING (site_id) LEFT JOIN eq USING (site_id)""")
    return df


@dp.materialized_view(comment="Every record linked to every equipment, from every source system, one row each: work orders, notifications (faults and "
                              "defects), maintenance calls, oil samples, thermography findings, safety incidents, fixed assets, relay settings, study "
                              "results, pictures, documents and site constraints. link_method says how the link was made (key, rule, agent or manual).")
def gld_eng_record():
    df = spark.sql("""
      WITH eq AS (SELECT equipment_id, site_id FROM slv_eng_equipment),
      lk AS (SELECT * FROM fus_link WHERE status = 'linked'),
      wo AS (
        SELECT w.asset_id equipment_id, 'work_order' record_type, 'SAP PM' source_system, w.order_id record_id, w.created_date record_date, w.description title,
               coalesce(ls.label, w.status) status, coalesce(lt.label, w.order_type) severity, w.cost_aud, CAST(NULL AS DOUBLE) value_num,
               to_json(named_struct('order_type', w.order_type, 'completed', cast(w.completed_date AS STRING), 'notification', w.notification_id)) detail,
               CAST(NULL AS STRING) file, 'key' link_method, CAST(1 AS DOUBLE) link_confidence
        FROM slv_work_order w JOIN eq ON eq.equipment_id = w.asset_id
        LEFT JOIN ref_label lt ON lt.domain = 'order_type' AND lt.code = w.order_type LEFT JOIN ref_label ls ON ls.domain = 'order_status' AND ls.code = w.status),
      nt AS (
        SELECT d.asset_id, 'notification', 'SAP PM', d.notification_id, d.created_date, coalesce(l.label, d.defect_code),
               CASE WHEN d.is_open THEN 'Open' ELSE 'Closed' END, concat('Priority ', d.priority), CAST(NULL AS DOUBLE), CAST(NULL AS DOUBLE),
               to_json(named_struct('code', d.defect_code, 'text', d.description, 'age_days', d.age_days)), CAST(NULL AS STRING), 'key', CAST(1 AS DOUBLE)
        FROM slv_defect d JOIN eq ON eq.equipment_id = d.asset_id LEFT JOIN ref_label l ON l.domain = 'defect' AND l.code = d.defect_code),
      mc AS (
        SELECT c.equipment_id, 'maintenance_call', 'SAP PM', c.call_no, c.due_date, c.task, c.status, coalesce(lt.label, c.order_type), c.estimated_cost_aud,
               CAST(NULL AS DOUBLE), to_json(named_struct('order_type', c.order_type)), CAST(NULL AS STRING), 'key', CAST(1 AS DOUBLE)
        FROM slv_eng_maintenance_call c LEFT JOIN ref_label lt ON lt.domain = 'order_type' AND lt.code = c.order_type),
      oil AS (
        SELECT l.equipment_id, 'oil_sample', 'LIMS', o.lab_sample_no, o.sample_date, concat('Oil sample, ', o.sample_point),
               CASE o.condition_code WHEN 1 THEN 'Normal' WHEN 2 THEN 'Caution' WHEN 3 THEN 'Warning' ELSE 'Act now' END, concat('Condition ', o.condition_code),
               CAST(NULL AS DOUBLE), o.tdcg_ppm,
               to_json(named_struct('h2', o.h2_ppm, 'ch4', o.ch4_ppm, 'c2h6', o.c2h6_ppm, 'c2h4', o.c2h4_ppm, 'c2h2', o.c2h2_ppm, 'co', o.co_ppm, 'co2', o.co2_ppm,
                                    'moisture', o.moisture_ppm, 'acidity', o.acidity_mgkoh_g, 'breakdown_kv', o.breakdown_kv, 'furan', o.furan_2fal_ppm,
                                    'interpretation', o.lab_interpretation, 'serial_as_written', o.serial_number_as_written, 'client_reference', o.client_reference,
                                    'laboratory', o.laboratory)),
               CAST(NULL AS STRING), l.method, l.confidence
        FROM slv_eng_oil_sample o JOIN lk l ON l.source = 'lims' AND l.record_id = o.lab_sample_no),
      th AS (
        SELECT l.equipment_id, 'thermal_finding', 'Thermography', t.record_id, t.survey_date, t.component_text, t.recommendation, t.severity, CAST(NULL AS DOUBLE),
               t.delta_t_c, to_json(named_struct('max_c', t.max_temp_c, 'ref_c', t.reference_temp_c, 'delta_c', t.delta_t_c, 'ambient_c', t.ambient_c,
                                                  'load_pct', t.load_pct, 'survey', t.survey_id, 'visible_image', t.visible_image, 'site_as_written', t.site_text)),
               t.ir_image, l.method, l.confidence
        FROM slv_eng_thermal_finding t JOIN lk l ON l.source = 'thermal' AND l.record_id = t.record_id),
      inc AS (
        SELECT l.equipment_id, 'incident', 'HSE', i.incident_no, i.event_date, concat(i.event_type, ': ', i.description), i.status, i.severity, CAST(NULL AS DOUBLE),
               CAST(NULL AS DOUBLE), to_json(named_struct('cause', i.cause, 'controls', i.controls, 'lesson', i.lesson_no, 'job', i.job_type, 'location', i.location_text,
                                                          'asset_as_written', i.asset_reference, 'work_order', i.work_order)),
               CAST(NULL AS STRING), l.method, l.confidence
        FROM slv_eng_incident i JOIN lk l ON l.source = 'incident' AND l.record_id = i.incident_no),
      fa AS (
        SELECT coalesce(f.equipment_id_by_key, l.equipment_id), 'fixed_asset', 'SAP FI-AA', f.asset_no, f.capitalised_on, f.asset_text, f.next_replacement, f.asset_class,
               f.replacement_cost_aud, f.written_down_value_aud,
               to_json(named_struct('acquisition', f.acquisition_value_aud, 'replacement', f.replacement_cost_aud, 'wdv', f.written_down_value_aud,
                                    'life', f.useful_life_years, 'remaining', f.remaining_life_years, 'budget', f.annual_maintenance_budget_aud,
                                    'last_overhaul', f.last_overhaul, 'next_replacement', f.next_replacement, 'investment', f.investment_reference)),
               CAST(NULL AS STRING), CASE WHEN f.equipment_id_by_key IS NOT NULL THEN 'key' ELSE l.method END,
               CASE WHEN f.equipment_id_by_key IS NOT NULL THEN CAST(1 AS DOUBLE) ELSE l.confidence END
        FROM slv_eng_fixed_asset f LEFT JOIN lk l ON l.source = 'finance' AND l.record_id = f.asset_no
        WHERE coalesce(f.equipment_id_by_key, l.equipment_id) IS NOT NULL),
      ps AS (
        SELECT l.equipment_id, 'protection_setting', 'Protection settings', p.record_id, p.applied_on, concat(p.ansi_code, ' ', p.function), p.settings_version,
               p.relay_model, CAST(NULL AS DOUBLE), CAST(NULL AS DOUBLE),
               to_json(named_struct('setting', p.setting, 'relay', p.relay_text, 'approved_by', p.approved_by)), CAST(NULL AS STRING), l.method, l.confidence
        FROM slv_eng_protection_setting p JOIN lk l ON l.source = 'protection' AND l.record_id = p.record_id),
      st AS (
        SELECT l.equipment_id, 'study_result', 'PowerFactory', s.record_id, CAST(NULL AS DATE), concat(s.scenario, ': ', s.finding), s.study_id, s.tool,
               CAST(NULL AS DOUBLE), s.voltage_rise_pct,
               to_json(named_struct('fault_3ph_ka', s.fault_3ph_ka, 'fault_1ph_ka', s.fault_1ph_ka, 'rating_ka', s.switchgear_rating_ka, 'voltage_pu', s.voltage_pu,
                                    'voltage_rise_pct', s.voltage_rise_pct, 'loading_pct', s.loading_pct, 'bus', s.bus_text)),
               CAST(NULL AS STRING), l.method, l.confidence
        FROM slv_eng_study_result s JOIN lk l ON l.source = 'study' AND l.record_id = s.record_id),
      md AS (
        SELECT l.equipment_id, 'picture', m.source_system, m.media_id, cast(m.captured_at AS DATE), m.caption, m.media_type, m.captured_by, CAST(NULL AS DOUBLE),
               CAST(NULL AS DOUBLE), to_json(named_struct('captured_at', cast(m.captured_at AS STRING), 'asset_as_written', m.asset_reference, 'site_as_written', m.site_text)),
               m.file, l.method, l.confidence
        FROM slv_eng_media m JOIN lk l ON l.source = 'media' AND l.record_id = m.file),
      dc AS (
        SELECT l.equipment_id, 'document', d.source_system, d.document_key, d.issued_on, d.title, d.status, d.document_type, CAST(NULL AS DOUBLE), CAST(NULL AS DOUBLE),
               to_json(named_struct('number', d.document_number, 'revision', d.revision, 'format', d.format, 'rendition', d.rendition, 'discipline', d.discipline)),
               d.file, l.method, l.confidence
        FROM (SELECT document_key, first(document_number) document_number, first(revision) revision, first(title) title, first(document_type) document_type,
                     first(discipline) discipline, first(status) status, first(issued_on) issued_on, first(source_system) source_system,
                     coalesce(max(CASE WHEN format = 'PDF' THEN file END), max(file)) file, max(rendition) rendition,
                     concat_ws(', ', collect_set(format)) format
              FROM slv_eng_document GROUP BY document_key) d JOIN lk l ON l.source = 'document' AND l.record_id = d.document_key),
      sc AS (
        SELECT l.equipment_id, 'site_constraint', 'Environment and approvals', c.record_id, CAST(NULL AS DATE), concat(c.constraint_type, ': ', c.detail), c.status,
               c.constraint_type, CAST(NULL AS DOUBLE), CAST(NULL AS DOUBLE),
               to_json(named_struct('reference', c.reference, 'valid_until', cast(c.valid_until AS STRING), 'site_as_written', c.site_text, 'address_as_written', c.address_text)),
               CAST(NULL AS STRING), l.method, l.confidence
        FROM slv_eng_site_constraint c JOIN lk l ON l.source = 'environment' AND l.record_id = c.record_id),
      ied AS (
        SELECT e.equipment_id, 'automation', 'Substation configuration (IEC 61850)', concat(x.site_id, '/', x.bay, '/', x.designation), CAST(NULL AS DATE),
               concat('Bound to ', array_join(x.ieds, ', ')), x.voltage_level, x.scl_type, CAST(NULL AS DOUBLE), CAST(NULL AS DOUBLE),
               to_json(named_struct('logical_nodes', x.logical_nodes, 'description', x.description)), CAST(NULL AS STRING), 'rule', CAST(1 AS DOUBLE)
        FROM slv_eng_scl_equipment x JOIN gld_eng_equipment e ON e.site_id = x.site_id AND e.designation = x.designation AND e.bay = x.bay)
      SELECT r.*, eq.site_id FROM (
        SELECT * FROM wo UNION ALL SELECT * FROM nt UNION ALL SELECT * FROM mc UNION ALL SELECT * FROM oil UNION ALL SELECT * FROM th UNION ALL
        SELECT * FROM inc UNION ALL SELECT * FROM fa UNION ALL SELECT * FROM ps UNION ALL SELECT * FROM st UNION ALL SELECT * FROM md UNION ALL
        SELECT * FROM dc UNION ALL SELECT * FROM sc UNION ALL SELECT * FROM ied) r
      LEFT JOIN (SELECT equipment_id, site_id FROM slv_eng_equipment UNION ALL SELECT site_id, site_id FROM slv_eng_site) eq USING (equipment_id)""")
    return _cm(df, [
        ("equipment_id", "Equipment (or site) the record is about."), ("site_id", "Site."),
        ("record_type", "work_order, notification, maintenance_call, oil_sample, thermal_finding, incident, fixed_asset, protection_setting, study_result, "
                        "picture, document, site_constraint or automation."),
        ("source_system", "System the record came from."), ("record_id", "Record id in its source system."), ("record_date", "Date of the record."),
        ("title", "What the record says, in a line."), ("status", "Status in its source system."), ("severity", "Type, priority or severity."),
        ("cost_aud", "Cost, AUD (work orders, calls, replacement cost)."), ("value_num", "The record's main measure: TDCG ppm for oil, temperature rise for "
                                                                                  "thermography, written down value for fixed assets, voltage rise for studies."),
        ("detail", "Every other field of the record, as JSON."), ("file", "File on the landing volume (an image or document), relative to the volume."),
        ("link_method", "How the record was linked to the equipment: key (an id both systems hold), rule (a pattern in the text), agent (the "
                        "Foundation Model agent, accepted) or manual (a reviewer)."), ("link_confidence", "Confidence of the link, 0 to 1.")])


@dp.materialized_view(comment="Documents per equipment and site: the drawings and documents the register holds, with their files on the landing volume "
                              "and what the parser read from each drawing.")
def gld_eng_document():
    return spark.sql("""
      WITH files AS (SELECT document_key, document_number, revision, first(title) title, first(document_type) document_type, first(discipline) discipline,
                            first(status) status, first(issued_on) issued_on, first(functional_location) functional_location, first(source_system) source_system,
                            max(CASE WHEN format = 'PDF' THEN file END) pdf_file, max(CASE WHEN format = 'DEXPI XML' THEN file END) dexpi_file,
                            max(rendition) rendition, max(cad_extract) cad_extract
                     FROM slv_eng_document GROUP BY document_key, document_number, revision),
      links AS (SELECT record_id document_key, collect_set(equipment_id) equipment_ids, min(method) link_method FROM fus_link
                WHERE source = 'document' AND status = 'linked' GROUP BY record_id),
      hs AS (SELECT concat(document, '/', revision) document_key, count(*) hotspots FROM slv_eng_cad_block GROUP BY 1)
      SELECT f.*, coalesce(l.equipment_ids, array()) equipment_ids, l.link_method, coalesce(hs.hotspots, 0) hotspots,
             t.title_read, t.title_block_read, t.tags_read, t.width_px, t.height_px
      FROM files f LEFT JOIN links l USING (document_key) LEFT JOIN hs USING (document_key)
      LEFT JOIN slv_eng_drawing_text t ON t.document_number = f.document_number AND t.revision = f.revision""")


@dp.materialized_view(comment="Hotspots on the drawing renditions: each symbol on a current single line diagram with its box (fractions of the picture) "
                              "and the equipment it is, so a click on the drawing opens that equipment.")
def gld_eng_hotspot():
    return spark.sql("""
      SELECT b.document document_number, b.revision, b.block, b.tag, coalesce(b.equipment_id, l.equipment_id) equipment_id,
             CASE WHEN b.equipment_id IS NOT NULL THEN 'cad_extract' WHEN l.equipment_id IS NOT NULL THEN l.method END link_method,
             round(least(b.x0, b.x1), 5) x0, round(least(b.y0, b.y1), 5) y0, round(greatest(b.x0, b.x1), 5) x1, round(greatest(b.y0, b.y1), 5) y1
      FROM slv_eng_cad_block b
      LEFT JOIN fus_link l ON l.source = 'drawing' AND l.status = 'linked' AND l.record_id = concat(b.document, '/', b.revision, '/', b.tag)
      WHERE b.tag IS NOT NULL""")


@dp.materialized_view(comment="Drawing against the register: what the drawing agent found on each single line diagram that differs from the equipment "
                              "register (a tag that differs from the designation, a device drawn but no longer in the field, equipment missing).")
def gld_eng_drawing_check():
    return spark.sql("SELECT * FROM fus_drawing_check")


@dp.materialized_view(comment="P&ID items with the equipment each is: the transformer component (conservator, tap changer, radiators, Buchholz relay, "
                              "breather, indicators, fans, gas monitor) or the site's fire and oil containment plant. Items with no equipment (valves, "
                              "pipework, a fan the design shows but the unit does not have) are left unmapped for the P&ID merge to show.")
def gld_eng_pid_item():
    return spark.sql("""
      SELECT i.document_number, i.revision, i.title, i.item_id, i.tag, i.item_kind, i.component_class, i.description, i.category, i.signal_destination, i.x_mm, i.y_mm,
             CASE WHEN l.status = 'linked' THEN l.equipment_id END equipment_id, l.method link_method, l.confidence link_confidence, l.rationale link_note,
             l.status link_status
      FROM slv_eng_pid_item i
      LEFT JOIN fus_link l ON l.source = 'pid' AND l.record_id = concat(i.document_number, '/', i.revision, '/', i.tag)""")


@dp.materialized_view(comment="The fusion review queue: records the agents linked with less confidence, or could not link, with the candidates they weighed "
                              "and their reasoning. A reviewer accepts, rejects or relinks each in the app.")
def gld_eng_fusion_case():
    return spark.sql("SELECT * FROM fus_case")


@dp.materialized_view(comment="Fusion run summary per source system: records, links by key, rule, agent and manual, cases for review, unmatched, and the "
                              "share confirmed against the generator's ground truth.")
def gld_eng_fusion_summary():
    return spark.sql("SELECT * FROM fus_run")


@dp.materialized_view(comment="Feeder devices in trunk order: each device on each feeder with its depth from the feeder breaker, operating designation and "
                              "customers behind it, for the feeder single line diagram.")
def gld_eng_feeder_device():
    return spark.sql("""
      SELECT m.feeder_id, m.equipment_id device_id, m.cim_class, m.depth, m.parent_equipment, e.designation, e.eq_class, e.eq_class_label, e.normally_open,
             i.customers_downstream, i.life_support_downstream
      FROM slv_feeder_membership m JOIN gld_eng_equipment e ON e.equipment_id = m.equipment_id
      LEFT JOIN gld_customer_impact i ON i.equipment_id = m.equipment_id
      WHERE e.eq_class IN ('CIRCUIT_BREAKER', 'RECLOSER', 'GAS_SWITCH', 'FUSE', 'SWER_ISOLATOR', 'NOP', 'DISTRIBUTION_SUBSTATION')""")


@dp.materialized_view(comment="Lessons learned with the class of plant and job each applies to, for the job package and the safety panel.")
def gld_eng_lesson():
    return spark.sql("SELECT * FROM slv_eng_lesson")


@dp.materialized_view(comment="Stores stock for the job package: each material with stock on hand and free (on hand less reserved) per depot.")
def gld_eng_stock():
    return spark.sql("SELECT *, greatest(coalesce(on_hand, 0) - coalesce(reserved, 0), 0) free_stock FROM slv_eng_stock WHERE depot IS NOT NULL")  # noqa: F821
