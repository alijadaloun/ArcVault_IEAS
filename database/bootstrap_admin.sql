-- ArcVault AI — one-time bootstrap, run by a MySQL ADMIN account (e.g. root).
-- Creates ONLY the dedicated `arcvault_ai` database and a least-privilege
-- application user. Touches no other database or user. Safe to re-run.
--
-- The app password is NOT stored in this file. Run it like this:
--
--   mysql -u root -p
--   mysql> SET @app_pwd = '<value of MYSQL_PASSWORD from your local .env>';
--   mysql> SOURCE database/bootstrap_admin.sql;
--   mysql> SOURCE database/schema.sql;
--   mysql> SOURCE database/seed.sql;
--
-- If @app_pwd is not set, CONCAT() yields NULL and PREPARE fails — nothing
-- is created with an empty password.

CREATE DATABASE IF NOT EXISTS arcvault_ai
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;

-- Host-side Python scripts connect via localhost / 127.0.0.1.
-- The n8n container's source address (via host.docker.internal) is verified
-- in the next stage; a narrowly scoped host entry is added then if needed.
SET @sql = CONCAT('CREATE USER IF NOT EXISTS ''arcvault_app''@''localhost'' IDENTIFIED BY ', QUOTE(@app_pwd));
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql = CONCAT('CREATE USER IF NOT EXISTS ''arcvault_app''@''127.0.0.1'' IDENTIFIED BY ', QUOTE(@app_pwd));
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- Data access only: no DDL, no DELETE, no GRANT, no access outside arcvault_ai.
GRANT SELECT, INSERT, UPDATE ON arcvault_ai.* TO 'arcvault_app'@'localhost';
GRANT SELECT, INSERT, UPDATE ON arcvault_ai.* TO 'arcvault_app'@'127.0.0.1';

SET @app_pwd = NULL;
SET @sql = NULL;
