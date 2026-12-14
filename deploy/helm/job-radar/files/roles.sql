-- App roles. Run once, as the database owner, on a fresh database.
-- psql variables: core_password, api_password.
--   psql -v ON_ERROR_STOP=1 -v core_password=... -v api_password=... -f roles.sql
--
-- app_core: used by the workers; gets no privilege on schema pii (see the
-- first migration). app_api: used by the API; may also use pii.

CREATE ROLE app_core NOLOGIN;
CREATE ROLE app_api NOLOGIN;

CREATE ROLE radar_core LOGIN PASSWORD :'core_password' IN ROLE app_core;
CREATE ROLE radar_api LOGIN PASSWORD :'api_password' IN ROLE app_api;

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
