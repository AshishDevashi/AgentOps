-- Run in the agentops database as its provisioning administrator.
-- Enable LOGIN and provision individual credentials separately.
DO $roles$
DECLARE
  role_name text;
BEGIN
  FOREACH role_name IN ARRAY ARRAY[
    'agentops_migration', 'agentops_control', 'agentops_worker',
    'agentops_gateway', 'agentops_audit_writer', 'agentops_audit_reader', 'agentops_archive'
  ] LOOP
    IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = role_name) THEN
      EXECUTE pg_catalog.format(
        'CREATE ROLE %I NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS',
        role_name
      );
    END IF;
    IF EXISTS (
      SELECT 1 FROM pg_catalog.pg_roles
      WHERE rolname = role_name AND (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)
    ) OR EXISTS (
      SELECT 1 FROM pg_catalog.pg_auth_members AS membership
      JOIN pg_catalog.pg_roles AS member_role ON member_role.oid = membership.member
      WHERE member_role.rolname = role_name
    ) THEN
      RAISE EXCEPTION 'AgentOps role has forbidden privileges: %', role_name;
    END IF;
  END LOOP;
END
$roles$;

REVOKE ALL ON DATABASE agentops FROM PUBLIC;
GRANT CONNECT ON DATABASE agentops TO agentops_migration, agentops_control,
  agentops_worker, agentops_gateway, agentops_audit_writer, agentops_audit_reader, agentops_archive;
GRANT CREATE ON DATABASE agentops TO agentops_migration;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO agentops_migration;
