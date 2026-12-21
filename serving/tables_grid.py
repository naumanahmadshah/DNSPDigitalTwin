"""The national grid marts synced from the lakehouse into the app's Lakebase project (same format as serving/tables.py; merged by it): the
transmission networks beyond the distributor's own, the NEM regions and interconnectors, the distributor's transmission connection points
and the transmission companies' easement vegetation surveys. The app's zoom out reads them (app/grid.py)."""

# table -> primary key columns (the source is <catalog>.<schema>.<table>; the Postgres copy is serving.<table>)
SERVING = {
    "gld_grid_node": ["node_id"],                       # substations, converter stations and power stations, with the bulk supply points
    "gld_grid_line": ["line_id"],                       # transmission lines with their ends, regions and interconnector
    "gld_grid_interconnector": ["interconnector_id"],   # AEMO's interconnectors between the NEM regions
    "gld_grid_region": ["region_id"],                   # the NEM regions and the separate systems
    "gld_grid_connection": ["connection_point_id"],     # where the distributor's bulk supply points meet the 330 kV network
    "gld_grid_easement_veg": ["section_id"],            # easement vegetation by line section
}

INDEXES = [
    "CREATE INDEX IF NOT EXISTS gld_grid_line_bsp ON gld_grid_line (into_bsp) WHERE into_bsp IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS gld_grid_easement_veg_line ON gld_grid_easement_veg (line_id)",
]
