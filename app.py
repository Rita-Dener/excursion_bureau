import os
import random
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, send_from_directory
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from flask_wtf import FlaskForm
from flask_wtf.file import FileAllowed
from wtforms import StringField, PasswordField, IntegerField, FloatField, FileField, TextAreaField, SubmitField
from wtforms.validators import DataRequired, Length, EqualTo, Optional
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import mysql.connector

app = Flask(__name__)
app.config['SECRET_KEY'] = '123'
app.config['API_KEY'] = 'admin-secret-key-2026'
app.config['UPLOAD_FOLDER'] = os.path.join(app.root_path, 'static', 'uploads')

login_manager = LoginManager(app)
login_manager.login_view = 'login'
login_manager.login_message = 'Сначала выполните вход в систему'
login_manager.login_message_category = 'info'


def db(sql, params=(), one=False):
    conn = mysql.connector.connect(
        host='localhost',
        user='root',
        password='',
        database='excursion_bureau',
        port=3307
    )
    cursor = conn.cursor(dictionary=True)
    cursor.execute(sql, params)
    result = None
    if cursor.with_rows:
        result = cursor.fetchone() if one else cursor.fetchall()
    conn.commit()
    cursor.close()
    conn.close()
    return result

def init_db():
    # 1. Создаём базу данных excursion_bureau, если она ещё не создана
    root_conn = mysql.connector.connect(
        host='localhost',
        user='root',
        password='',
        port=3307
    )
    cur = root_conn.cursor()
    cur.execute(
        "CREATE DATABASE IF NOT EXISTS excursion_bureau "
        "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
    )
    root_conn.commit()
    cur.close()
    root_conn.close()

    # 2. Создаём таблицы, если их ещё нет
    db("""
        CREATE TABLE IF NOT EXISTS users (
          id int NOT NULL AUTO_INCREMENT,
          login varchar(50) COLLATE utf8mb4_unicode_ci NOT NULL,
          password_hash varchar(255) COLLATE utf8mb4_unicode_ci NOT NULL,
          role varchar(30) COLLATE utf8mb4_unicode_ci NOT NULL,
          PRIMARY KEY (id),
          UNIQUE KEY login (login)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")

    db("""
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
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")

    db("""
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
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")

    db("""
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
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")

    # 3. Заполняем таблицы тестовыми данными, если они ещё пустые
    if int(db("SELECT COUNT(*) AS c FROM users", one=True)['c']) == 0:
        db("""
            INSERT INTO users (id, login, password_hash, role) VALUES
              (1, 'admin_elena', %s, 'admin'),
              (2, 'admin_sergey', %s, 'admin'),
              (3, 'Anna', %s, 'client')""",
            (generate_password_hash('123'),
                    generate_password_hash('123'),
                    generate_password_hash('12345')))

    if int(db("SELECT COUNT(*) AS c FROM clients", one=True)['c']) == 0:
        db("""
            INSERT INTO clients (id, name, last_name, patronymic, phone, email, user_id) VALUES
              (1, 'Анна', 'Смирнова', NULL, '+7 (999) 123-45-67', 'anna.smirnova@example.com', 3),
              (2, 'Иван', 'Петров', NULL, '+7 (999) 234-56-78', 'ivan.petrov@example.com', NULL)""")

    if int(db("SELECT COUNT(*) AS c FROM excursions", one=True)['c']) == 0:
        db("""
            INSERT INTO excursions (id, title, description, duration_hours, date_time, price, capacity, image_url) VALUES
              (1, 'Обзорная по городу', 'Посетите главные достопримечательности исторического центра города.', 3.0, '2026-12-15 12:00:00', 1500.00, 15, '/static/uploads/city_tour.jpg'),
              (2, 'Прогулка по каналам', 'Прогулка по каналам на комфортабельном катере с осмотром мостов.', 2.5, '2026-12-20 14:00:00', 1800.00, 15, '/static/uploads/canal_tour.jpg'),
              (3, 'Музей-заповедник', 'Экскурсия по архитектурно-этнографическому комплексу.', 4.0, '2026-12-22 11:00:00', 2200.00, 20, '/static/uploads/museum.jpg')""")

    if int(db("SELECT COUNT(*) AS c FROM bookings", one=True)['c']) == 0:
        db("""
            INSERT INTO bookings (id, user_id, client_id, excursion_id, booking_code, seats_count, total_price, status) VALUES
              (1, 1, 1, 1, 'BK-1042', 2, 3000.00, 'confirmed'),
              (2, NULL, 1, 2, 'BK-1058', 3, 5400.00, 'pending')""")

    print("База данных excursion_bureau развёрнута и заполнена тестовыми данными.")


class User(UserMixin):
    def __init__(self, row):
        self.id = str(row['id'])
        self.login = row['login']
        self.role = row['role']


@login_manager.user_loader
def load_user(user_id):
    row = db('SELECT * FROM users WHERE id = %s', (user_id,), True)
    if not row:
        return None
    return User(row)


def get_free_seats(excursion_id):
    exc = db('SELECT capacity FROM excursions WHERE id = %s', (excursion_id,), True)
    if not exc:
        return 0
    taken_row = db(
        "SELECT COALESCE(SUM(seats_count), 0) AS taken FROM bookings WHERE excursion_id = %s AND status = 'confirmed'",
        (excursion_id,),
        True
    )
    taken = int(taken_row['taken'] or 0)
    return max(0, int(exc['capacity']) - taken)


# ==================== ФОРМЫ FLASK-WTF ====================

class LoginForm(FlaskForm):
    login = StringField('Логин', validators=[DataRequired()])
    password = PasswordField('Пароль', validators=[DataRequired()])
    submit = SubmitField('Войти')


class RegisterClientForm(FlaskForm):
    login = StringField('Логин', validators=[DataRequired(), Length(min=3, max=50)])
    last_name = StringField('Фамилия', validators=[DataRequired(), Length(min=2, max=150)])
    name = StringField('Имя', validators=[DataRequired(), Length(min=2, max=150)])
    patronymic = StringField('Отчество', validators=[Optional(), Length(max=150)])
    phone = StringField('Телефон', validators=[DataRequired(), Length(min=5, max=20)])
    email = StringField('Email', validators=[DataRequired(), Length(min=5, max=100)])
    password = PasswordField('Пароль', validators=[DataRequired(), Length(min=4, max=100)])
    repeat_password = PasswordField('Повторите пароль', validators=[
        DataRequired(),
        EqualTo('password', message='Пароли не совпадают')
    ])
    submit = SubmitField('Зарегистрироваться')


class ClientProfileForm(FlaskForm):
    last_name = StringField('Фамилия', validators=[DataRequired(), Length(min=2, max=150)])
    name = StringField('Имя', validators=[DataRequired(), Length(min=2, max=150)])
    patronymic = StringField('Отчество', validators=[Optional(), Length(max=150)])
    phone = StringField('Телефон', validators=[DataRequired(), Length(min=5, max=20)])
    email = StringField('Email', validators=[DataRequired(), Length(min=5, max=100)])
    submit = SubmitField('Сохранить изменения')


class ChangePasswordForm(FlaskForm):
    old_password = PasswordField('Текущий пароль', validators=[DataRequired()])
    new_password = PasswordField('Новый пароль', validators=[DataRequired(), Length(min=4, max=100)])
    repeat_password = PasswordField('Повторите новый пароль', validators=[
        DataRequired(),
        EqualTo('new_password', message='Новые пароли не совпадают')
    ])
    submit = SubmitField('Сменить пароль')


class ExcursionForm(FlaskForm):
    title = StringField('Название экскурсии', validators=[DataRequired(), Length(min=3, max=150)])
    date_time = StringField('Дата и время проведения', validators=[DataRequired()])
    duration_hours = FloatField('Продолжительность (ч)', validators=[DataRequired()])
    price = FloatField('Стоимость (₽)', validators=[DataRequired()])
    capacity = IntegerField('Вместимость группы', validators=[DataRequired()])
    image_url = FileField('Изображение экскурсии', validators=[
        Optional(),
        FileAllowed(['jpg', 'jpeg', 'png', 'webp'], 'Разрешены JPG, JPEG, PNG и WEBP')
    ])
    description = TextAreaField('Описание', validators=[DataRequired(), Length(min=5, max=500)])
    submit = SubmitField('Сохранить')


class StaffForm(FlaskForm):
    login = StringField('Логин', validators=[DataRequired(), Length(min=3, max=50)])
    password = PasswordField('Пароль', validators=[Optional(), Length(min=4, max=100)])
    submit = SubmitField('Сохранить')


@app.route('/uploads/<path:filename>')
def uploaded_file(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)


# ==================== ОСНОВНЫЕ МАРШРУТЫ ====================

@app.route('/')
def index():
    search = request.args.get('search', '').strip()
    sort = request.args.get('sort', 'date_asc')

    sql = 'SELECT * FROM excursions WHERE title LIKE %s'
    params = [f'%{search}%']

    if sort == 'price_asc':
        sql += ' ORDER BY price ASC'
    elif sort == 'price_desc':
        sql += ' ORDER BY price DESC'
    elif sort == 'date_desc':
        sql += ' ORDER BY date_time DESC'
    else:
        sql += ' ORDER BY date_time ASC'

    excursions = db(sql, tuple(params))
    return render_template('index.html', excursions=excursions, search=search, sort=sort)


@app.route('/excursions/<int:excursion_id>')
def excursion_detail(excursion_id):
    exc = db('SELECT * FROM excursions WHERE id = %s', (excursion_id,), True)
    if not exc:
        flash('Экскурсия не найдена', 'error')
        return redirect(url_for('index'))
    exc['free_seats'] = get_free_seats(excursion_id)

    similar_excursions = db(
        'SELECT * FROM excursions WHERE id != %s ORDER BY date_time ASC LIMIT 3',
        (excursion_id,)
    )
    return render_template(
        'excursion_detail.html',
        excursion=exc,
        similar_excursions=similar_excursions
    )


@app.route('/booking', methods=['GET', 'POST'])
def booking_page():
    selected_id = request.args.get('excursion_id', type=int)
    excursions = db('SELECT * FROM excursions ORDER BY date_time ASC')

    tracking_code = (request.args.get('code') or '').strip().upper()
    tracked_booking = None
    if tracking_code:
        tracked_booking = db(
            'SELECT bookings.booking_code, bookings.seats_count, bookings.total_price, bookings.status, '
            'excursions.title AS excursion_title, excursions.date_time AS excursion_date '
            'FROM bookings '
            'JOIN excursions ON bookings.excursion_id = excursions.id '
            'WHERE UPPER(bookings.booking_code) = %s',
            (tracking_code,),
            True
        )
        if not tracked_booking:
            flash(f'Заявка с кодом {tracking_code} не найдена', 'error')

    current_client = None
    if current_user.is_authenticated and current_user.role == 'client':
        current_client = db('SELECT * FROM clients WHERE user_id = %s', (int(current_user.id),), True)

    if request.method == 'POST':
        exc_id = int(request.form.get('excursion_id') or 0)
        last_name = (request.form.get('last_name') or '').strip()
        name = (request.form.get('name') or '').strip()
        patronymic = (request.form.get('patronymic') or '').strip() or None
        phone = (request.form.get('phone') or '').strip()
        email = (request.form.get('email') or '').strip()
        seats_count = int(request.form.get('seats_count') or 0)

        exc = db('SELECT * FROM excursions WHERE id = %s', (exc_id,), True)
        if not exc or not last_name or not name or not phone or not email or seats_count <= 0:
            flash('Заполните все обязательные поля корректно', 'error')
            return redirect(url_for('booking_page', excursion_id=exc_id))

        if get_free_seats(exc_id) < seats_count:
            flash('Недостаточно свободных мест на выбранную экскурсию', 'error')
            return redirect(url_for('booking_page', excursion_id=exc_id))

        client_user_id = int(current_user.id) if current_user.is_authenticated and current_user.role == 'client' else None

        client = None
        if client_user_id:
            client = db('SELECT * FROM clients WHERE user_id = %s', (client_user_id,), True)
        if not client:
            client = db('SELECT * FROM clients WHERE email = %s', (email,), True)

        if client:
            client_id = client['id']
            db(
                'UPDATE clients SET name = %s, last_name = %s, patronymic = %s, phone = %s, email = %s, '
                'user_id = COALESCE(user_id, %s) WHERE id = %s',
                (name, last_name, patronymic, phone, email, client_user_id, client_id)
            )
        else:
            db(
                'INSERT INTO clients (name, last_name, patronymic, phone, email, user_id) '
                'VALUES (%s, %s, %s, %s, %s, %s)',
                (name, last_name, patronymic, phone, email, client_user_id)
            )
            new_client = db('SELECT id FROM clients WHERE email = %s', (email,), True)
            client_id = new_client['id']

        booking_code = f"BK-{random.randint(1000, 9999)}"
        total_price = float(exc['price']) * seats_count
        staff_user_id = int(current_user.id) if current_user.is_authenticated and current_user.role == 'admin' else None

        db(
            'INSERT INTO bookings (user_id, client_id, excursion_id, booking_code, seats_count, total_price, status) '
            "VALUES (%s, %s, %s, %s, %s, %s, 'pending')",
            (staff_user_id, client_id, exc_id, booking_code, seats_count, total_price)
        )
        flash(f'Заявка оформлена! Код бронирования: {booking_code}', 'success')
        if current_user.is_authenticated and current_user.role == 'client':
            return redirect(url_for('client_dashboard'))
        return redirect(url_for('booking_page', code=booking_code))

    return render_template(
        'booking_form.html',
        excursions=excursions,
        selected_id=selected_id,
        client=current_client,
        tracking_code=tracking_code,
        tracked_booking=tracked_booking
    )


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        if current_user.role == 'admin':
            return redirect(url_for('admin_bookings'))
        return redirect(url_for('client_dashboard'))

    form = LoginForm()
    if form.validate_on_submit():
        user_row = db('SELECT * FROM users WHERE login = %s', (form.login.data.strip(),), True)
        if not user_row or not check_password_hash(user_row['password_hash'], form.password.data):
            flash('Неверный логин или пароль', 'error')
            return redirect(url_for('login'))

        user = User(user_row)
        login_user(user)
        flash('Вы успешно вошли в систему', 'success')
        if user.role == 'admin':
            return redirect(url_for('admin_bookings'))
        return redirect(url_for('client_dashboard'))

    return render_template('login.html', form=form)


@app.route('/register', methods=['GET', 'POST'])
def register():
    form = RegisterClientForm()
    if form.validate_on_submit():
        login_val = form.login.data.strip()
        email_val = form.email.data.strip()
        last_name_val = form.last_name.data.strip()
        name_val = form.name.data.strip()
        patronymic_val = (form.patronymic.data or '').strip() or None
        phone_val = form.phone.data.strip()

        existing_login = db('SELECT id FROM users WHERE login = %s', (login_val,), True)
        if existing_login:
            flash('Пользователь с таким логином уже существует', 'error')
            return redirect(url_for('register'))

        existing_client = db('SELECT * FROM clients WHERE email = %s', (email_val,), True)
        if existing_client and existing_client.get('user_id'):
            flash('Клиент с таким email уже зарегистрирован', 'error')
            return redirect(url_for('register'))

        password_hash = generate_password_hash(form.password.data)
        db(
            "INSERT INTO users (login, password_hash, role) VALUES (%s, %s, 'client')",
            (login_val, password_hash)
        )
        new_user = db('SELECT id FROM users WHERE login = %s', (login_val,), True)
        new_user_id = new_user['id']

        if existing_client:
            db(
                'UPDATE clients SET name = %s, last_name = %s, patronymic = %s, phone = %s, user_id = %s WHERE id = %s',
                (name_val, last_name_val, patronymic_val, phone_val, new_user_id, existing_client['id'])
            )
        else:
            db(
                'INSERT INTO clients (name, last_name, patronymic, phone, email, user_id) '
                'VALUES (%s, %s, %s, %s, %s, %s)',
                (name_val, last_name_val, patronymic_val, phone_val, email_val, new_user_id)
            )

        flash('Регистрация прошла успешно! Теперь войдите в систему', 'success')
        return redirect(url_for('login'))

    return render_template('register.html', form=form)


@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('Вы вышли из системы', 'info')
    return redirect(url_for('index'))


# ==================== ЛИЧНЫЙ КАБИНЕТ КЛИЕНТА ====================

@app.route('/client/dashboard')
@login_required
def client_dashboard():
    if current_user.role != 'client':
        flash('Доступ запрещён', 'error')
        return redirect(url_for('index'))

    status_filter = request.args.get('status', '')
    client = db('SELECT * FROM clients WHERE user_id = %s', (int(current_user.id),), True)
    bookings = []

    if client:
        sql = (
            'SELECT bookings.*, excursions.title AS excursion_title, excursions.date_time AS excursion_date '
            'FROM bookings '
            'JOIN excursions ON bookings.excursion_id = excursions.id '
            'WHERE bookings.client_id = %s'
        )
        params = [client['id']]

        if status_filter in ('pending', 'confirmed', 'cancelled'):
            sql += ' AND bookings.status = %s'
            params.append(status_filter)

        sql += ' ORDER BY bookings.id DESC'
        bookings = db(sql, tuple(params))
    else:
        client = {'name': current_user.login, 'last_name': '', 'patronymic': None, 'phone': '', 'email': ''}

    return render_template('client_dashboard.html', client=client, bookings=bookings, status_filter=status_filter)


@app.route('/client/profile', methods=['GET', 'POST'])
@login_required
def client_profile():
    if current_user.role != 'client':
        flash('Доступ запрещён', 'error')
        return redirect(url_for('index'))

    client = db('SELECT * FROM clients WHERE user_id = %s', (int(current_user.id),), True)
    form = ClientProfileForm()

    if request.method == 'GET' and client:
        form.last_name.data = client['last_name']
        form.name.data = client['name']
        form.patronymic.data = client['patronymic']
        form.phone.data = client['phone']
        form.email.data = client['email']

    if form.validate_on_submit():
        last_name_val = form.last_name.data.strip()
        name_val = form.name.data.strip()
        patronymic_val = (form.patronymic.data or '').strip() or None
        phone_val = form.phone.data.strip()
        email_val = form.email.data.strip()

        if client:
            duplicate = db(
                'SELECT id FROM clients WHERE email = %s AND id != %s',
                (email_val, client['id']),
                True
            )
            if duplicate:
                flash('Этот email уже используется другим клиентом', 'error')
                return redirect(url_for('client_profile'))

            db(
                'UPDATE clients SET last_name = %s, name = %s, patronymic = %s, phone = %s, email = %s WHERE id = %s',
                (last_name_val, name_val, patronymic_val, phone_val, email_val, client['id'])
            )
        else:
            duplicate = db('SELECT id FROM clients WHERE email = %s', (email_val,), True)
            if duplicate:
                flash('Этот email уже используется другим клиентом', 'error')
                return redirect(url_for('client_profile'))

            db(
                'INSERT INTO clients (last_name, name, patronymic, phone, email, user_id) VALUES (%s, %s, %s, %s, %s, %s)',
                (last_name_val, name_val, patronymic_val, phone_val, email_val, int(current_user.id))
            )

        flash('Контактные данные обновлены', 'success')
        return redirect(url_for('client_dashboard'))

    return render_template('client_profile.html', form=form)


@app.route('/client/password', methods=['GET', 'POST'])
@login_required
def client_change_password():
    if current_user.role != 'client':
        flash('Доступ запрещён', 'error')
        return redirect(url_for('index'))

    form = ChangePasswordForm()
    if form.validate_on_submit():
        user_row = db('SELECT password_hash FROM users WHERE id = %s', (int(current_user.id),), True)
        if not user_row or not check_password_hash(user_row['password_hash'], form.old_password.data):
            flash('Неверный текущий пароль', 'error')
            return redirect(url_for('client_change_password'))

        new_hash = generate_password_hash(form.new_password.data)
        db('UPDATE users SET password_hash = %s WHERE id = %s', (new_hash, int(current_user.id)))
        flash('Пароль успешно изменён', 'success')
        return redirect(url_for('client_dashboard'))

    return render_template('client_password.html', form=form)


@app.route('/client/bookings/<int:booking_id>/cancel', methods=['POST'])
@login_required
def client_cancel_booking(booking_id):
    if current_user.role != 'client':
        flash('Доступ запрещён', 'error')
        return redirect(url_for('index'))

    client = db('SELECT id FROM clients WHERE user_id = %s', (int(current_user.id),), True)
    if not client:
        flash('Профиль клиента не найден', 'error')
        return redirect(url_for('client_dashboard'))

    booking = db(
        'SELECT * FROM bookings WHERE id = %s AND client_id = %s',
        (booking_id, client['id']),
        True
    )
    if not booking:
        flash('Заявка не найдена или недоступна', 'error')
        return redirect(url_for('client_dashboard'))

    if booking['status'] != 'pending':
        flash('Отменить можно только заявку со статусом «На рассмотрении»', 'error')
        return redirect(url_for('client_dashboard'))

    db("UPDATE bookings SET status = 'cancelled' WHERE id = %s", (booking_id,))
    flash('Заявка отменена', 'info')
    return redirect(url_for('client_dashboard'))


# ==================== АДМИНИСТРАТИВНЫЕ МАРШРУТЫ ====================

@app.route('/admin/bookings')
@login_required
def admin_bookings():
    if current_user.role != 'admin':
        flash('Доступ запрещён', 'error')
        return redirect(url_for('index'))

    search = request.args.get('search', '').strip()
    status = request.args.get('status', '')

    sql = (
        'SELECT bookings.id, bookings.booking_code, bookings.seats_count, bookings.total_price, bookings.status, '
        'clients.last_name, clients.name, clients.patronymic, '
        'excursions.title AS excursion_title, excursions.date_time AS excursion_date '
        'FROM bookings '
        'JOIN clients ON bookings.client_id = clients.id '
        'JOIN excursions ON bookings.excursion_id = excursions.id '
        'WHERE (bookings.booking_code LIKE %s OR clients.last_name LIKE %s OR clients.name LIKE %s OR excursions.title LIKE %s)'
    )
    like_val = f'%{search}%'
    params = [like_val, like_val, like_val, like_val]

    if status in ('pending', 'confirmed', 'cancelled'):
        sql += ' AND bookings.status = %s'
        params.append(status)

    sql += ' ORDER BY bookings.id DESC'
    bookings = db(sql, tuple(params))

    stats_row = db(
        "SELECT "
        "COUNT(*) AS total_count, "
        "SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS pending_count, "
        "COALESCE(SUM(CASE WHEN status = 'confirmed' THEN total_price ELSE 0 END), 0) AS confirmed_sum "
        "FROM bookings",
        one=True
    )
    stats = {
        'total_count': int(stats_row['total_count'] or 0),
        'pending_count': int(stats_row['pending_count'] or 0),
        'confirmed_sum': float(stats_row['confirmed_sum'] or 0),
    }

    return render_template('admin_bookings.html', bookings=bookings, search=search, status=status, stats=stats)


@app.route('/admin/bookings/<int:booking_id>/status', methods=['POST'])
@login_required
def change_booking_status(booking_id):
    if current_user.role != 'admin':
        flash('Доступ запрещён', 'error')
        return redirect(url_for('index'))

    new_status = request.form.get('status')
    booking = db('SELECT * FROM bookings WHERE id = %s', (booking_id,), True)
    if not booking:
        flash('Заявка не найдена', 'error')
        return redirect(url_for('admin_bookings'))

    if new_status not in ('confirmed', 'cancelled'):
        flash('Недопустимый статус', 'error')
        return redirect(url_for('admin_bookings'))

    if new_status == 'confirmed' and booking['status'] != 'confirmed':
        if get_free_seats(booking['excursion_id']) < int(booking['seats_count']):
            flash('Недостаточно свободных мест для подтверждения заявки', 'error')
            return redirect(url_for('admin_bookings'))

    db(
        'UPDATE bookings SET status = %s, user_id = %s WHERE id = %s',
        (new_status, int(current_user.id), booking_id)
    )
    flash('Статус заявки обновлён', 'success')
    return redirect(url_for('admin_bookings'))


@app.route('/admin/excursions')
@login_required
def admin_excursions():
    if current_user.role != 'admin':
        flash('Доступ запрещён', 'error')
        return redirect(url_for('index'))

    search = request.args.get('search', '').strip()
    period = request.args.get('period', 'all')

    sql = 'SELECT * FROM excursions WHERE title LIKE %s'
    params = [f'%{search}%']

    if period == 'upcoming':
        sql += ' AND date_time >= NOW()'
    elif period == 'past':
        sql += ' AND date_time < NOW()'

    sql += ' ORDER BY date_time ASC'
    excursions = db(sql, tuple(params))

    return render_template('admin_excursions.html', excursions=excursions, search=search, period=period)


@app.route('/admin/excursions/new', methods=['GET', 'POST'])
@login_required
def admin_excursion_new():
    if current_user.role != 'admin':
        flash('Доступ запрещён', 'error')
        return redirect(url_for('index'))

    form = ExcursionForm()
    if form.validate_on_submit():
        img_path_db = None
        file = form.image_url.data
        if file and file.filename:
            filename = secure_filename(file.filename)
            os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
            file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
            img_path_db = f'/static/uploads/{filename}'

        dt_str = datetime.strptime(form.date_time.data, '%Y-%m-%dT%H:%M').strftime('%Y-%m-%d %H:%M:%S')
        db(
            'INSERT INTO excursions (title, description, duration_hours, date_time, price, capacity, image_url) '
            'VALUES (%s, %s, %s, %s, %s, %s, %s)',
            (form.title.data, form.description.data, form.duration_hours.data,
             dt_str, form.price.data, form.capacity.data, img_path_db)
        )
        flash('Экскурсия добавлена', 'success')
        return redirect(url_for('admin_excursions'))

    return render_template('excursion_form.html', form=form, excursion=None)


@app.route('/admin/excursions/<int:excursion_id>/edit', methods=['GET', 'POST'])
@login_required
def admin_excursion_edit(excursion_id):
    if current_user.role != 'admin':
        flash('Доступ запрещён', 'error')
        return redirect(url_for('index'))

    excursion = db('SELECT * FROM excursions WHERE id = %s', (excursion_id,), True)
    if not excursion:
        flash('Экскурсия не найдена', 'error')
        return redirect(url_for('admin_excursions'))

    form = ExcursionForm()
    if request.method == 'GET':
        form.title.data = excursion['title']
        form.description.data = excursion['description']
        form.duration_hours.data = excursion['duration_hours']
        form.price.data = excursion['price']
        form.capacity.data = excursion['capacity']
        if isinstance(excursion.get('date_time'), datetime):
            form.date_time.data = excursion['date_time'].strftime('%Y-%m-%dT%H:%M')

    if form.validate_on_submit():
        file = form.image_url.data
        if file and file.filename:
            filename = secure_filename(file.filename)
            os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
            file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
            img_path_db = f'/static/uploads/{filename}'
        else:
            img_path_db = excursion.get('image_url')

        dt_str = datetime.strptime(form.date_time.data, '%Y-%m-%dT%H:%M').strftime('%Y-%m-%d %H:%M:%S')
        db(
            'UPDATE excursions SET title=%s, description=%s, duration_hours=%s, '
            'date_time=%s, price=%s, capacity=%s, image_url=%s WHERE id=%s',
            (form.title.data, form.description.data, form.duration_hours.data,
             dt_str, form.price.data, form.capacity.data, img_path_db, excursion_id)
        )
        flash('Экскурсия обновлена', 'success')
        return redirect(url_for('admin_excursions'))

    return render_template('excursion_form.html', form=form, excursion=excursion)


@app.route('/admin/excursions/<int:excursion_id>/delete', methods=['POST'])
@login_required
def admin_excursion_delete(excursion_id):
    if current_user.role != 'admin':
        flash('Доступ запрещён', 'error')
        return redirect(url_for('index'))

    has_bookings = db('SELECT id FROM bookings WHERE excursion_id = %s LIMIT 1', (excursion_id,), True)
    if has_bookings:
        flash('Нельзя удалить экскурсию, по которой есть заявки', 'error')
        return redirect(url_for('admin_excursions'))

    db('DELETE FROM excursions WHERE id = %s', (excursion_id,))
    flash('Экскурсия удалена', 'success')
    return redirect(url_for('admin_excursions'))


@app.route('/admin/staff')
@login_required
def admin_staff():
    if current_user.role != 'admin':
        flash('Доступ запрещён', 'error')
        return redirect(url_for('index'))

    staff = db("SELECT id, login, role FROM users WHERE role = 'admin' ORDER BY id ASC")
    return render_template('admin_staff.html', staff=staff)


@app.route('/admin/staff/new', methods=['GET', 'POST'])
@login_required
def admin_staff_new():
    if current_user.role != 'admin':
        flash('Доступ запрещён', 'error')
        return redirect(url_for('index'))

    form = StaffForm()
    if form.validate_on_submit():
        if not form.password.data:
            flash('Укажите пароль для нового сотрудника', 'error')
            return redirect(url_for('admin_staff_new'))

        exists = db('SELECT id FROM users WHERE login = %s', (form.login.data.strip(),), True)
        if exists:
            flash('Такой логин уже существует', 'error')
            return redirect(url_for('admin_staff_new'))

        db(
            "INSERT INTO users (login, password_hash, role) VALUES (%s, %s, 'admin')",
            (form.login.data.strip(), generate_password_hash(form.password.data))
        )
        flash('Сотрудник добавлен', 'success')
        return redirect(url_for('admin_staff'))

    return render_template('staff_form.html', form=form, user=None)


@app.route('/admin/staff/<int:user_id>/edit', methods=['GET', 'POST'])
@login_required
def admin_staff_edit(user_id):
    if current_user.role != 'admin':
        flash('Доступ запрещён', 'error')
        return redirect(url_for('index'))

    user_row = db('SELECT * FROM users WHERE id = %s', (user_id,), True)
    if not user_row:
        flash('Сотрудник не найден', 'error')
        return redirect(url_for('admin_staff'))

    form = StaffForm()
    if request.method == 'GET':
        form.login.data = user_row['login']

    if form.validate_on_submit():
        duplicate = db(
            'SELECT id FROM users WHERE login = %s AND id != %s',
            (form.login.data.strip(), user_id),
            True
        )
        if duplicate:
            flash('Такой логин уже занят', 'error')
            return redirect(url_for('admin_staff_edit', user_id=user_id))

        if form.password.data:
            db(
                'UPDATE users SET login = %s, password_hash = %s WHERE id = %s',
                (form.login.data.strip(), generate_password_hash(form.password.data), user_id)
            )
        else:
            db('UPDATE users SET login = %s WHERE id = %s', (form.login.data.strip(), user_id))

        flash('Данные сотрудника сохранены', 'success')
        return redirect(url_for('admin_staff'))

    return render_template('staff_form.html', form=form, user=user_row)


@app.route('/admin/staff/<int:user_id>/delete', methods=['POST'])
@login_required
def admin_staff_delete(user_id):
    if current_user.role != 'admin':
        flash('Доступ запрещён', 'error')
        return redirect(url_for('index'))

    if int(current_user.id) == user_id:
        flash('Нельзя удалить собственную учётную запись', 'error')
        return redirect(url_for('admin_staff'))

    db('DELETE FROM users WHERE id = %s', (user_id,))
    flash('Сотрудник удалён', 'success')
    return redirect(url_for('admin_staff'))


@app.route('/admin/clients')
@login_required
def admin_clients():
    if current_user.role != 'admin':
        flash('Доступ запрещён', 'error')
        return redirect(url_for('index'))

    search = request.args.get('search', '').strip()
    if search:
        like_val = f'%{search}%'
        clients = db(
            'SELECT * FROM clients WHERE last_name LIKE %s OR name LIKE %s OR phone LIKE %s OR email LIKE %s ORDER BY id ASC',
            (like_val, like_val, like_val, like_val)
        )
    else:
        clients = db('SELECT * FROM clients ORDER BY id ASC')

    return render_template('admin_clients.html', clients=clients, search=search)


# ==================== REST API (JSON) — 11 ОПЕРАЦИЙ С API-КЛЮЧОМ ====================

def check_admin_api_key():
    api_key = request.headers.get('X-API-Key', '').strip()
    if not api_key:
        return jsonify({'error': 'Требуется API-ключ в заголовке X-API-Key'}), 401
    if api_key != app.config['API_KEY']:
        return jsonify({'error': 'Недействительный API-ключ: доступ разрешён только администратору'}), 403
    return None


# --- Сущность 1: Экскурсии (5 операций) ---

# 1. Публично: список экскурсий
@app.route('/api/excursions', methods=['GET'])
def api_excursions():
    search = request.args.get('search', '').strip()
    if search:
        rows = db('SELECT * FROM excursions WHERE title LIKE %s ORDER BY id ASC', (f'%{search}%',))
    else:
        rows = db('SELECT * FROM excursions ORDER BY id ASC')

    for r in rows:
        r['free_seats'] = get_free_seats(r['id'])
        if isinstance(r.get('date_time'), datetime):
            r['date_time'] = r['date_time'].isoformat()
        if r.get('duration_hours') is not None:
            r['duration_hours'] = float(r['duration_hours'])
        if r.get('price') is not None:
            r['price'] = float(r['price'])
    return jsonify(rows), 200


# 2. Публично: просмотр одной экскурсии
@app.route('/api/excursions/<int:excursion_id>', methods=['GET'])
def api_excursion_detail(excursion_id):
    row = db('SELECT * FROM excursions WHERE id = %s', (excursion_id,), True)
    if not row:
        return jsonify({'error': 'Экскурсия не найдена'}), 404
    row['free_seats'] = get_free_seats(excursion_id)
    if isinstance(row.get('date_time'), datetime):
        row['date_time'] = row['date_time'].isoformat()
    if row.get('duration_hours') is not None:
        row['duration_hours'] = float(row['duration_hours'])
    if row.get('price') is not None:
        row['price'] = float(row['price'])
    return jsonify(row), 200


# 3. Администратор (X-API-Key): добавление экскурсии
@app.route('/api/excursions', methods=['POST'])
def api_add_excursion():
    auth_err = check_admin_api_key()
    if auth_err:
        return auth_err

    data = request.get_json(silent=True)
    if not data:
        return jsonify({'error': 'Нет JSON-данных'}), 400

    title = (data.get('title') or '').strip()
    description = (data.get('description') or '').strip()
    duration_hours = data.get('duration_hours')
    date_time = (data.get('date_time') or '').strip()
    price = data.get('price')
    capacity = data.get('capacity')
    image_url = data.get('image_url')

    if not title or not description or duration_hours is None or not date_time or price is None or capacity is None:
        return jsonify({'error': 'Заполните все обязательные поля экскурсии'}), 400

    try:
        duration_val = float(duration_hours)
        price_val = float(price)
        capacity_val = int(capacity)
        dt_val = datetime.fromisoformat(date_time).strftime('%Y-%m-%d %H:%M:%S')
    except (ValueError, TypeError):
        return jsonify({'error': 'Некорректный формат числовых полей или даты'}), 400

    if duration_val <= 0 or price_val < 0 or capacity_val <= 0:
        return jsonify({'error': 'Недопустимые значения длительности, цены или вместимости'}), 400

    db(
        'INSERT INTO excursions (title, description, duration_hours, date_time, price, capacity, image_url) '
        'VALUES (%s, %s, %s, %s, %s, %s, %s)',
        (title, description, duration_val, dt_val, price_val, capacity_val, image_url)
    )
    created = db('SELECT * FROM excursions ORDER BY id DESC LIMIT 1', one=True)
    created['duration_hours'] = float(created['duration_hours'])
    created['price'] = float(created['price'])
    if isinstance(created.get('date_time'), datetime):
        created['date_time'] = created['date_time'].isoformat()
    return jsonify(created), 201


# 4. Администратор (X-API-Key): редактирование экскурсии
@app.route('/api/excursions/<int:excursion_id>', methods=['PUT'])
def api_update_excursion(excursion_id):
    auth_err = check_admin_api_key()
    if auth_err:
        return auth_err

    exc = db('SELECT * FROM excursions WHERE id = %s', (excursion_id,), True)
    if not exc:
        return jsonify({'error': 'Экскурсия не найдена'}), 404

    data = request.get_json(silent=True)
    if not data:
        return jsonify({'error': 'Нет JSON-данных'}), 400

    title = (data.get('title') if 'title' in data else exc['title'] or '').strip()
    description = (data.get('description') if 'description' in data else exc['description'] or '').strip()
    if not title or not description:
        return jsonify({'error': 'Название и описание не могут быть пустыми'}), 400

    try:
        duration_val = float(data.get('duration_hours', exc['duration_hours']))
        price_val = float(data.get('price', exc['price']))
        capacity_val = int(data.get('capacity', exc['capacity']))
        if 'date_time' in data and data['date_time']:
            dt_val = datetime.fromisoformat(str(data['date_time'])).strftime('%Y-%m-%d %H:%M:%S')
        else:
            dt_val = exc['date_time'].strftime('%Y-%m-%d %H:%M:%S') if isinstance(exc['date_time'], datetime) else str(exc['date_time'])
    except (ValueError, TypeError):
        return jsonify({'error': 'Некорректные данные для обновления'}), 400

    image_url = data.get('image_url', exc['image_url'])
    db(
        'UPDATE excursions SET title=%s, description=%s, duration_hours=%s, date_time=%s, '
        'price=%s, capacity=%s, image_url=%s WHERE id=%s',
        (title, description, duration_val, dt_val, price_val, capacity_val, image_url, excursion_id)
    )
    return jsonify({'message': 'Экскурсия обновлена', 'id': excursion_id}), 200


# 5. Администратор (X-API-Key): удаление экскурсии
@app.route('/api/excursions/<int:excursion_id>', methods=['DELETE'])
def api_delete_excursion(excursion_id):
    auth_err = check_admin_api_key()
    if auth_err:
        return auth_err

    exc = db('SELECT id FROM excursions WHERE id = %s', (excursion_id,), True)
    if not exc:
        return jsonify({'error': 'Экскурсия не найдена'}), 404

    has_bookings = db('SELECT id FROM bookings WHERE excursion_id = %s LIMIT 1', (excursion_id,), True)
    if has_bookings:
        return jsonify({'error': 'Нельзя удалить экскурсию, по которой есть заявки'}), 409

    db('DELETE FROM excursions WHERE id = %s', (excursion_id,))
    return jsonify({'message': 'Экскурсия удалена'}), 200


# --- Сущность 2: Заявки на бронирование (5 операций) ---

# 6. Администратор (X-API-Key): просмотр всех заявок
@app.route('/api/bookings', methods=['GET'])
def api_bookings():
    auth_err = check_admin_api_key()
    if auth_err:
        return auth_err

    status = request.args.get('status', '').strip()
    if status:
        rows = db('SELECT * FROM bookings WHERE status = %s ORDER BY id DESC', (status,))
    else:
        rows = db('SELECT * FROM bookings ORDER BY id DESC')

    for r in rows:
        if isinstance(r.get('created_at'), datetime):
            r['created_at'] = r['created_at'].isoformat()
        if r.get('total_price') is not None:
            r['total_price'] = float(r['total_price'])
    return jsonify(rows), 200


# 7. Публично: просмотр заявки по id (как проверка статуса заявки клиентом)
@app.route('/api/bookings/<int:booking_id>', methods=['GET'])
def api_booking_detail(booking_id):
    row = db('SELECT * FROM bookings WHERE id = %s', (booking_id,), True)
    if not row:
        return jsonify({'error': 'Заявка не найдена'}), 404
    if isinstance(row.get('created_at'), datetime):
        row['created_at'] = row['created_at'].isoformat()
    if row.get('total_price') is not None:
        row['total_price'] = float(row['total_price'])
    return jsonify(row), 200


# 8. Публично: оформление новой заявки на экскурсию
@app.route('/api/bookings', methods=['POST'])
def api_add_booking():
    data = request.get_json(silent=True)
    if not data:
        return jsonify({'error': 'Нет JSON-данных'}), 400

    exc_id = data.get('excursion_id')
    phone = (data.get('phone') or '').strip()
    email = (data.get('email') or '').strip()

    last_name = (data.get('last_name') or '').strip()
    name = (data.get('name') or '').strip()
    patronymic = (data.get('patronymic') or '').strip() or None
    if (not last_name or not name) and data.get('full_name'):
        parts = str(data['full_name']).strip().split()
        last_name = parts[0] if len(parts) >= 1 else ''
        name = parts[1] if len(parts) >= 2 else last_name
        patronymic = parts[2] if len(parts) >= 3 else None

    try:
        seats_count = int(data.get('seats_count') or 0)
    except (ValueError, TypeError):
        seats_count = 0

    if not exc_id or not last_name or not name or not phone or not email or seats_count <= 0:
        return jsonify({'error': 'Передайте корректные данные заявки'}), 400

    exc = db('SELECT * FROM excursions WHERE id = %s', (exc_id,), True)
    if not exc:
        return jsonify({'error': 'Экскурсия не найдена'}), 404

    if get_free_seats(exc_id) < seats_count:
        return jsonify({'error': 'INSUFFICIENT_SEATS', 'message': 'Недостаточно свободных мест'}), 409

    client = db('SELECT * FROM clients WHERE email = %s', (email,), True)
    if client:
        client_id = client['id']
        db(
            'UPDATE clients SET name = %s, last_name = %s, patronymic = %s, phone = %s WHERE id = %s',
            (name, last_name, patronymic, phone, client_id)
        )
    else:
        db(
            'INSERT INTO clients (name, last_name, patronymic, phone, email) VALUES (%s, %s, %s, %s, %s)',
            (name, last_name, patronymic, phone, email)
        )
        client_id = db('SELECT id FROM clients WHERE email = %s', (email,), True)['id']

    code = f"BK-{random.randint(1000, 9999)}"
    total_price = float(exc['price']) * seats_count
    db(
        'INSERT INTO bookings (user_id, client_id, excursion_id, booking_code, seats_count, total_price, status) '
        "VALUES (%s, %s, %s, %s, %s, %s, 'pending')",
        (None, client_id, exc_id, code, seats_count, total_price)
    )
    created = db('SELECT id FROM bookings WHERE booking_code = %s', (code,), True)
    return jsonify({
        'id': created['id'],
        'booking_code': code,
        'total_price': total_price,
        'status': 'pending'
    }), 201


# 9. Администратор (X-API-Key): изменение количества мест в заявке
@app.route('/api/bookings/<int:booking_id>', methods=['PUT'])
def api_update_booking(booking_id):
    auth_err = check_admin_api_key()
    if auth_err:
        return auth_err

    booking = db('SELECT * FROM bookings WHERE id = %s', (booking_id,), True)
    if not booking:
        return jsonify({'error': 'Заявка не найдена'}), 404

    data = request.get_json(silent=True)
    if not data:
        return jsonify({'error': 'Нет JSON-данных'}), 400

    try:
        seats_count = int(data.get('seats_count', booking['seats_count']))
    except (ValueError, TypeError):
        return jsonify({'error': 'Некорректное количество мест'}), 400

    if seats_count <= 0:
        return jsonify({'error': 'Количество мест должно быть больше 0'}), 400

    exc = db('SELECT price FROM excursions WHERE id = %s', (booking['excursion_id'],), True)
    free = get_free_seats(booking['excursion_id'])
    if booking['status'] == 'confirmed':
        free += int(booking['seats_count'])
    if free < seats_count:
        return jsonify({'error': 'INSUFFICIENT_SEATS', 'message': 'Недостаточно свободных мест'}), 409

    total_price = float(exc['price']) * seats_count
    db(
        'UPDATE bookings SET seats_count = %s, total_price = %s WHERE id = %s',
        (seats_count, total_price, booking_id)
    )
    return jsonify({'id': booking_id, 'seats_count': seats_count, 'total_price': total_price}), 200


# 10. Администратор (X-API-Key): удаление заявки
@app.route('/api/bookings/<int:booking_id>', methods=['DELETE'])
def api_delete_booking(booking_id):
    auth_err = check_admin_api_key()
    if auth_err:
        return auth_err

    booking = db('SELECT id FROM bookings WHERE id = %s', (booking_id,), True)
    if not booking:
        return jsonify({'error': 'Заявка не найдена'}), 404

    db('DELETE FROM bookings WHERE id = %s', (booking_id,))
    return jsonify({'message': 'Заявка удалена'}), 200


# --- Прикладной алгоритм (11-я операция) ---

# 11. Администратор (X-API-Key): подтверждение или отклонение заявки с проверкой свободных мест
@app.route('/api/bookings/<int:booking_id>/status', methods=['PATCH'])
def api_update_booking_status(booking_id):
    auth_err = check_admin_api_key()
    if auth_err:
        return auth_err

    booking = db('SELECT * FROM bookings WHERE id = %s', (booking_id,), True)
    if not booking:
        return jsonify({'error': 'Заявка не найдена'}), 404

    data = request.get_json(silent=True)
    if not data or 'status' not in data:
        return jsonify({'error': 'Укажите status'}), 400

    new_status = data['status']
    if new_status not in ('pending', 'confirmed', 'cancelled'):
        return jsonify({'error': 'Недопустимый статус'}), 400

    if new_status == 'confirmed' and booking['status'] != 'confirmed':
        if get_free_seats(booking['excursion_id']) < int(booking['seats_count']):
            return jsonify({'error': 'INSUFFICIENT_SEATS', 'message': 'Недостаточно свободных мест'}), 409

    db('UPDATE bookings SET status = %s WHERE id = %s', (new_status, booking_id))
    return jsonify({'id': booking_id, 'booking_code': booking['booking_code'], 'status': new_status}), 200


if __name__ == '__main__':
    init_db()
    app.run(debug=True)