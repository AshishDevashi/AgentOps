-- Public, synthetic credentials for the local Compose stack only.
CREATE ROLE temporal LOGIN PASSWORD 'local-temporal-only';
CREATE ROLE keycloak LOGIN PASSWORD 'local-keycloak-only';

CREATE DATABASE agentops;
CREATE DATABASE temporal OWNER temporal;
CREATE DATABASE temporal_visibility OWNER temporal;
CREATE DATABASE keycloak OWNER keycloak;

REVOKE CONNECT ON DATABASE postgres, agentops, temporal, temporal_visibility, keycloak FROM PUBLIC;
