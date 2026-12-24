-- ==============================================================================
-- EcoProof — Optional MySQL Relational Sync Schema
-- Mirrors core transactional records alongside Firebase Auth + Firestore + Storage
-- so existing MySQL reporting/BI workflows continue to operate seamlessly.
-- ==============================================================================

CREATE DATABASE IF NOT EXISTS ecoproof_db
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE ecoproof_db;

CREATE TABLE IF NOT EXISTS users (
  firebase_uid     VARCHAR(128) NOT NULL PRIMARY KEY,
  email            VARCHAR(254) NULL UNIQUE,
  phone_number     VARCHAR(32)  NULL,
  display_name     VARCHAR(120) NOT NULL,
  role             ENUM('user', 'recycler', 'admin') NOT NULL DEFAULT 'user',
  organization     VARCHAR(120) NULL,
  created_at       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ewaste_requests (
  request_id             VARCHAR(64)  NOT NULL PRIMARY KEY,
  owner_uid              VARCHAR(128) NOT NULL,
  category               VARCHAR(32)  NOT NULL,
  description            TEXT         NOT NULL,
  estimated_weight_kg    DECIMAL(10,2) NOT NULL,
  pickup_address         VARCHAR(300) NOT NULL,
  status                 ENUM('pending', 'assigned', 'collected', 'batched', 'cancelled') NOT NULL DEFAULT 'pending',
  assigned_recycler_uid  VARCHAR(128) NULL,
  assigned_recycler_name VARCHAR(120) NULL,
  batch_id               VARCHAR(64)  NULL,
  geo_lat                DECIMAL(10,7) NULL,
  geo_lng                DECIMAL(10,7) NULL,
  created_at             DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at             DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  INDEX idx_requests_owner (owner_uid),
  INDEX idx_requests_recycler (assigned_recycler_uid),
  INDEX idx_requests_status (status),
  CONSTRAINT fk_requests_owner FOREIGN KEY (owner_uid) REFERENCES users(firebase_uid)
);

CREATE TABLE IF NOT EXISTS batches (
  batch_id               VARCHAR(64)  NOT NULL PRIMARY KEY,
  category               VARCHAR(32)  NOT NULL,
  status                 ENUM('created', 'collected', 'before_processing', 'in_process', 'after_processing', 'recycled') NOT NULL DEFAULT 'created',
  collection_weight_kg   DECIMAL(10,2) NOT NULL,
  assigned_recycler_uid  VARCHAR(128) NULL,
  assigned_recycler_name VARCHAR(120) NOT NULL,
  receipt_url            VARCHAR(2048) NULL,
  receipt_storage_path   VARCHAR(500)  NULL,
  created_by_uid         VARCHAR(128) NOT NULL,
  created_at             DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at             DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  INDEX idx_batches_recycler (assigned_recycler_uid),
  INDEX idx_batches_status (status)
);

CREATE TABLE IF NOT EXISTS batch_requests (
  batch_id   VARCHAR(64) NOT NULL,
  request_id VARCHAR(64) NOT NULL,
  PRIMARY KEY (batch_id, request_id),
  CONSTRAINT fk_br_batch FOREIGN KEY (batch_id) REFERENCES batches(batch_id) ON DELETE CASCADE,
  CONSTRAINT fk_br_request FOREIGN KEY (request_id) REFERENCES ewaste_requests(request_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS evidence_media (
  evidence_id      VARCHAR(64)  NOT NULL PRIMARY KEY,
  batch_id         VARCHAR(64)  NOT NULL,
  stage            ENUM('before_processing', 'in_process', 'after_processing', 'receipt') NOT NULL,
  storage_path     VARCHAR(500) NOT NULL,
  download_url     VARCHAR(2048) NOT NULL,
  content_type     VARCHAR(64)  NOT NULL,
  file_size_bytes  BIGINT       NOT NULL,
  geo_lat          DECIMAL(10,7) NULL,
  geo_lng          DECIMAL(10,7) NULL,
  caption          VARCHAR(300) NOT NULL DEFAULT '',
  uploaded_by_uid  VARCHAR(128) NOT NULL,
  uploaded_by_role ENUM('user', 'recycler', 'admin') NOT NULL,
  captured_at      DATETIME NOT NULL,
  created_at       DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  INDEX idx_evidence_batch (batch_id),
  INDEX idx_evidence_stage (stage),
  CONSTRAINT fk_evidence_batch FOREIGN KEY (batch_id) REFERENCES batches(batch_id) ON DELETE CASCADE
);
