CREATE TABLE agentops.audit_chain_head (
  singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
  sequence bigint NOT NULL CHECK (sequence >= 0),
  event_hash agentops.digest NOT NULL
);
INSERT INTO agentops.audit_chain_head(sequence,event_hash)
SELECT coalesce(last.sequence,0),coalesce(last.event_hash,decode(repeat('00',32),'hex'))
FROM (SELECT true AS singleton) seed LEFT JOIN LATERAL (
  SELECT sequence,event_hash FROM agentops.audit_events ORDER BY sequence DESC LIMIT 1
) last ON seed.singleton;

CREATE FUNCTION agentops.hash_audit(item agentops.audit_events) RETURNS bytea
LANGUAGE sql STABLE SET search_path=pg_catalog,agentops SET timezone='UTC' SET bytea_output='hex' AS $hash$
  SELECT sha256(convert_to((to_jsonb(item)-'event_hash')::text,'UTF8'))
$hash$;

CREATE FUNCTION agentops.verify_audit() RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,agentops AS $verify$
  WITH checked AS (
    SELECT a.sequence,a.previous_hash,a.event_hash,agentops.hash_audit(a) AS expected,
      row_number() OVER (ORDER BY a.sequence) AS position,
      lag(a.event_hash,1,decode(repeat('00',32),'hex')) OVER (ORDER BY a.sequence) AS previous
    FROM agentops.audit_events a
  )
  SELECT NOT EXISTS (
    SELECT FROM checked WHERE sequence<>position OR previous_hash<>previous OR event_hash<>expected
  ) AND h.sequence=(SELECT count(*) FROM checked)
    AND h.event_hash=coalesce((SELECT event_hash FROM checked ORDER BY sequence DESC LIMIT 1),
                              decode(repeat('00',32),'hex'))
  FROM agentops.audit_chain_head h WHERE h.singleton
$verify$;

DO $baseline$
BEGIN
  IF agentops.verify_audit() IS DISTINCT FROM true THEN
    RAISE EXCEPTION 'Existing audit records require reconciliation before migration';
  END IF;
END
$baseline$;

CREATE FUNCTION agentops.append_audit(
  action_code text, resource_kind text, target uuid, result_code text,
  safe_metadata jsonb, correlation text, execution uuid
) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,agentops AS $append$
DECLARE
  entry agentops.audit_events;
  head agentops.audit_chain_head;
BEGIN
  IF agentops.scoped_team() IS NULL OR
     (session_user='agentops_control' AND NOT agentops.is_active_member(agentops.scoped_team())) THEN
    RAISE EXCEPTION 'Audit append denied' USING ERRCODE='42501';
  END IF;
  IF action_code !~ '^[a-z][a-z0-9_.]{1,63}$' OR resource_kind !~ '^[a-z][a-z0-9_]{1,31}$'
     OR result_code !~ '^[a-z][a-z0-9_.]{1,63}$' OR jsonb_typeof(safe_metadata)<>'object'
     OR octet_length(safe_metadata::text)>4096 OR EXISTS (
       SELECT FROM jsonb_object_keys(safe_metadata) AS k
       WHERE k NOT IN ('version','revision','epoch','previous_state','new_state','reason_codes','event_id')
     ) THEN
    RAISE EXCEPTION 'Invalid redacted audit record' USING ERRCODE='22023';
  END IF;
  SELECT * INTO STRICT head FROM agentops.audit_chain_head WHERE singleton FOR UPDATE;
  entry.id := gen_random_uuid();
  entry.created_at := statement_timestamp();
  entry.team_id := agentops.scoped_team();
  entry.actor_type := CASE WHEN session_user='agentops_control' THEN 'user' ELSE 'service' END;
  entry.actor_id := CASE WHEN session_user='agentops_control' THEN agentops.scoped_actor()::text ELSE session_user::text END;
  entry.action := action_code;
  entry.resource_type := resource_kind;
  entry.resource_id := target;
  entry.execution_id := execution;
  entry.outcome := result_code;
  entry.metadata_redacted := safe_metadata;
  entry.trace_id := correlation;
  entry.sequence := head.sequence+1;
  entry.previous_hash := head.event_hash;
  entry.event_hash := agentops.hash_audit(entry);
  INSERT INTO agentops.audit_events SELECT entry.*;
  UPDATE agentops.audit_chain_head SET sequence=entry.sequence,event_hash=entry.event_hash WHERE singleton;
  RETURN entry.id;
END
$append$;

REVOKE INSERT ON agentops.audit_events FROM agentops_audit_writer;
REVOKE ALL ON FUNCTION agentops.hash_audit(agentops.audit_events), agentops.verify_audit(),
  agentops.append_audit(text,text,uuid,text,jsonb,text,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION agentops.verify_audit() TO agentops_audit_reader;
GRANT EXECUTE ON FUNCTION agentops.append_audit(text,text,uuid,text,jsonb,text,uuid)
  TO agentops_audit_writer,agentops_control,agentops_worker,agentops_gateway;

ALTER TABLE agentops.outbox_events
  ADD COLUMN lease_token uuid,
  ADD COLUMN failed_at timestamptz,
  ADD CONSTRAINT outbox_team_id UNIQUE (team_id,id);

CREATE TABLE agentops.outbox_receipts (
  team_id uuid NOT NULL,
  event_id uuid NOT NULL,
  consumer text NOT NULL CHECK (consumer ~ '^[a-z][a-z0-9_.]{1,63}$'),
  created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
  PRIMARY KEY (event_id,consumer),
  FOREIGN KEY (team_id,event_id) REFERENCES agentops.outbox_events (team_id,id) ON DELETE RESTRICT
);
CREATE INDEX receipts_team_event ON agentops.outbox_receipts (team_id,event_id);
ALTER TABLE agentops.outbox_receipts ENABLE ROW LEVEL SECURITY;
ALTER TABLE agentops.outbox_receipts FORCE ROW LEVEL SECURITY;
CREATE POLICY receipt_migration ON agentops.outbox_receipts TO agentops_migration USING (true) WITH CHECK (true);
CREATE POLICY receipt_worker ON agentops.outbox_receipts TO agentops_worker
  USING (team_id=agentops.scoped_team()) WITH CHECK (team_id=agentops.scoped_team());
GRANT SELECT,INSERT ON agentops.outbox_receipts TO agentops_worker;
GRANT SELECT ON agentops.outbox_events TO agentops_control;

CREATE FUNCTION agentops.claim_outbox(batch_limit integer, lease_seconds integer, claimant uuid)
RETURNS SETOF agentops.outbox_events
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,agentops AS $claim$
BEGIN
  IF batch_limit NOT BETWEEN 1 AND 50 OR lease_seconds NOT BETWEEN 5 AND 120 OR claimant IS NULL THEN
    RAISE EXCEPTION 'Invalid outbox lease' USING ERRCODE='22023';
  END IF;
  UPDATE agentops.outbox_events SET failed_at=statement_timestamp()
    WHERE delivered_at IS NULL AND failed_at IS NULL AND attempts>=10 AND lease_until<=statement_timestamp();
  RETURN QUERY WITH ready AS (
    SELECT id FROM agentops.outbox_events WHERE delivered_at IS NULL AND failed_at IS NULL AND attempts<10
      AND available_at<=statement_timestamp() AND (lease_until IS NULL OR lease_until<=statement_timestamp())
    ORDER BY available_at,id LIMIT batch_limit FOR UPDATE SKIP LOCKED
  )
  UPDATE agentops.outbox_events e SET attempts=e.attempts+1,lease_token=claimant,
    lease_until=statement_timestamp()+make_interval(secs=>lease_seconds)
  FROM ready WHERE e.id=ready.id RETURNING e.*;
END
$claim$;

CREATE FUNCTION agentops.complete_outbox(event uuid, claimant uuid, success boolean) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,agentops AS $complete$
BEGIN
  UPDATE agentops.outbox_events SET
    delivered_at=CASE WHEN success THEN statement_timestamp() END,
    failed_at=CASE WHEN NOT success AND attempts>=10 THEN statement_timestamp() END,
    available_at=CASE WHEN NOT success THEN statement_timestamp()+make_interval(secs=>least(60,1 << attempts))
      ELSE available_at END,
    lease_token=NULL, lease_until=NULL
  WHERE id=event AND lease_token=claimant AND lease_until>statement_timestamp()
    AND delivered_at IS NULL AND failed_at IS NULL;
  RETURN FOUND;
END
$complete$;

REVOKE ALL ON FUNCTION agentops.claim_outbox(integer,integer,uuid),
  agentops.complete_outbox(uuid,uuid,boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION agentops.claim_outbox(integer,integer,uuid),
  agentops.complete_outbox(uuid,uuid,boolean) TO agentops_worker;
