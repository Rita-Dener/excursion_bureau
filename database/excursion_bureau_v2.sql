-- =====================================================================
-- Информационная система «Управление заявками на экскурсии» (версия v2.0)
-- Полный SQL-скрипт создания и наполнения обновлённой базы данных (ПП.05)
-- СУБД: MySQL 8.0 | Кодировка: utf8mb4_unicode_ci | Хранилище: InnoDB
-- =====================================================================

CREATE DATABASE IF NOT EXISTS excursion_bureau
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE excursion_bureau;

-- Очистка таблиц в порядке зависимостей (для чистого развёртывания v2.0)
SET FOREIGN_KEY_CHECKS = 0;
DROP TABLE IF EXISTS booking_status_history;
DROP TABLE IF EXISTS audit_logs;
DROP TABLE IF EXISTS bookings;
DROP TABLE IF EXISTS clients;
DROP TABLE IF EXISTS excursions;
DROP TABLE IF EXISTS users;
DROP TABLE IF EXISTS roles;
SET FOREIGN_KEY_CHECKS = 1;

-- 1. Справочник ролей пользователей (НОВАЯ ТАБЛИЦА v2.0, RBAC)
CREATE TABLE roles (
  id INT NOT NULL AUTO_INCREMENT,
  code VARCHAR(30) COLLATE utf8mb4_unicode_ci NOT NULL,
  name VARCHAR(100) COLLATE utf8mb4_unicode_ci NOT NULL,
  description VARCHAR(255) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_roles_code (code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 2. Пользователи системы (МОДИФИЦИРОВАНА v2.0: role_id FK + created_at)
CREATE TABLE users (
  id INT NOT NULL AUTO_INCREMENT,
  login VARCHAR(50) COLLATE utf8mb4_unicode_ci NOT NULL,
  password_hash VARCHAR(255) COLLATE utf8mb4_unicode_ci NOT NULL,
  role_id INT NOT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_users_login (login),
  KEY fk_users_role (role_id),
  CONSTRAINT fk_users_role FOREIGN KEY (role_id)
    REFERENCES roles (id) ON DELETE RESTRICT ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 3. Клиенты (сохранена из v1.0)
CREATE TABLE clients (
  id INT NOT NULL AUTO_INCREMENT,
  name VARCHAR(150) COLLATE utf8mb4_unicode_ci NOT NULL,
  last_name VARCHAR(150) COLLATE utf8mb4_unicode_ci NOT NULL,
  patronymic VARCHAR(150) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  phone VARCHAR(20) COLLATE utf8mb4_unicode_ci NOT NULL,
  email VARCHAR(100) COLLATE utf8mb4_unicode_ci NOT NULL,
  user_id INT DEFAULT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uq_clients_email (email),
  KEY fk_clients_user (user_id),
  CONSTRAINT fk_clients_user FOREIGN KEY (user_id)
    REFERENCES users (id) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 4. Экскурсии (сохранена из v1.0)
CREATE TABLE excursions (
  id INT NOT NULL AUTO_INCREMENT,
  title VARCHAR(150) COLLATE utf8mb4_unicode_ci NOT NULL,
  description TEXT COLLATE utf8mb4_unicode_ci NOT NULL,
  duration_hours DECIMAL(4,1) NOT NULL,
  date_time DATETIME NOT NULL,
  price DECIMAL(10,2) NOT NULL,
  capacity INT NOT NULL,
  image_url VARCHAR(255) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 5. Заявки на бронирование (МОДИФИЦИРОВАНА v2.0: 5 статусов жизненного цикла)
-- Допустимые статусы: pending, in_review, confirmed, completed, cancelled
CREATE TABLE bookings (
  id INT NOT NULL AUTO_INCREMENT,
  user_id INT DEFAULT NULL,
  client_id INT NOT NULL,
  excursion_id INT NOT NULL,
  booking_code VARCHAR(20) COLLATE utf8mb4_unicode_ci NOT NULL,
  seats_count INT NOT NULL,
  total_price DECIMAL(10,2) NOT NULL,
  status VARCHAR(30) COLLATE utf8mb4_unicode_ci NOT NULL DEFAULT 'pending',
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_bookings_code (booking_code),
  KEY fk_bookings_user (user_id),
  KEY fk_bookings_client (client_id),
  KEY fk_bookings_excursion (excursion_id),
  CONSTRAINT fk_bookings_client FOREIGN KEY (client_id)
    REFERENCES clients (id) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT fk_bookings_excursion FOREIGN KEY (excursion_id)
    REFERENCES excursions (id) ON DELETE RESTRICT ON UPDATE CASCADE,
  CONSTRAINT fk_bookings_user FOREIGN KEY (user_id)
    REFERENCES users (id) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 6. Журнал аудита действий пользователей (НОВАЯ ТАБЛИЦА v2.0)
CREATE TABLE audit_logs (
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

-- 7. История переходов статусов заявок (НОВАЯ ТАБЛИЦА v2.0, Модуль № 4)
CREATE TABLE booking_status_history (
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

-- =====================================================================
-- НАЧАЛЬНОЕ НАПОЛНЕНИЕ ТЕСТОВЫМИ ДАННЫМИ (v2.0)
-- Тестовые пароли:
--   admin_elena  (Администратор) -> 123
--   manager_ivan (Менеджер)      -> 111
--   Anna         (Клиент)        -> 12345
-- =====================================================================

INSERT INTO roles (id, code, name, description) VALUES
  (1, 'admin', 'Администратор', 'Полный доступ ко всем разделам ИС, управлению ролями и журналу аудита'),
  (2, 'manager', 'Менеджер', 'Операционная работа с экскурсиями и заявками без удаления и администрирования'),
  (3, 'client', 'Клиент', 'Личный кабинет клиента: оформление и просмотр собственных заявок и профиля');

INSERT INTO users (id, login, password_hash, role_id) VALUES
  (1, 'admin_elena', 'scrypt:32768:8:1$7i5ZZdFfkhdYMaF7$2429bfb3594914276e36f348cb92e1ee67c80d642acd89963943d508ed5169c4f1d88ccd934161c59d71a7d1823b7d4a42965f3a8ff90fcecb98487f1a998810', 1),
  (2, 'manager_ivan', 'scrypt:32768:8:1$nfMtWq9IXkM6Mo7L$3b3ef8e742c9cfaa9d69cefa40f5d1e3c3289be85173d04141de8599390a0ce4cf9eb767e28e001572c0966d6292a74b3fd4cbbc067f80c93ed875c5f710f844', 2),
  (3, 'Anna', 'scrypt:32768:8:1$yvFv4gB02CaDWVLO$9a7a93c1266eb93e073fd1bb9169036423fe20e1c107a035325833045b6d56fa49c6a1059ad1b40483e6ec9e0f93d3ac5f6e5550c4396eb7707f41e8a1de356f', 3);

INSERT INTO clients (id, name, last_name, patronymic, phone, email, user_id) VALUES
  (1, 'Анна', 'Смирнова', 'Сергеевна', '+7 (999) 123-45-67', 'anna.smirnova@example.com', 3),
  (2, 'Иван', 'Петров', 'Иванович', '+7 (999) 234-56-78', 'ivan.petrov@example.com', NULL);

INSERT INTO excursions (id, title, description, duration_hours, date_time, price, capacity, image_url) VALUES
  (1, 'Обзорная по городу', 'Посетите главные достопримечательности исторического центра города.', 3.0, '2026-12-25 12:00:00', 1500.00, 15, '/static/uploads/city_tour.jpg'),
  (2, 'Прогулка по каналам', 'Прогулка по каналам на комфортабельном катере с осмотром мостов.', 2.5, '2026-12-27 14:00:00', 1800.00, 15, '/static/uploads/canal_tour.jpg'),
  (3, 'Музей-заповедник', 'Экскурсия по архитектурно-этнографическому комплексу.', 4.0, '2026-12-29 11:00:00', 2200.00, 20, '/static/uploads/museum.jpg');

INSERT INTO bookings (id, user_id, client_id, excursion_id, booking_code, seats_count, total_price, status) VALUES
  (1, 1, 1, 1, 'BK-1042', 2, 3000.00, 'confirmed'),
  (2, 2, 1, 2, 'BK-1058', 3, 5400.00, 'in_review'),
  (3, NULL, 2, 3, 'BK-1075', 2, 4400.00, 'pending');

INSERT INTO booking_status_history (booking_id, old_status, new_status, changed_by, comment) VALUES
  (1, NULL, 'pending', 3, 'Заявка оформлена клиентом'),
  (1, 'pending', 'confirmed', 1, 'Места подтверждены администратором'),
  (2, NULL, 'pending', 3, 'Заявка оформлена клиентом'),
  (2, 'pending', 'in_review', 2, 'Заявка взята в работу менеджером'),
  (3, NULL, 'pending', NULL, 'Заявка оформлена на сайте');

INSERT INTO audit_logs (user_id, user_login, action, entity_type, entity_id, details, ip_address) VALUES
  (1, 'admin_elena', 'DB_INIT', 'system', NULL, 'Инициализация структуры БД excursion_bureau (версия v2.0)', '127.0.0.1'),
  (1, 'admin_elena', 'BOOKING_STATUS_CHANGE', 'booking', 1, 'Статус заявки BK-1042 изменён: pending -> confirmed', '127.0.0.1'),
  (2, 'manager_ivan', 'BOOKING_STATUS_CHANGE', 'booking', 2, 'Статус заявки BK-1058 изменён: pending -> in_review', '127.0.0.1');
