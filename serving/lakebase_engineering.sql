-- Engineering (Asset 360): what people decide and make in the app. Schema atlas is fed to the lakehouse by the change data feed
-- (UC <schema>_lb_atlas), so reviewers' fusion decisions, P&ID merges, briefs and job packages reach the lakehouse and Genie.

CREATE TABLE IF NOT EXISTS atlas.fusion_decision (
  decision_id    BIGSERIAL PRIMARY KEY,
  case_id        TEXT,                              -- the review queue case (gld_eng_fusion_case), or null for a link changed from the record
  source         TEXT NOT NULL,                     -- source system key: lims, thermal, incident, finance, ...
  record_id      TEXT NOT NULL,
  decision       TEXT NOT NULL,                     -- accept (the proposal), relink (to another equipment), reject (no equipment), fuse (on demand)
  equipment_id   TEXT,                              -- the equipment the record is now linked to (null when rejected)
  confidence     DOUBLE PRECISION,
  rationale      TEXT,
  decided_by     TEXT,
  decided_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
COMMENT ON TABLE atlas.fusion_decision IS 'Fusion review decisions: a reviewer accepting, relinking or rejecting a link the fusion agents proposed, and links fused on demand from an asset. The latest decision per record wins over the batch fusion.';
COMMENT ON COLUMN atlas.fusion_decision.case_id IS 'Review queue case (gld_eng_fusion_case.case_id).';
COMMENT ON COLUMN atlas.fusion_decision.source IS 'Source system key (lims, thermal, incident, finance, protection, study, environment, media, document, drawing, pid).';
COMMENT ON COLUMN atlas.fusion_decision.record_id IS 'Record id in its source system.';
COMMENT ON COLUMN atlas.fusion_decision.decision IS 'accept, relink, reject or fuse (an on-demand agent link).';
COMMENT ON COLUMN atlas.fusion_decision.equipment_id IS 'Equipment the record is linked to after the decision; null when rejected.';
COMMENT ON COLUMN atlas.fusion_decision.rationale IS 'The reviewer''s note, or the agent''s reasoning for an on-demand link.';
COMMENT ON COLUMN atlas.fusion_decision.decision_id IS 'Row id.';
COMMENT ON COLUMN atlas.fusion_decision.confidence IS 'How sure the agent was of the link (0 to 1), for agent and on-demand links.';
COMMENT ON COLUMN atlas.fusion_decision.decided_by IS 'Who decided: a reviewer''s sign-in name, or the agent for an on-demand link.';
COMMENT ON COLUMN atlas.fusion_decision.decided_at IS 'When it was decided.';
CREATE INDEX IF NOT EXISTS fusion_decision_record ON atlas.fusion_decision (source, record_id, decided_at DESC);

CREATE TABLE IF NOT EXISTS atlas.pid_merge (
  merge_id       TEXT PRIMARY KEY,
  document_number TEXT NOT NULL,                    -- the P&ID (DEXPI) merged
  revision       TEXT NOT NULL,
  equipment_id   TEXT NOT NULL,                     -- the asset (or site) whose 3D view it was merged onto
  scene          TEXT,                              -- the 3D view: zone/ZS-KNV, transmission/TS-BRG
  merged_items   INT,
  unmerged_items INT,
  started_by     TEXT,
  started_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
COMMENT ON TABLE atlas.pid_merge IS 'A P&ID loaded from the volume and merged onto an asset''s 3D view: what merged by itself and what the user placed by hand.';
COMMENT ON COLUMN atlas.pid_merge.document_number IS 'P&ID document number (DEXPI export on the landing volume).';
COMMENT ON COLUMN atlas.pid_merge.equipment_id IS 'Asset or site the P&ID was merged onto.';
COMMENT ON COLUMN atlas.pid_merge.merged_items IS 'Items placed on the 3D model (automatically or by hand).';
COMMENT ON COLUMN atlas.pid_merge.unmerged_items IS 'Items still waiting to be placed or marked as not modelled.';
COMMENT ON COLUMN atlas.pid_merge.merge_id IS 'Merge id.';
COMMENT ON COLUMN atlas.pid_merge.revision IS 'Revision of the P&ID merged.';
COMMENT ON COLUMN atlas.pid_merge.scene IS 'The 3D view it was merged in, for example zone/ZS-KNV.';
COMMENT ON COLUMN atlas.pid_merge.started_by IS 'Who started the merge.';
COMMENT ON COLUMN atlas.pid_merge.started_at IS 'When it started.';
COMMENT ON COLUMN atlas.pid_merge.updated_at IS 'When it last changed.';

CREATE TABLE IF NOT EXISTS atlas.pid_merge_item (
  merge_id       TEXT NOT NULL,
  tag            TEXT NOT NULL,                     -- P&ID tag (KNV-T1-CONS, BR-101, V-101)
  status         TEXT NOT NULL,                     -- merged (matched to equipment and placed), placed (by hand), not_modelled, open
  equipment_id   TEXT,                              -- the register equipment the item is, when known
  anchor_x       DOUBLE PRECISION,                  -- where it sits on the 3D model, in the model's own frame (fractions of its box)
  anchor_y       DOUBLE PRECISION,
  anchor_z       DOUBLE PRECISION,
  frame          TEXT,                              -- what the anchor is relative to: model (the asset's 3D model), equipment:<id>, or site (the yard)
  how            TEXT,                              -- auto (tag and register), manual (placed by the user)
  note           TEXT,
  updated_by     TEXT,
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (merge_id, tag)
);
COMMENT ON TABLE atlas.pid_merge_item IS 'Each P&ID item of a merge: merged automatically, placed by hand, marked not modelled, or still open.';
COMMENT ON COLUMN atlas.pid_merge_item.status IS 'merged (matched and placed automatically), placed (by hand), not_modelled (the 3D model has no such part) or open.';
COMMENT ON COLUMN atlas.pid_merge_item.anchor_x IS 'Position on the 3D model as a fraction of its bounding box (0 to 1), across.';
COMMENT ON COLUMN atlas.pid_merge_item.anchor_y IS 'Height on the model, fraction of its box.';
COMMENT ON COLUMN atlas.pid_merge_item.anchor_z IS 'Depth on the model, fraction of its box.';
COMMENT ON COLUMN atlas.pid_merge_item.frame IS 'What the anchor is relative to: model (the asset''s 3D model), equipment:<id> (another model on the site) or site (metres in the yard).';
COMMENT ON COLUMN atlas.pid_merge_item.merge_id IS 'The merge (atlas.pid_merge).';
COMMENT ON COLUMN atlas.pid_merge_item.tag IS 'P&ID tag of the item, for example KNV-T1-CONS.';
COMMENT ON COLUMN atlas.pid_merge_item.equipment_id IS 'Register equipment the item is, when known.';
COMMENT ON COLUMN atlas.pid_merge_item.how IS 'auto (matched by tag and register) or manual (placed by the user).';
COMMENT ON COLUMN atlas.pid_merge_item.note IS 'The user''s note.';
COMMENT ON COLUMN atlas.pid_merge_item.updated_by IS 'Who last changed it.';
COMMENT ON COLUMN atlas.pid_merge_item.updated_at IS 'When it last changed.';

CREATE TABLE IF NOT EXISTS atlas.asset_brief (
  equipment_id   TEXT NOT NULL,
  made_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  model          TEXT,
  brief          JSONB NOT NULL,                    -- the asset summary: summary, insights with their evidence, watch, recommendations
  made_by        TEXT,
  PRIMARY KEY (equipment_id, made_at)
);
COMMENT ON TABLE atlas.asset_brief IS 'Asset summaries: a Foundation Model''s summary of any asset (equipment, pole, span, circuit, premises) from its drawer''s records and its fused engineering records, each point citing its records. The latest per asset is shown.';
COMMENT ON COLUMN atlas.asset_brief.equipment_id IS 'Asset id: any asset the drawer opens (equipment, pole, span, circuit, site, or a premises NMI).';
COMMENT ON COLUMN atlas.asset_brief.brief IS 'JSON: the summary (two sentences), up to three key points and one next step, each with the records it rests on.';
COMMENT ON COLUMN atlas.asset_brief.made_at IS 'When the summary was written.';
COMMENT ON COLUMN atlas.asset_brief.model IS 'Model endpoint that wrote it.';
COMMENT ON COLUMN atlas.asset_brief.made_by IS 'Who asked for it.';

CREATE TABLE IF NOT EXISTS atlas.job_package (
  package_id     TEXT PRIMARY KEY,
  equipment_id   TEXT NOT NULL,
  title          TEXT,
  status         TEXT NOT NULL DEFAULT 'draft',     -- draft, raised (sent to field staff management as a job)
  package        JSONB NOT NULL,                    -- scope, isolation, permits, safety and lessons, crew, vehicles, materials, schedule, evidence
  made_by        TEXT,
  made_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  raised_job_id  TEXT
);
COMMENT ON TABLE atlas.job_package IS 'A draft job package for work on an asset: scope, isolation points from the single line diagram, permits and constraints, the lessons that apply, crew, vehicles, materials from stores and a schedule.';
COMMENT ON COLUMN atlas.job_package.package IS 'JSON: scope, isolation, permits, safety, crew, vehicles, materials, schedule, evidence.';
COMMENT ON COLUMN atlas.job_package.raised_job_id IS 'The field job raised from it, if any.';
COMMENT ON COLUMN atlas.job_package.package_id IS 'Package id.';
COMMENT ON COLUMN atlas.job_package.equipment_id IS 'Asset the work is on.';
COMMENT ON COLUMN atlas.job_package.title IS 'What the work is.';
COMMENT ON COLUMN atlas.job_package.status IS 'draft, or raised (sent to field staff management as a job).';
COMMENT ON COLUMN atlas.job_package.made_by IS 'Who drafted it.';
COMMENT ON COLUMN atlas.job_package.made_at IS 'When it was drafted.';

GRANT USAGE ON SCHEMA atlas TO PUBLIC;
GRANT SELECT, INSERT, UPDATE, DELETE ON atlas.fusion_decision, atlas.pid_merge, atlas.pid_merge_item, atlas.asset_brief, atlas.job_package TO PUBLIC;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA atlas TO PUBLIC;
