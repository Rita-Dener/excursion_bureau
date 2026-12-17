-- =====================================================================
-- SQL-скрипт миграции базы данных excursion_bureau: версия v1.0 -> v2.0
-- Сохраняет существующие данные v1.0 и добавляет сущности RBAC, аудита и истории
-- =====================================================================

USE excursion_bureau;

-- 1. Создаём справочник ролей
CREATE TABLE IF NOT EXISTS roles (
  id INT NOT NULL AUTO_INCREMENT,
  code VARCHAR(30) COLLATE utf8mb4_unicode_ci NOT NULL,
  name VARCHAR(100) COLLATE utf8mb4_unicode_ci NOT NULL,
  description VARCHAR(255) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_roles_code (code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT IGNORE INTO roles (id, code, name, description) VALUES
  (1, 'admin', 'Администратор', 'Полный доступ ко всем разделам ИС, управлению ролями и журналу аудита'),
  (2, 'manager', 'Менеджер', 'Операционная работа с экскурсиями и заявками без удаления и администрирования'),
  (3, 'client', 'Клиент', 'Личный кабинет клиента: оформление и просмотр собственных заявок и профиля');

-- 2. Модифицируем таблицу users: добавляем role_id и created_at, переносим значения из старого поля role
ALTER TABLE users
  ADD COLUMN role_id INT NULL AFTER password_hash,
  ADD COLUMN created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP AFTER role_id;

UPDATE users u
JOIN roles r ON r.code = u.role
SET u.role_id = r.id
WHERE u.role_id IS NULL;

UPDATE users SET role_id = 3 WHERE role_id IS NULL;

ALTER TABLE users
  MODIFY COLUMN role_id INT NOT NULL,
  ADD KEY fk_users_role (role_id),
  ADD CONSTRAINT fk_users_role FOREIGN KEY (role_id)
    REFERENCES roles (id) ON DELETE RESTRICT ON UPDATE CASCADE,
  DROP COLUMN role;

-- Добавляем тестового менеджера (пароль: 111) и обновляем тестовые пароли (admin_elena: 123, Anna: 12345)
INSERT IGNORE INTO users (login, password_hash, role_id) VALUES
  ('manager_ivan', 'scrypt:32768:8:1$nfMtWq9IXkM6Mo7L$3b3ef8e742c9cfaa9d69cefa40f5d1e3c3289be85173d04141de8599390a0ce4cf9eb767e28e001572c0966d6292a74b3fd4cbbc067f80c93ed875c5f710f844', 2);

UPDATE users SET password_hash = 'scrypt:32768:8:1$7i5ZZdFfkhdYMaF7$2429bfb3594914276e36f348cb92e1ee67c80d642acd89963943d508ed5169c4f1d88ccd934161c59d71a7d1823b7d4a42965f3a8ff90fcecb98487f1a998810' WHERE login = 'admin_elena';
UPDATE users SET password_hash = 'scrypt:32768:8:1$nfMtWq9IXkM6Mo7L$3b3ef8e742c9cfaa9d69cefa40f5d1e3c3289be85173d04141de8599390a0ce4cf9eb767e28e001572c0966d6292a74b3fd4cbbc067f80c93ed875c5f710f844' WHERE login = 'manager_ivan';
UPDATE users SET password_hash = 'scrypt:32768:8:1$yvFv4gB02CaDWVLO$9a7a93c1266eb93e073fd1bb9169036423fe20e1c107a035325833045b6d56fa49c6a1059ad1b40483e6ec9e0f93d3ac5f6e5550c4396eb7707f41e8a1de356f' WHERE login = 'Anna';

-- 3. Создаём таблицу журнала аудита
CREATE TABLE IF NOT EXISTS audit_logs (
  id INT NOT NULL AUTO_INCREMENT,
  user_id INT DEFAULT NULL,
  user_login VARCHAR(50) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  action VARCHAR(50) COLLATE utf8mb4_unicode_ci NOT NULL,
  entity_type VARCHAR(50) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  entity_id INT DEFAULT NULL,
  details TEXT COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  ip_address VARCHAR(45) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY fk_audit_user (user_id),
  KEY idx_audit_action (action),
  KEY idx_audit_created (created_at),
  CONSTRAINT fk_audit_user FOREIGN KEY (user_id)
    REFERENCES users (id) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 4. Создаём таблицу истории переходов статусов заявок
CREATE TABLE IF NOT EXISTS booking_status_history (
  id INT NOT NULL AUTO_INCREMENT,
  booking_id INT NOT NULL,
  old_status VARCHAR(30) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  new_status VARCHAR(30) COLLATE utf8mb4_unicode_ci NOT NULL,
  changed_by INT DEFAULT NULL,
  comment VARCHAR(255) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  changed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  KEY fk_history_booking (booking_id),
  KEY fk_history_user (changed_by),
  CONSTRAINT fk_history_booking FOREIGN KEY (booking_id)
    REFERENCES bookings (id) ON DELETE CASCADE ON UPDATE CASCADE,
  CONSTRAINT fk_history_user FOREIGN KEY (changed_by)
    REFERENCES users (id) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Заполняем начальную историю для существующих заявок v1.0
INSERT INTO booking_status_history (booking_id, old_status, new_status, changed_by, comment)
SELECT b.id, NULL, b.status, b.user_id, 'Перенос статуса при миграции с версии v1.0'
FROM bookings b
WHERE NOT EXISTS (
  SELECT 1 FROM booking_status_history h WHERE h.booking_id = b.id
);

INSERT INTO audit_logs (user_id, user_login, action, entity_type, entity_id, details, ip_address)
VALUES (1, 'admin_elena', 'DB_MIGRATION', 'system', NULL, 'Выполнена миграция БД с v1.0 до v2.0', '127.0.0.1');
