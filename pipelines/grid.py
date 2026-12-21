# The national grid beyond the distributor's own network, from the landing volume to gold: the transmission substations, lines and
# power stations (Geoscience Australia's layers), AEMO's regions and interconnectors, the distributor's transmission connection points
# (where its bulk supply points meet the transmission company's 330 kV network) and the transmission companies' easement vegetation
# surveys. The app's zoom out (from any site up to the national grid) reads the gold marts through Lakebase (serving/tables_grid.py).
#
# Bronze holds each file as landed. Silver conforms the layers: one row per node (substation, converter station or power station) with
# its region, and one row per line with its two ends resolved by name (the national layers carry the end substations' names, not keys).
from pyspark import pipelines as dp
from pyspark.sql import functions as F

LANDING = spark.conf.get("atlas.landing")  # noqa: F821


def _cm(df, comments):
    """Select the columns in order, each with the comment the Unity Catalog column and the Lakebase copy carry."""
    return df.select(*[F.col(c).alias(c, metadata={"comment": t}) for c, t in comments])


def _meta(df):
    return df.withColumn("_source_file", F.col("_metadata.file_path")).withColumn("_ingested_at", F.current_timestamp())


def _geojson(rel):
    f = _meta(spark.read.option("multiLine", True).json(f"{LANDING}/{rel}"))  # noqa: F821
    return (f.select("_source_file", "_ingested_at", F.explode("features").alias("ft"))
            .select("_source_file", "_ingested_at", "ft.properties.*", F.to_json("ft.geometry").alias("geometry_json")))


def _csv(rel):
    return _meta(spark.read.option("header", True).option("escape", '"').option("multiLine", True).csv(f"{LANDING}/{rel}"))  # noqa: F821


# ------------------------------------------------------------------ bronze
@dp.materialized_view(comment="National electricity infrastructure: transmission substations, converter stations and the distributor's bulk "
                              "supply points (owned by the transmission company), as landed (GeoJSON, GDA2020).")
def brz_grid_substation():
    return _geojson("grid/ga/electricity_transmission_substations.geojson")


@dp.materialized_view(comment="National electricity infrastructure: major power stations, as landed (GeoJSON, GDA2020).")
def brz_grid_power_station():
    return _geojson("grid/ga/major_power_stations.geojson")


@dp.materialized_view(comment="National electricity infrastructure: transmission lines with their end substations, as landed (GeoJSON, GDA2020).")
def brz_grid_line():
    return _geojson("grid/ga/electricity_transmission_lines.geojson")


@dp.materialized_view(comment="AEMO interconnectors between the NEM regions (MMS INTERCONNECTOR ids), with indicative nominal limits and their "
                              "lines, as landed (CSV).")
def brz_grid_interconnector():
    return _csv("grid/aemo/interconnectors.csv")


@dp.materialized_view(comment="AEMO NEM regions (MMS REGION) and the separate systems beside them, as landed (CSV).")
def brz_grid_region():
    return _csv("grid/aemo/regions.csv")


@dp.materialized_view(comment="The distributor's register of transmission connection points (TNI, loss factor, agreed maximum demand), as landed (CSV).")
def brz_grid_connection_point():
    return _csv("grid/connection_points.csv")


@dp.materialized_view(comment="Transmission companies' easement vegetation surveys (aerial LiDAR) by line section, one file per company and year, "
                              "as landed (CSV).")
def brz_grid_easement_veg():
    return _csv("grid/easement/*_easement_vegetation_*.csv")


# ------------------------------------------------------------------ silver
# the market region of a node: the NEM regions by state, and the separate systems by where they are (Mount Isa west of 141.5 degrees;
# the Pilbara north of 24 degrees south; the Northern Territory's three systems by latitude)
REGION_SQL = """CASE STATE WHEN 'Queensland' THEN IF(lon < 141.5, 'NWQ', 'QLD1')
                           WHEN 'New South Wales' THEN 'NSW1' WHEN 'Australian Capital Territory' THEN 'NSW1'
                           WHEN 'Victoria' THEN 'VIC1' WHEN 'South Australia' THEN 'SA1' WHEN 'Tasmania' THEN 'TAS1'
                           WHEN 'Western Australia' THEN IF(lat > -24, 'NWIS', 'SWIS')
                           WHEN 'Northern Territory' THEN CASE WHEN lat > -16 THEN 'DKIS' WHEN lat < -22 THEN 'ASIS' ELSE 'TCIS' END END"""


@dp.materialized_view(comment="Grid nodes: every transmission substation, converter station and major power station, one row each, with its "
                              "market region and highest voltage.")
def slv_grid_node():
    pt = lambda df: (df.withColumn("lon", F.get_json_object("geometry_json", "$.coordinates[0]").cast("double"))
                       .withColumn("lat", F.get_json_object("geometry_json", "$.coordinates[1]").cast("double")))
    subs = pt(spark.read.table("brz_grid_substation")).select(  # noqa: F821
        "FEATUREID", "NAME", "CLASS", "OPERATOR", "STATE", "OPERATIONALSTATUS", "VOLTAGEKV", "COMMENT", "lat", "lon",
        F.lit(None).cast("string").alias("PRIMARYFUELTYPE"), F.col("STORAGEMW").cast("double").alias("MW"))
    gens = pt(spark.read.table("brz_grid_power_station")).select(  # noqa: F821
        "FEATUREID", "NAME", "CLASS", "OPERATOR", "STATE", "OPERATIONALSTATUS", "VOLTAGEKV", "COMMENT", "lat", "lon",
        "PRIMARYFUELTYPE", F.col("GENERATIONMW").cast("double").alias("MW"))
    df = subs.unionByName(gens).selectExpr(
        "FEATUREID node_id", "NAME name",
        "CASE CLASS WHEN 'Power Station' THEN 'power_station' WHEN 'Converter Station' THEN 'converter' ELSE 'substation' END kind",
        "CLASS class_label", "OPERATOR operator", "STATE state", "OPERATIONALSTATUS status", "VOLTAGEKV voltage_kv",
        "CAST(array_max(transform(filter(split(regexp_replace(VOLTAGEKV, '[^0-9/]', ''), '/'), x -> x != ''), x -> CAST(x AS INT))) AS INT) max_kv",
        "PRIMARYFUELTYPE fuel", "MW capacity_mw", "COMMENT note", "lat", "lon", f"{REGION_SQL} region_id")
    return _cm(df, [
        ("node_id", "Node id: the feature id in the national layers (GA- and the network's code)."), ("name", "Name as the layers hold it."),
        ("kind", "substation, converter (an HVDC link's converter station) or power_station."), ("class_label", "Class in words."),
        ("operator", "Owner or operator."), ("state", "State or territory."), ("status", "Operational, Under construction or Proposed."),
        ("voltage_kv", "Voltages at the node, kV (for example 500/330)."), ("max_kv", "Highest voltage at the node, kV."),
        ("fuel", "Primary fuel of a power station (Black coal, Brown coal, Natural gas, Hydro, Pumped hydro, Wind, Solar, Battery)."),
        ("capacity_mw", "Generation capacity of a power station, or the storage of a battery at a substation, MW."),
        ("note", "What is worth knowing about the node."), ("lat", "Latitude (GDA2020)."), ("lon", "Longitude (GDA2020)."),
        ("region_id", "Market region or system: QLD1, NSW1, VIC1, SA1, TAS1 (the NEM), SWIS, NWIS, DKIS, ASIS, TCIS or NWQ.")])


@dp.materialized_view(comment="Grid lines: every transmission line, one row each, with both ends resolved to grid nodes by name.")
def slv_grid_line():
    n = spark.read.table("slv_grid_node")  # noqa: F821
    a = n.select(F.col("node_id").alias("from_node"), F.col("name").alias("from_match"), F.col("region_id").alias("region_from"))
    b = n.select(F.col("node_id").alias("to_node"), F.col("name").alias("to_match"), F.col("region_id").alias("region_to"))
    l = spark.read.table("brz_grid_line")  # noqa: F821
    df = (l.join(a, F.col("FROM_SUBSTATION") == F.col("from_match"), "left").join(b, F.col("TO_SUBSTATION") == F.col("to_match"), "left")
          .selectExpr("FEATUREID line_id", "NAME name", "OPERATOR operator", "CAST(CAPACITYKV AS INT) kv", "CAST(CIRCUITS AS INT) circuits",
                      "CURRENTTYPE current_type", "CLASS class_label", "OPERATIONALSTATUS status", "STATE state",
                      "from_node", "to_node", "FROM_SUBSTATION from_name", "TO_SUBSTATION to_name",
                      "region_from", "region_to", "CAST(LENGTH_KM AS DOUBLE) length_km", "geometry_json geo"))
    return _cm(df, [
        ("line_id", "Line id: the feature id in the national layers."), ("name", "Line name: its ends and voltage."), ("operator", "Owner or operator."),
        ("kv", "Voltage, kV."), ("circuits", "Circuits on the route (2 for a double-circuit line)."), ("current_type", "AC or DC (HVDC)."),
        ("class_label", "Overhead, Underground or Submarine."), ("status", "Operational, Under construction or Proposed."), ("state", "State or states it runs in."),
        ("from_node", "Node at one end."), ("to_node", "Node at the other end."), ("from_name", "Name of the node at one end."),
        ("to_name", "Name of the node at the other end."), ("region_from", "Region of the first end."), ("region_to", "Region of the second end."),
        ("length_km", "Route length, km."), ("geo", "Route as a GeoJSON LineString (longitude, latitude).")])


# ------------------------------------------------------------------ gold
@dp.materialized_view(comment="Grid regions: the NEM regions and the separate systems of Western Australia, the Northern Territory and North West "
                              "Queensland, with their transmission operator, generation and the interconnectors that join them.")
def gld_grid_region():
    r = spark.read.table("brz_grid_region")  # noqa: F821
    n = spark.read.table("slv_grid_node").groupBy("region_id").agg(  # noqa: F821
        F.count("*").alias("nodes"), F.round(F.sum(F.when(F.col("kind") == "power_station", F.col("capacity_mw"))), 0).alias("generation_mw"))
    km = spark.read.table("slv_grid_line").where("status = 'Operational'").groupBy(F.col("region_from").alias("region_id")).agg(  # noqa: F821
        F.round(F.sum("length_km"), 0).alias("line_km"))
    ic = spark.read.table("brz_grid_interconnector").where("STATUS = 'Operational'")  # noqa: F821
    links = (ic.select(F.col("REGIONFROM").alias("region_id"), "INTERCONNECTORID").unionByName(ic.select(F.col("REGIONTO").alias("region_id"), "INTERCONNECTORID"))
             .groupBy("region_id").agg(F.array_sort(F.collect_set("INTERCONNECTORID")).alias("interconnectors")))
    df = (r.selectExpr("REGIONID region_id", "DESCRIPTION name", "MARKET market", "TRANSMISSION_OPERATOR transmission_operator",
                       "CAST(LABEL_LAT AS DOUBLE) label_lat", "CAST(LABEL_LON AS DOUBLE) label_lon")
          .join(n, "region_id", "left").join(km, "region_id", "left").join(links, "region_id", "left"))
    return _cm(df, [
        ("region_id", "Region or system id (NEM regions end in 1: QLD1, NSW1, VIC1, SA1, TAS1)."), ("name", "Region name."),
        ("market", "NEM, WEM (the Wholesale Electricity Market of the South West), Pilbara, NT or isolated."),
        ("transmission_operator", "The transmission company (or the system's network operator)."), ("label_lat", "Where the region's name sits on the map."),
        ("label_lon", "Where the region's name sits on the map."), ("nodes", "Grid nodes in the region."), ("generation_mw", "Major power station capacity, MW."),
        ("line_km", "Route length of the transmission lines in service, km."), ("interconnectors", "AEMO ids of the interconnectors in service that reach the region.")])


@dp.materialized_view(comment="The distributor's transmission connection points: where each bulk supply point meets the transmission company's 330 kV "
                              "network, with the market registration (TNI), loss factor, agreed maximum demand and the lines in.")
def gld_grid_connection():
    c = spark.read.table("brz_grid_connection_point")  # noqa: F821
    b = spark.read.table("gld_bulk_supply").select("bsp_id", F.col("name").alias("bsp_name"), "capacity_mva", "transformers", "lat", "lon")  # noqa: F821
    l = spark.read.table("slv_grid_line").select("line_id", "name", "circuits", "length_km")  # noqa: F821
    lines = (c.select("BSP_ID", F.explode(F.split("LINE_FEATUREIDS", ";")).alias("line_id")).join(l, "line_id")
             .groupBy("BSP_ID").agg(F.array_sort(F.collect_list("line_id")).alias("line_ids"), F.array_sort(F.collect_list("name")).alias("line_names"),
                                    F.sum("circuits").alias("circuits_in")))
    df = (c.join(lines, "BSP_ID", "left").selectExpr(
        "CONNECTION_POINT_ID connection_point_id", "BSP_ID bsp_id", "TNSP tnsp", "TNSP_SUBSTATION tnsp_substation", "CAST(VOLTAGE_KV AS INT) voltage_kv",
        "CONNECTION_TYPE connection_type", "line_ids", "line_names", "circuits_in", "CAST(AGREED_MAX_DEMAND_MW AS DOUBLE) agreed_max_demand_mw",
        "CAST(MLF_2026_27 AS DOUBLE) mlf", "CAST(AGREEMENT_DATE AS DATE) agreement_date", "NOTE note").join(b, "bsp_id", "left"))
    return _cm(df, [
        ("connection_point_id", "Transmission node identity (TNI) AEMO registers for the connection point."), ("bsp_id", "The distributor's bulk supply point."),
        ("bsp_name", "Bulk supply point name."), ("tnsp", "Transmission company that owns the substation and the lines in."),
        ("tnsp_substation", "The transmission company's substation at the connection point."), ("voltage_kv", "Connection voltage, kV (the 330 kV side)."),
        ("connection_type", "loop-in (the substation is looped into a through line) or radial (fed by its own line)."),
        ("line_ids", "The 330 kV lines into the substation (grid line ids)."), ("line_names", "The lines in, by name."), ("circuits_in", "330 kV circuits in."),
        ("agreed_max_demand_mw", "Maximum demand in the connection agreement, MW."), ("mlf", "Marginal loss factor for 2026-27 (the energy at the connection point is priced at the regional reference price times this)."),
        ("agreement_date", "Date of the connection agreement."), ("note", "How the substation is connected."),
        ("capacity_mva", "Transformer capacity at the bulk supply point, MVA (330/132 kV)."), ("transformers", "Transformers at the bulk supply point."),
        ("lat", "Latitude."), ("lon", "Longitude.")])


@dp.materialized_view(comment="Grid nodes for the map and the zoom out: every substation, converter station and power station with its region, and "
                              "for the distributor's bulk supply points the connection point and loss factor.")
def gld_grid_node():
    n = spark.read.table("slv_grid_node")  # noqa: F821
    reg = spark.read.table("brz_grid_region").selectExpr("REGIONID region_id", "DESCRIPTION region_name")  # noqa: F821
    c = spark.read.table("gld_grid_connection").select(F.concat(F.lit("GA-"), "bsp_id").alias("node_id"), "bsp_id", "connection_point_id", "mlf",  # noqa: F821
                                                        "agreed_max_demand_mw")
    l = spark.read.table("slv_grid_line").where("status = 'Operational'")  # noqa: F821
    deg = l.select(F.col("from_node").alias("node_id")).unionByName(l.select(F.col("to_node").alias("node_id"))).groupBy("node_id").agg(F.count("*").alias("lines"))
    df = (n.join(reg, "region_id", "left").join(c, "node_id", "left").join(deg, "node_id", "left")
          .withColumn("lines", F.coalesce("lines", F.lit(0))).withColumn("is_ours", F.col("bsp_id").isNotNull()))
    return _cm(df, [
        ("node_id", "Node id (GA- and the network's code)."), ("name", "Name."), ("kind", "substation, converter or power_station."), ("class_label", "Class in words."),
        ("operator", "Owner or operator."), ("state", "State or territory."), ("region_id", "Market region or system."), ("region_name", "Region name."),
        ("status", "Operational, Under construction or Proposed."), ("voltage_kv", "Voltages at the node, kV."), ("max_kv", "Highest voltage, kV."),
        ("fuel", "Primary fuel of a power station."), ("capacity_mw", "Generation or storage capacity, MW."), ("note", "What is worth knowing."),
        ("lat", "Latitude."), ("lon", "Longitude."), ("lines", "Lines in service that end at the node."),
        ("is_ours", "True for the distributor's bulk supply points (the transmission company's substations where the distributor takes supply)."),
        ("bsp_id", "The distributor's bulk supply point id, for its four bulk supply points."), ("connection_point_id", "TNI of the connection point."),
        ("mlf", "Marginal loss factor of the connection point."), ("agreed_max_demand_mw", "Agreed maximum demand at the connection point, MW.")])


@dp.materialized_view(comment="Grid lines for the map and the zoom out: every transmission line with its ends, regions, the interconnector it is "
                              "part of and, for the lines into the distributor's bulk supply points, which one.")
def gld_grid_line():
    l = spark.read.table("slv_grid_line")  # noqa: F821
    ic = (spark.read.table("brz_grid_interconnector").select("INTERCONNECTORID", F.explode(F.split("LINE_FEATUREIDS", ";")).alias("line_id"))  # noqa: F821
          .groupBy("line_id").agg(F.first("INTERCONNECTORID").alias("interconnector_id")))
    c = (spark.read.table("gld_grid_connection").select("bsp_id", F.explode("line_ids").alias("line_id")))  # noqa: F821
    df = l.join(ic, "line_id", "left").join(c.withColumnRenamed("bsp_id", "into_bsp"), "line_id", "left")
    return _cm(df, [
        ("line_id", "Line id."), ("name", "Line name."), ("operator", "Owner or operator."), ("kv", "Voltage, kV."), ("circuits", "Circuits on the route."),
        ("current_type", "AC or DC."), ("class_label", "Overhead, Underground or Submarine."), ("status", "Operational, Under construction or Proposed."),
        ("state", "State or states."), ("from_node", "Node at one end."), ("to_node", "Node at the other end."), ("from_name", "One end, by name."),
        ("to_name", "The other end, by name."), ("region_from", "Region of the first end."), ("region_to", "Region of the second end."),
        ("length_km", "Route length, km."), ("interconnector_id", "AEMO id of the interconnector the line is part of, if any."),
        ("into_bsp", "The distributor's bulk supply point the line supplies, for the 330 kV lines into them."), ("geo", "Route as a GeoJSON LineString.")])


@dp.materialized_view(comment="AEMO interconnectors: the links between the NEM regions, with their type, status, indicative nominal limits each way, "
                              "the lines that make them and their route length.")
def gld_grid_interconnector():
    ic = spark.read.table("brz_grid_interconnector")  # noqa: F821
    l = spark.read.table("slv_grid_line").select("line_id", "length_km")  # noqa: F821
    km = ic.select("INTERCONNECTORID", F.explode(F.split("LINE_FEATUREIDS", ";")).alias("line_id")).join(l, "line_id").groupBy("INTERCONNECTORID").agg(
        F.round(F.sum("length_km"), 0).alias("route_km"))
    df = ic.join(km, "INTERCONNECTORID", "left").selectExpr(
        "INTERCONNECTORID interconnector_id", "NAME name", "REGIONFROM region_from", "REGIONTO region_to", "TYPE current_type", "STATUS status",
        "CAST(NOMINAL_FROM_TO_MW AS INT) nominal_from_to_mw", "CAST(NOMINAL_TO_FROM_MW AS INT) nominal_to_from_mw", "DESCRIPTION description",
        "split(LINE_FEATUREIDS, ';') line_ids", "route_km")
    return _cm(df, [
        ("interconnector_id", "AEMO interconnector id (positive flow runs from region_from to region_to)."), ("name", "Name."),
        ("region_from", "Region at the from end."), ("region_to", "Region at the to end."), ("current_type", "AC or DC."),
        ("status", "Operational or Proposed."), ("nominal_from_to_mw", "Indicative nominal limit from region_from to region_to, MW."),
        ("nominal_to_from_mw", "Indicative nominal limit the other way, MW."), ("description", "What the interconnector is."),
        ("line_ids", "Grid lines that make the interconnector."), ("route_km", "Route length of those lines, km.")])


@dp.materialized_view(comment="Transmission easement vegetation by line section (about 15 km): spans surveyed, spans needing work and the share, the "
                              "worst clearance against the company's required clearance, from each company's latest aerial LiDAR survey.")
def gld_grid_easement_veg():
    e = spark.read.table("brz_grid_easement_veg")  # noqa: F821
    l = spark.read.table("slv_grid_line").select(F.col("line_id"), "operator", "kv", "region_from")  # noqa: F821
    pts = "regexp_replace(regexp_replace(regexp_extract(GEOMETRY_WKT, '\\\\((.*)\\\\)', 1), ', ', '],['), ' ', ',')"
    df = (e.withColumnRenamed("LINE_FEATUREID", "line_id").join(l, "line_id", "left").selectExpr(
        "SECTION_ID section_id", "line_id", "LINE_NAME line_name", "operator", "kv", "region_from region_id", "CAST(SECTION_NO AS INT) section_no",
        "CAST(FROM_KM AS DOUBLE) from_km", "CAST(TO_KM AS DOUBLE) to_km", "CAST(LENGTH_KM AS DOUBLE) length_km", "CAST(SPANS AS INT) spans",
        "CAST(SPANS_NEEDING_WORK AS INT) spans_needing_work", "round(CAST(SPANS_NEEDING_WORK AS DOUBLE) / CAST(SPANS AS DOUBLE), 4) need_share",
        "CAST(WORST_CLEARANCE_M AS DOUBLE) worst_clearance_m", "CAST(REQUIRED_CLEARANCE_M AS DOUBLE) required_clearance_m",
        "CAST(SURVEY_DATE AS DATE) survey_date", "METHOD method", f"concat('{{\"type\":\"LineString\",\"coordinates\":[[', {pts}, ']]}}') geo"))
    return _cm(df, [
        ("section_id", "Easement section id: the line id and the section number."), ("line_id", "Grid line."), ("line_name", "Line name."),
        ("operator", "Transmission company."), ("kv", "Voltage, kV."), ("region_id", "Region."), ("section_no", "Section number along the line."),
        ("from_km", "Start of the section along the route, km."), ("to_km", "End of the section, km."), ("length_km", "Section length, km."),
        ("spans", "Spans (tower to tower) surveyed in the section."), ("spans_needing_work", "Spans where vegetation needs cutting or removing."),
        ("need_share", "Share of the section's spans needing vegetation work (0 to 1): the colour of the vegetation zoom out."),
        ("worst_clearance_m", "Smallest clearance from vegetation to a conductor in the section, metres."),
        ("required_clearance_m", "Minimum vegetation clearance the company's easement standard requires at this voltage, metres."),
        ("survey_date", "Date of the survey."), ("method", "How the section was surveyed."), ("geo", "Section route as a GeoJSON LineString.")])
