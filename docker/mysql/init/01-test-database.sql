-- Separate database for integration and API tests, so tests never touch dev data.
CREATE DATABASE IF NOT EXISTS control_tower_test
  CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
GRANT ALL PRIVILEGES ON control_tower_test.* TO 'tower'@'%';
FLUSH PRIVILEGES;
