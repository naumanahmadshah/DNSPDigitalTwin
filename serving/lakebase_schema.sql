-- Lakebase (Postgres) store of Asset Atlas, Electricity Distribution: every table the app or the live engine writes.
-- Schemas atlas, rm and live are fed to the lakehouse by the Lakebase change data feed (UC lb_atlas, lb_rm, lb_live); schema app is
-- working plumbing and stays here; schema serving holds the gold tables synced in from the lakehouse (ops/lakebase.py).
CREATE SCHEMA IF NOT EXISTS atlas;
COMMENT ON SCHEMA atlas IS 'Situations, the decisions people take on them, customer notices, live outages and the audit trail.';
SET search_path TO atlas;

CREATE TABLE IF NOT EXISTS situation (
  situation_id   TEXT PRIMARY KEY,
  type           TEXT NOT NULL,           -- storm, fire, trip, heat, min_load, vegetation, drone_defect, fatigue, records
  title          TEXT NOT NULL,
  severity       TEXT NOT NULL,           -- critical, high, medium, info
  status         TEXT NOT NULL,           -- detected, plan_ready, decided, executing, closed
  detected_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  source         TEXT,                    -- detector
  feeders        TEXT[],
  customers      INT DEFAULT 0,
  life_support   INT DEFAULT 0,
  critical_sites INT DEFAULT 0,
  headline       TEXT,                    -- one line for the card
  payload        JSONB DEFAULT '{}'::jsonb,
  owner          TEXT
);
COMMENT ON TABLE situation IS 'Live situations raised by the detector and the live engine.';
COMMENT ON COLUMN situation.situation_id IS 'Alert id, kept for the life of the alert.';
COMMENT ON COLUMN situation.type IS 'Alert type code: storm, fire, trip, heat, min_load, vegetation, drone_defect, fatigue, records or overdue (serving.ref_label domain situation_type).';
COMMENT ON COLUMN situation.title IS 'Title shown on the alert.';
COMMENT ON COLUMN situation.severity IS 'critical, high, medium or info.';
COMMENT ON COLUMN situation.status IS 'detected, plan_ready, decided, executing or closed.';
COMMENT ON COLUMN situation.detected_at IS 'When the alert was first raised.';
COMMENT ON COLUMN situation.updated_at IS 'When the alert last changed.';
COMMENT ON COLUMN situation.source IS 'What raised it: the detector, the live engine or the overdue watch.';
COMMENT ON COLUMN situation.feeders IS 'Feeders the alert affects.';
COMMENT ON COLUMN situation.customers IS 'Customers affected or at risk.';
COMMENT ON COLUMN situation.life_support IS 'Life support customers among them.';
COMMENT ON COLUMN situation.critical_sites IS 'Critical sites among them (from the critical sites register).';
COMMENT ON COLUMN situation.headline IS 'One line for the alert card.';
COMMENT ON COLUMN situation.payload IS 'JSON detail for the alert''s own view: its evidence and figures, by alert type.';
COMMENT ON COLUMN situation.owner IS 'Person who took the alert on, if anyone.';

CREATE TABLE IF NOT EXISTS situation_event (
  id BIGSERIAL PRIMARY KEY, situation_id TEXT NOT NULL, ts TIMESTAMPTZ NOT NULL DEFAULT now(),
  actor TEXT, action TEXT NOT NULL, detail JSONB DEFAULT '{}'::jsonb);
CREATE INDEX IF NOT EXISTS situation_event_sid ON situation_event (situation_id, ts);

CREATE TABLE IF NOT EXISTS recommendation (
  rec_id TEXT PRIMARY KEY, situation_id TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, detail TEXT,
  payload JSONB DEFAULT '{}'::jsonb, status TEXT NOT NULL DEFAULT 'proposed',  -- proposed, accepted, adjusted, rejected
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(), decided_at TIMESTAMPTZ, decided_by TEXT, reason TEXT);
CREATE INDEX IF NOT EXISTS recommendation_sid ON recommendation (situation_id);

CREATE TABLE IF NOT EXISTS notification_outbox (
  msg_id TEXT PRIMARY KEY, situation_id TEXT, rec_id TEXT, nmi TEXT, audience TEXT, channel TEXT, body TEXT,
  status TEXT NOT NULL DEFAULT 'draft',   -- draft, queued, sent, delivered (delivery is simulated)
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(), sent_at TIMESTAMPTZ);
CREATE INDEX IF NOT EXISTS outbox_sid ON notification_outbox (situation_id);
CREATE INDEX IF NOT EXISTS outbox_rec ON notification_outbox (rec_id, status);
COMMENT ON COLUMN notification_outbox.rec_id IS 'The notify recommendation these messages belong to; drafts are prepared in the background when it is proposed.';

COMMENT ON TABLE notification_outbox IS 'Customer messages per notice: drafted in the background when proposed, queued on Accept, sent after the undo window.';
COMMENT ON COLUMN notification_outbox.msg_id IS 'Message id.';
COMMENT ON COLUMN notification_outbox.situation_id IS 'The alert the notice is about.';
COMMENT ON COLUMN notification_outbox.nmi IS 'The customer premises (NMI) the message goes to.';
COMMENT ON COLUMN notification_outbox.audience IS 'life_support or customer (serving.ref_label domain audience).';
COMMENT ON COLUMN notification_outbox.channel IS 'Channel the message goes by (sms).';
COMMENT ON COLUMN notification_outbox.body IS 'The message text.';
COMMENT ON COLUMN notification_outbox.status IS 'draft, queued, sent or delivered (delivery is simulated).';
COMMENT ON COLUMN notification_outbox.created_at IS 'When the message was drafted.';
COMMENT ON COLUMN notification_outbox.sent_at IS 'When it was sent.';

CREATE TABLE IF NOT EXISTS live_outage (
  outage_id TEXT PRIMARY KEY, feeder_id TEXT, device_id TEXT, start_time TIMESTAMPTZ, status TEXT,  -- active, restored
  customers_off INT, customers_initial INT, life_support_off INT, cause_code TEXT, etr TIMESTAMPTZ, stages JSONB DEFAULT '[]'::jsonb,
  situation_id TEXT, crew_id TEXT, lat DOUBLE PRECISION, lon DOUBLE PRECISION, restored_at TIMESTAMPTZ);
COMMENT ON TABLE live_outage IS 'Feeder outages in progress and restored, with FLISR and repair stages, written by the live engine.';
COMMENT ON COLUMN live_outage.outage_id IS 'Outage id.';
COMMENT ON COLUMN live_outage.feeder_id IS 'Feeder that lost supply.';
COMMENT ON COLUMN live_outage.device_id IS 'Protection device that operated (circuit breaker, recloser or fuse).';
COMMENT ON COLUMN live_outage.start_time IS 'When supply was lost.';
COMMENT ON COLUMN live_outage.status IS 'active or restored.';
COMMENT ON COLUMN live_outage.customers_off IS 'Customers still off supply.';
COMMENT ON COLUMN live_outage.customers_initial IS 'Customers off supply when it started.';
COMMENT ON COLUMN live_outage.life_support_off IS 'Life support customers still off supply.';
COMMENT ON COLUMN live_outage.cause_code IS 'Cause code (serving.ref_label domain cause).';
COMMENT ON COLUMN live_outage.etr IS 'Estimated time of restoration.';
COMMENT ON COLUMN live_outage.stages IS 'JSON list of the FLISR and repair stages, each with its time.';
COMMENT ON COLUMN live_outage.situation_id IS 'The alert raised for it.';
COMMENT ON COLUMN live_outage.crew_id IS 'Crew sent to it.';
COMMENT ON COLUMN live_outage.lat IS 'Latitude of the fault (WGS 84).';
COMMENT ON COLUMN live_outage.lon IS 'Longitude of the fault (WGS 84).';
COMMENT ON COLUMN live_outage.restored_at IS 'When the last customer was restored.';
COMMENT ON TABLE situation_event IS 'The decision trail of every situation: detected, planned, accepted, undone, closed; who and when.';
COMMENT ON COLUMN situation_event.id IS 'Row id.';
COMMENT ON COLUMN situation_event.situation_id IS 'The alert (atlas.situation).';
COMMENT ON COLUMN situation_event.ts IS 'When it happened.';
COMMENT ON COLUMN situation_event.actor IS 'Who acted: a person''s sign-in name (marked as a test run for the test suite), or the detector or live engine.';
COMMENT ON COLUMN situation_event.action IS 'What happened, for example detected, accepted, undone or closed.';
COMMENT ON COLUMN situation_event.detail IS 'JSON detail of the event, such as the reason given.';
COMMENT ON TABLE recommendation IS 'Actions proposed for a situation and the decision taken on each.';
COMMENT ON COLUMN recommendation.rec_id IS 'Recommendation id.';
COMMENT ON COLUMN recommendation.situation_id IS 'The alert it is for (atlas.situation).';
COMMENT ON COLUMN recommendation.kind IS 'Action type code, for example dispatch or notify.';
COMMENT ON COLUMN recommendation.title IS 'Title shown on the recommendation.';
COMMENT ON COLUMN recommendation.detail IS 'What the action would do.';
COMMENT ON COLUMN recommendation.payload IS 'JSON parameters of the action (crews, feeders, notice text and audience); an adjusted action keeps its original under _orig, so undo restores it.';
COMMENT ON COLUMN recommendation.status IS 'proposed, accepted, adjusted or rejected.';
COMMENT ON COLUMN recommendation.created_at IS 'When it was proposed.';
COMMENT ON COLUMN recommendation.decided_at IS 'When a person decided on it.';
COMMENT ON COLUMN recommendation.decided_by IS 'Who decided.';
COMMENT ON COLUMN recommendation.reason IS 'The reason given with the decision.';

-- ---------------------------------------------------------------- audit
CREATE TABLE IF NOT EXISTS audit_log (id BIGSERIAL PRIMARY KEY, ts TIMESTAMPTZ DEFAULT now(), actor TEXT, action TEXT, entity TEXT,
  detail JSONB);
COMMENT ON TABLE audit_log IS 'Every change a person or the twin makes: who, what, on which entity, and the detail.';
COMMENT ON COLUMN audit_log.id IS 'Row id.';
COMMENT ON COLUMN audit_log.ts IS 'When it happened.';
COMMENT ON COLUMN audit_log.actor IS 'Who made the change: a person''s sign-in name (marked as a test run for the test suite), or the twin.';
COMMENT ON COLUMN audit_log.action IS 'What was done: the command or change.';
COMMENT ON COLUMN audit_log.entity IS 'What it was done to: an alert, asset, crew, work package and so on.';
COMMENT ON COLUMN audit_log.detail IS 'JSON detail of the change.';

-- ---------------------------------------------------------------- app plumbing (no change feed: none of it belongs in the lakehouse)
CREATE SCHEMA IF NOT EXISTS app;
COMMENT ON SCHEMA app IS 'Working state of the app and the live engine: live snapshots and engine status, cache revisions, stop order, planning exceptions, published plans, crew moves, planned minutes.';
CREATE TABLE IF NOT EXISTS app.live_state (key TEXT PRIMARY KEY, value JSONB, updated_at TIMESTAMPTZ NOT NULL DEFAULT now());

COMMENT ON TABLE app.live_state IS 'Latest live snapshots by key: feeder and zone transformer loads, engine status (live, stopping or paused), the phone link.';
COMMENT ON COLUMN app.live_state.key IS 'Snapshot key: feeders, zone_transformers or engine.';
COMMENT ON COLUMN app.live_state.value IS 'JSON snapshot.';
COMMENT ON COLUMN app.live_state.updated_at IS 'When it was last written.';
CREATE TABLE IF NOT EXISTS app.region_rev (region_id TEXT PRIMARY KEY, rev BIGINT NOT NULL);
COMMENT ON TABLE app.region_rev IS 'Revision counters bumped on every change (per region, plus __global__, __crews__ and __jobs__) so caches refresh.';
COMMENT ON COLUMN app.region_rev.region_id IS 'Field region id, or __global__, __crews__ or __jobs__.';
COMMENT ON COLUMN app.region_rev.rev IS 'Revision counter, bumped on every change.';
CREATE TABLE IF NOT EXISTS app.field_seq (region_id TEXT NOT NULL, crew_id TEXT NOT NULL, payload JSONB NOT NULL, PRIMARY KEY (region_id, crew_id));
COMMENT ON TABLE app.field_seq IS 'The stop order a crew chose on the field app, so every device shows it.';
COMMENT ON COLUMN app.field_seq.region_id IS 'Field region.';
COMMENT ON COLUMN app.field_seq.crew_id IS 'Crew.';
COMMENT ON COLUMN app.field_seq.payload IS 'JSON stop order the crew chose.';
CREATE TABLE IF NOT EXISTS app.planning_policy (region_id TEXT PRIMARY KEY, payload JSONB NOT NULL);
COMMENT ON TABLE app.planning_policy IS 'Supervisor exceptions to the hard guards per region (open safety incident, fatigue overtime), per crew or all.';
COMMENT ON COLUMN app.planning_policy.region_id IS 'Field region.';
COMMENT ON COLUMN app.planning_policy.payload IS 'JSON exceptions to the hard guards, per crew or job.';
CREATE TABLE IF NOT EXISTS app.crew_region (crew_id TEXT PRIMARY KEY, payload JSONB NOT NULL);
COMMENT ON TABLE app.crew_region IS 'Supervisor moves of a crew to another region, with the original region (for undo) and awaiting-allocation flag.';
COMMENT ON COLUMN app.crew_region.crew_id IS 'Crew.';
COMMENT ON COLUMN app.crew_region.payload IS 'JSON: the region the crew moved to, its original region (for undo) and whether it awaits allocation.';
CREATE TABLE IF NOT EXISTS app.crew_day (crew_id TEXT PRIMARY KEY, region_id TEXT, planned_min DOUBLE PRECISION, updated_at TIMESTAMPTZ DEFAULT now());
COMMENT ON TABLE app.crew_day IS 'Each crew''s planned minutes today, written when a region''s field days are built, for the fatigue detector.';
COMMENT ON COLUMN app.crew_day.crew_id IS 'Crew.';
COMMENT ON COLUMN app.crew_day.region_id IS 'Field region.';
COMMENT ON COLUMN app.crew_day.planned_min IS 'Planned working minutes today.';
COMMENT ON COLUMN app.crew_day.updated_at IS 'When it was last written.';

-- ---------------------------------------------------------------- field resource management (schema rm)
-- The reference data (regions, crews, skills, tickets, leave, training, safety events, rules, planned work, storm faults, feeders,
-- labels) is synced gold in schema serving; these are the records the app and the live engine write.
CREATE SCHEMA IF NOT EXISTS rm;
COMMENT ON SCHEMA rm IS 'Field resource management records: raised jobs, holds, stand-downs, overrides, field status, live crew state.';

CREATE TABLE IF NOT EXISTS rm.raised_job (
  job_id TEXT PRIMARY KEY, job_date DATE, job_type TEXT, title TEXT, priority INT, duration_min INT, window_start_min INT, window_end_min INT,
  region_id TEXT, depot_id TEXT, lat DOUBLE PRECISION, lon DOUBLE PRECISION, required_skill TEXT, required_ticket TEXT, funding TEXT,
  feeder_id TEXT, asset_id TEXT, nmi TEXT, address TEXT, suburb TEXT, customers INT, est_customer_minutes INT,
  source TEXT, situation_id TEXT, is_emergency BOOLEAN DEFAULT false, created_at TIMESTAMPTZ DEFAULT now());
CREATE INDEX IF NOT EXISTS raised_job_region_date ON rm.raised_job (region_id, job_date);
COMMENT ON TABLE rm.raised_job IS 'Field work raised at run time (outage fault response, situations, dispatchers); the planned work orders are serving.gld_field_job.';
COMMENT ON COLUMN rm.raised_job.job_type IS 'Job type code (serving.ref_label domain job_type).';
COMMENT ON COLUMN rm.raised_job.priority IS 'Priority 1 (low) to 5 (urgent).';
COMMENT ON COLUMN rm.raised_job.duration_min IS 'On-site minutes.';
COMMENT ON COLUMN rm.raised_job.window_start_min IS 'Earliest start, minutes after midnight (booked start for appointments).';
COMMENT ON COLUMN rm.raised_job.window_end_min IS 'Latest finish, minutes after midnight.';
COMMENT ON COLUMN rm.raised_job.required_skill IS 'Skill code the crew must hold.';
COMMENT ON COLUMN rm.raised_job.required_ticket IS 'Ticket code the crew must hold, in date.';
COMMENT ON COLUMN rm.raised_job.funding IS 'Who pays: funding code (serving.ref_label domain funding).';
COMMENT ON COLUMN rm.raised_job.customers IS 'Customers downstream of the asset (1 for a customer premises).';
COMMENT ON COLUMN rm.raised_job.est_customer_minutes IS 'Expected customer minutes off supply if the job slips (the customer lens protects these).';
COMMENT ON COLUMN rm.raised_job.source IS 'Where the work came from (serving.ref_label domain source).';
COMMENT ON COLUMN rm.raised_job.situation_id IS 'Situation that raised the job, if any.';
COMMENT ON COLUMN rm.raised_job.job_id IS 'Job id.';
COMMENT ON COLUMN rm.raised_job.job_date IS 'Day the job is for.';
COMMENT ON COLUMN rm.raised_job.title IS 'What the job is.';
COMMENT ON COLUMN rm.raised_job.region_id IS 'Field region.';
COMMENT ON COLUMN rm.raised_job.depot_id IS 'Depot the crew works from.';
COMMENT ON COLUMN rm.raised_job.lat IS 'Latitude of the work site (WGS 84).';
COMMENT ON COLUMN rm.raised_job.lon IS 'Longitude of the work site (WGS 84).';
COMMENT ON COLUMN rm.raised_job.feeder_id IS 'Feeder the asset is on.';
COMMENT ON COLUMN rm.raised_job.asset_id IS 'Asset to work on.';
COMMENT ON COLUMN rm.raised_job.nmi IS 'Customer premises (NMI), for customer jobs.';
COMMENT ON COLUMN rm.raised_job.address IS 'Street address of the work site.';
COMMENT ON COLUMN rm.raised_job.suburb IS 'Suburb of the work site.';
COMMENT ON COLUMN rm.raised_job.is_emergency IS 'True for emergency work, such as an outage fault response.';
COMMENT ON COLUMN rm.raised_job.created_at IS 'When the job was raised.';

CREATE TABLE IF NOT EXISTS rm.parked (region_id TEXT NOT NULL, job_id TEXT NOT NULL, payload JSONB NOT NULL, PRIMARY KEY (region_id, job_id));
COMMENT ON TABLE rm.parked IS 'The dispatcher''s on-hold queue: stops parked by a crew or a dispatcher, with the reason, awaiting re-dispatch.';
COMMENT ON COLUMN rm.parked.region_id IS 'Field region.';
COMMENT ON COLUMN rm.parked.job_id IS 'The job on hold.';
COMMENT ON COLUMN rm.parked.payload IS 'JSON: who parked it, the reason and when.';
CREATE TABLE IF NOT EXISTS rm.stood_down (region_id TEXT NOT NULL, crew_id TEXT NOT NULL, payload JSONB NOT NULL, PRIMARY KEY (region_id, crew_id));
COMMENT ON TABLE rm.stood_down IS 'Crews stood down for the day, the reason, and where each of their stops went (snapshot of the pulled-back day).';
COMMENT ON COLUMN rm.stood_down.region_id IS 'Field region.';
COMMENT ON COLUMN rm.stood_down.crew_id IS 'The crew stood down.';
COMMENT ON COLUMN rm.stood_down.payload IS 'JSON: the reason, and where each of the crew''s stops went.';
CREATE TABLE IF NOT EXISTS rm.assignment_override (region_id TEXT NOT NULL, job_id TEXT NOT NULL, payload JSONB NOT NULL, PRIMARY KEY (region_id, job_id));
COMMENT ON TABLE rm.assignment_override IS 'Who owns a job after a manual assign, re-dispatch or re-roster, overlaid on the solved roster; breaches flagged.';
COMMENT ON COLUMN rm.assignment_override.region_id IS 'Field region.';
COMMENT ON COLUMN rm.assignment_override.job_id IS 'The job.';
COMMENT ON COLUMN rm.assignment_override.payload IS 'JSON: the crew that now owns the job, how it got there (assign, re-dispatch or re-roster) and any guard breached.';
CREATE TABLE IF NOT EXISTS rm.field_status (region_id TEXT NOT NULL, job_id TEXT NOT NULL, status TEXT NOT NULL, PRIMARY KEY (region_id, job_id));
COMMENT ON TABLE rm.field_status IS 'Live status of a stop: planned, driving, in_progress, done or parked.';
COMMENT ON COLUMN rm.field_status.region_id IS 'Field region.';
COMMENT ON COLUMN rm.field_status.job_id IS 'The stop.';
COMMENT ON COLUMN rm.field_status.status IS 'planned, driving, in_progress, done or parked.';
CREATE TABLE IF NOT EXISTS rm.crew_live (
  crew_id TEXT PRIMARY KEY, lat DOUBLE PRECISION, lon DOUBLE PRECISION, status TEXT, job_id TEXT, since TIMESTAMPTZ, updated_at TIMESTAMPTZ DEFAULT now());
COMMENT ON TABLE rm.crew_live IS 'Where a dispatched crew is now and what it is doing (travelling, on_site, available), moved by the live engine.';
COMMENT ON COLUMN rm.crew_live.crew_id IS 'Crew.';
COMMENT ON COLUMN rm.crew_live.lat IS 'Latitude of the crew now (WGS 84).';
COMMENT ON COLUMN rm.crew_live.lon IS 'Longitude of the crew now (WGS 84).';
COMMENT ON COLUMN rm.crew_live.status IS 'travelling, on_site or available.';
COMMENT ON COLUMN rm.crew_live.job_id IS 'Job the crew is on, if any.';
COMMENT ON COLUMN rm.crew_live.since IS 'Since when the crew has had this status.';
COMMENT ON COLUMN rm.crew_live.updated_at IS 'When the position was last written.';

-- ---------------------------------------------------------------- live streams (schema live), created from generator/records.py by ops/lakebase.py

-- ---------------------------------------------------------------- the app's service principal reads and writes every app schema
DO $$ DECLARE s TEXT; BEGIN
  FOREACH s IN ARRAY ARRAY['atlas', 'rm', 'app'] LOOP
    EXECUTE format('GRANT USAGE ON SCHEMA %I TO PUBLIC', s);
    EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA %I TO PUBLIC', s);
    EXECUTE format('GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA %I TO PUBLIC', s);
  END LOOP;
END $$;
