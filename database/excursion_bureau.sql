CREATE DATABASE IF NOT EXISTS excursion_bureau
  CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE excursion_bureau;

CREATE TABLE IF NOT EXISTS users (
  id int NOT NULL AUTO_INCREMENT,
  login varchar(50) COLLATE utf8mb4_unicode_ci NOT NULL,
  password_hash varchar(255) COLLATE utf8mb4_unicode_ci NOT NULL,
  role varchar(30) COLLATE utf8mb4_unicode_ci NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY login (login)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS clients (
  id int NOT NULL AUTO_INCREMENT,
  name varchar(150) COLLATE utf8mb4_unicode_ci NOT NULL,
  last_name varchar(150) COLLATE utf8mb4_unicode_ci NOT NULL,
  patronymic varchar(150) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  phone varchar(20) COLLATE utf8mb4_unicode_ci NOT NULL,
  email varchar(100) COLLATE utf8mb4_unicode_ci NOT NULL,
  user_id int DEFAULT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY email (email),
  KEY fk_clients_user (user_id),
  CONSTRAINT fk_clients_user FOREIGN KEY (user_id)
    REFERENCES users (id) ON DELETE SET NULL ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS excursions (
  id int NOT NULL AUTO_INCREMENT,
  title varchar(150) COLLATE utf8mb4_unicode_ci NOT NULL,
  description text COLLATE utf8mb4_unicode_ci NOT NULL,
  duration_hours decimal(4,1) NOT NULL,
  date_time datetime NOT NULL,
  price decimal(10,2) NOT NULL,
  capacity int NOT NULL,
  image_url varchar(255) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
  PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS bookings (
  id int NOT NULL AUTO_INCREMENT,
  user_id int DEFAULT NULL,
  client_id int NOT NULL,
  excursion_id int NOT NULL,
  booking_code varchar(20) COLLATE utf8mb4_unicode_ci NOT NULL,
  seats_count int NOT NULL,
  total_price decimal(10,2) NOT NULL,
  status varchar(30) COLLATE utf8mb4_unicode_ci NOT NULL DEFAULT 'pending',
  created_at datetime NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY booking_code (booking_code),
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

-- Тестовые данные
INSERT IGNORE INTO users (id, login, password_hash, role) VALUES
  (1, 'admin_elena', 'scrypt:32768:8:1$i9gbTYDjwPU02uGk$227d1c09270d076389c4d01b66279a647f1e8a64c35699d6111b0f9508d0efe3a993f1e0f73911107675ce9aa5845ae069e15b535f098b737f2da7f3f9f8ddd3', 'admin'),
  (2, 'admin_sergey', 'scrypt:32768:8:1$AFXFFRwwDqiCXeJX$e41891e03bd1df8607ef7168bd9f219815280aed4ef6e131daa1c0e6e0e13044ac7e5afdf166096380027160b729f26574145194ca87d524f9934be46ab421a7', 'admin'),
  (3, 'Anna', 'scrypt:32768:8:1$mDWPxvv6rHuZ1GIu$6ffada06145bc1f7641205d1c581de12bd3b4ce8eb2953758cce3e41f30b610d61313081c546ba5be80390a432bb597576306db1a947b6b4b3083745b916d9ac', 'client');

INSERT IGNORE INTO clients (id, name, last_name, patronymic, phone, email, user_id) VALUES
  (1, 'Анна', 'Смирнова', NULL, '+7 (999) 123-45-67', 'anna.smirnova@example.com', 3),
  (2, 'Иван', 'Петров', NULL, '+7 (999) 234-56-78', 'ivan.petrov@example.com', NULL);

INSERT IGNORE INTO excursions (id, title, description, duration_hours, date_time, price, capacity, image_url) VALUES
  (1, 'Обзорная по городу', 'Посетите главные достопримечательности исторического центра города.', 3.0, '2026-12-15 12:00:00', 1500.00, 15, '/static/uploads/city_tour.jpg'),
  (2, 'Прогулка по каналам', 'Прогулка по каналам на комфортабельном катере с осмотром мостов.', 2.5, '2026-12-20 14:00:00', 1800.00, 15, '/static/uploads/canal_tour.jpg'),
  (3, 'Музей-заповедник', 'Экскурсия по архитектурно-этнографическому комплексу.', 4.0, '2026-12-22 11:00:00', 2200.00, 20, '/static/uploads/museum.jpg');

INSERT IGNORE INTO bookings (id, user_id, client_id, excursion_id, booking_code, seats_count, total_price, status) VALUES
  (1, 1, 1, 1, 'BK-1042', 2, 3000.00, 'confirmed'),
  (2, NULL, 1, 2, 'BK-1058', 3, 5400.00, 'pending');
